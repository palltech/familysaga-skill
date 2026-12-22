#!/usr/bin/env python3
"""Nahraje do FamilySaga výzkum z nástroje Rodokmen (složka s data/osoby.py, zaznamy.json, vyrezy/ ...).

Použití (ze složky výzkumu):
    python -I -X utf8 <skill>/tools/vyzkum.py . --rod novakovi          ukáže, co by nahrál
    python -I -X utf8 <skill>/tools/vyzkum.py . --rod novakovi --ano    opravdu nahraje (po souhlasu uživatele)
    python -I -X utf8 <skill>/tools/vyzkum.py . --rod novakovi --stav   má appka poslední uložený stav výzkumu?
    python -I -X utf8 <skill>/tools/vyzkum.py . --rod novakovi --ano --jen-kdyz-chybi
        nahraje, jen když appka poslední stav nemá; když se to nedá zjistit, skončí kódem 2 s upozorněním
        (pro toho, kdo nahrávání trvale odsouhlasil, třeba háček po commitu)

    python -I -X utf8 <skill>/tools/vyzkum.py . --nabidky               co by šlo v appce doplnit (nic neposílá)

--rod je označení rodokmenu z adresy appky (familysaga.eu/rod/<označení>). Adresa appky a přístupový klíč:
proměnné FAMILYSAGA_URL a FAMILYSAGA_KLIC, jinak soubor ~/.familysaga.json (vytvoří ho appka v Nastavení
rodokmenu, oddíl Nahrávání z výzkumu). Bez adresy se nahrává na https://familysaga.eu.

Nahrává se vždy celý stav výzkumu, appka sama pozná, co je nové. Výzkum se nemění.

Je-li složka gitový repozitář (nástroj Rodokmen ukládá commity), čte se stav POSLEDNÍHO COMMITU a z historie
se určí, kdy která osoba a zápis přibyly: rodina pak v appce vidí novinky po jednotlivých dnech bádání.
Bez gitu se nahraje to, co je právě na disku, jako jedna aktualizace.
"""
import argparse, difflib, hashlib, json, os, re, shutil, subprocess, sys, tempfile, unicodedata, zipfile
import urllib.error, urllib.request
import xml.etree.ElementTree as ET

for _s in (sys.stdout, sys.stderr):
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nabidky  # noqa: E402  (stejná složka: co v appce doplnit)
import podnety  # noqa: E402  (stejná složka: podněty na zajímavosti)

SOUBORY = ["osoby.py", "zaznamy.json", "prepisy.json", "svazky.json", "dokumenty.json",
           "mista.json", "stavby.json", "zvyrazneni.json", "web.json", "zajimavosti.md", "pribeh.md", "appka.json"]

# Obrázek u zajímavosti (Zajimavost.Obrazek v appce, docs/format-xml.md): „zadny“, kresba ze sady appky
# („mlyn“, „mlyn-2“), nebo vlastní soubor (jméno s příponou ve složce obrazky/ balíku).
PRIPONY_OBRAZKU = {".jpg": b"\xff\xd8\xff", ".jpeg": b"\xff\xd8\xff", ".png": b"\x89PNG", ".webp": b"RIFF"}
BEZ_OBRAZKU = {"žádný", "zadny", "žádná", "zadna", "žádné", "zadne", "bez obrázku", "bez obrazku"}
KRESBA = re.compile(r"^[a-z][a-z0-9_]*(-\d{1,3})?$")
NEJVIC_OBRAZEK = 25 * 1024 * 1024


def git(projekt, *args, binarne=False):
    r = subprocess.run(["git", "-C", projekt, *args], capture_output=True)
    if r.returncode != 0:
        return None
    return r.stdout if binarne else r.stdout.decode("utf-8", "replace")


def soubor_v_commitu(projekt, commit, jmeno):
    if commit is None:  # bez gitu: to, co je na disku
        cesta = os.path.join(projekt, "data", jmeno)
        return open(cesta, encoding="utf-8-sig").read() if os.path.exists(cesta) else None
    obsah = git(projekt, "show", f"{commit}:data/{jmeno}", binarne=True)
    return None if obsah is None else obsah.decode("utf-8-sig")


def nacti_stav(projekt, commit):
    """Data výzkumného projektu tak, jak byla v daném commitu."""
    s = {}
    for jmeno in SOUBORY:
        text = soubor_v_commitu(projekt, commit, jmeno)
        if jmeno.endswith(".md"):
            s[jmeno[:-3]] = text or ""
        elif jmeno.endswith(".py"):
            ns = {}
            if text:
                exec(compile(text, f"{(commit or 'disk')[:7]}:data/{jmeno}", "exec"), ns)
            s["P"] = ns.get("P", {})
            s["SIDE"] = ns.get("SIDE", [])
            s["LINES"] = ns.get("LINES", {})
        else:
            s[jmeno[:-5]] = json.loads(text) if text else None
    return s


def slug(text):
    t = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")


def rozdel_jmeno(n):
    """'Josef Novák (1831-1899)' -> ('Josef Novák', '1831-1899', None);
    'Václav Novák (mistr ševcovský, Lhota 1855)' -> ('Václav Novák', None, 'mistr ševcovský, ...')."""
    m = re.match(r"^(.*?)\s*\((.*)\)\s*$", n)
    if not m:
        return n.strip(), None, None
    jmeno, zavorka = m.group(1).strip(), m.group(2).strip()
    if re.fullmatch(r"[\d\s?*†asipředpo.-]+", zavorka):
        return jmeno, zavorka, None
    return jmeno, None, zavorka


def osoby(stav):
    """Osoby jako slovník id -> data (přímí předci i boční příbuzní)."""
    vysledek = {}
    for n, o in (stav["P"] or {}).items():
        # Pohlaví plyne z čísla (sudé = muž); sex="..." u osoby 1 a tam, kde to appka má jinak (i prázdné = neznámé).
        pohlavi = o["sex"] if "sex" in o else (None if n == 1 else ("M" if n % 2 == 0 else "F"))
        # id = stálé id osoby v appce: "app-..." u osoby přidané v appce (zmeny.py), "g-..." a jiná
        # u rodu převzatého z appky (navaz.py). Bez id je to "k<číslo>".
        vysledek[o.get("id") or f"k{n}"] = dict(kekule=n, jmeno=o.get("n", "?"), roky=o.get("y", ""), stav=o.get("st", "unk"),
                                 pohlavi=pohlavi or "", fakta=list(o.get("f", [])), poznamka=o.get("note", ""),
                                 zapisy=list(o.get("r", [])), sourozenci=list(o.get("sib", [])),
                                 **{k: list(o[k]) for k in ("dok", "poradi") if k in o})
    for o in stav["SIDE"] or []:
        # Osoba převzatá z appky (má y nebo f zvlášť) nese jméno přesně, i s „(?)“ u nejistého čtení: nedělí se.
        jmeno, roky, doplnek = (o.get("n", "?").strip(), None, None) if "y" in o or "f" in o else rozdel_jmeno(o.get("n", "?"))
        k = o.get("k")
        oid = o.get("id") or f"s{k}-{slug(jmeno)}"
        while oid in vysledek:
            oid += "-2"
        # Osoba převzatá z appky má roky (y) a fakta (f) zvlášť, ať jdou zpět přesně tak, jak je appka má.
        roky = o.get("y", roky)
        fakta = list(o["f"]) if "f" in o else ([doplnek] if doplnek else [])
        vysledek[oid] = dict(vztah=k, jmeno=jmeno, roky=roky or "", stav=o.get("st", ""), pohlavi=o.get("sex", ""),
                             fakta=fakta, poznamka=o.get("t", ""),
                             zapisy=list(o.get("r", [])),
                             **{k: list(o[v]) for k, v in (("sourozenci", "sib"), ("dok", "dok"), ("poradi", "poradi")) if v in o})
    return vysledek


def odkazy(o, doklady_predka):
    """Zápisy a doklady osoby v pořadí pro appku: r, doklady podle čísla předka (dokumenty.json -> osoby) a doklady
    jmenované u osoby (dok). poradi (u osoby převzaté z appky) drží pořadí, jaké má appka; co v něm není, jde na konec."""
    vsechny = list(dict.fromkeys(o["zapisy"] + doklady_predka.get(o.get("kekule"), []) + o.get("dok", [])))
    poradi = {r: i for i, r in enumerate(o.get("poradi", []))}
    return sorted(vsechny, key=lambda r: poradi.get(r, len(poradi)))


def zaklad_z_appky(appka):
    """Rod převzatý z appky (navaz.py, data/appka.json -> navazano): co appka měla ve chvíli převzetí. Novinka je
    až to, co se od té doby ve výzkumu změnilo, a aktualizace z appky zůstanou."""
    n = (appka or {}).get("navazano") or {}
    return (dict(n.get("pridano") or {}), dict(n.get("zmeneno") or {}), dict(n.get("otisky") or {}),
            list(n.get("aktualizace") or []))


def zapisy(stav):
    prepisy = stav["prepisy"] or {}
    ramecky = stav["zvyrazneni"] or {}
    vysledek = {}
    for z in stav["zaznamy"] or []:
        klic = z.get("klic")
        if not klic:
            continue
        p = prepisy.get(klic) or {}
        vysledek[klic] = dict(z, original=p.get("orig", ""), preklad=p.get("cs", ""),
                              ramecky=(ramecky.get(klic) or {}).get("boxes", []))
    return vysledek


def dokumenty(stav):
    """Rodinné doklady (dokumenty.json) s přepisem a překladem z prepisy.json - klíč je stejný jako u zápisů."""
    prepisy = stav["prepisy"] or {}
    vysledek = {}
    for d in stav["dokumenty"] or []:
        if not d.get("img"):
            continue
        p = prepisy.get(d["img"]) or {}
        vysledek[d["img"]] = dict(d, original=p.get("orig", ""), preklad=p.get("cs", ""))
    return vysledek


def nazev_dokladu(popis):
    """„Rodný a křestní list Františka Nováka, nar. 1. 2. 1864 ...“ -> název a zbytek popisu.
    Dělí se na první čárce nebo tečce mimo závorky."""
    hloubka = 0
    for i, c in enumerate(popis):
        if c == "(":
            hloubka += 1
        elif c == ")" and hloubka:
            hloubka -= 1
        elif hloubka == 0 and c in ",." and popis[i + 1:i + 2] == " " and 0 < i < 110                 and not (c == "." and (popis[i - 1].isdigit() or popis[max(0, i - 3):i].strip().isalpha() and len(popis[:i].split()[-1]) < 4)):
            return popis[:i].strip(), popis[i + 2:].strip()
    return popis.strip().rstrip("."), ""


def spoj_radky(radky):
    """Řádky odstavce se spojí do jednoho, jen odrážky („- “ nebo „* “) zůstanou na svém řádku:
    appka z nich udělá seznam."""
    radky = [r.strip() for r in radky if r.strip()]
    return "".join((("\n" if re.match(r"[-*] ", r) else " ") if i else "") + r for i, r in enumerate(radky))


def bez_odkazu(text):
    """Komentáře <!-- --> pryč, odkazy [jméno](adresa) jen jako jméno."""
    text = re.sub(r"<!--.*?-->", "", text or "", flags=re.S)
    return re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)


RADEK_OBRAZKU = re.compile(r"^[ \t]*\*Obr[áa]zek:\*[ \t]*(.*?)[ \t]*$", re.M)


def zajimavosti(text):
    """data/zajimavosti.md -> [(nadpis, text, podklady, obrázek)]. Odkazy [jméno](adresa) zůstanou jen jako jméno.
    Obrázek = hodnota z řádku „*Obrázek:* ...“ (kdekoli v oddílu zajímavosti, vedle *Podklady:*), bez něj None."""
    text = podnety.bez_podnetu(bez_odkazu(text).replace("\r\n", "\n"))  # pokyny k práci rodina vidět nemá

    def odstavce(t):
        return "\n\n".join(spoj_radky(o.splitlines()) for o in re.split(r"\n\s*\n", t) if o.strip())

    vysledek = []
    for blok in re.split(r"^## ", text, flags=re.M)[1:]:
        nadpis, _, telo = blok.partition("\n")
        m = RADEK_OBRAZKU.search(telo)
        obrazek = (m.group(1).strip() or None) if m else None
        telo = RADEK_OBRAZKU.sub("", telo)
        telo, _, podklady = telo.partition("*Podklady:*")
        vysledek.append((nadpis.strip(), odstavce(telo), odstavce(podklady), obrazek))
    return vysledek


def pribeh(text):
    """data/pribeh.md -> dict(nazev, uvod, text, kapitol, obrazek, radky, obrazky, chyby), nebo None (soubor chybí
    nebo je prázdný). Hlavička mezi řádky --- (title: název, lead: úvodní věta, obrazek: obrázek úvodu), pak kapitoly
    „## Nadpis (roky)“ a odstavce markdownu. Odkazy zůstanou jen jako text, odstavec je jeden řádek (odrážky na
    svých), nadpis a řádek *Obrázek:* samostatně. Obrázky viz rozloz_pribeh (text = s hodnotami, jak jsou ve zdroji;
    pro balík je převede obrazky_pribehu)."""
    t = (text or "").replace("\r\n", "\n").lstrip("\ufeff")
    hlavicka = {}
    m = re.match(r"^---[ \t]*\n(.*?)\n---[ \t]*(?:\n|$)", t, re.S)
    if m:
        for radek in m.group(1).splitlines():
            klic, dvojtecka, hodnota = radek.partition(":")
            if dvojtecka:
                hlavicka[klic.strip().lower()] = hodnota.strip().strip('"').strip()
        t = t[m.end():]
    bloky = []
    for blok in re.split(r"\n\s*\n", bez_odkazu(t)):
        odstavec = []
        for radek in (r.strip() for r in blok.splitlines()):
            if radek.startswith("#") or RADEK_OBRAZKU.match(radek):
                if odstavec:
                    bloky.append(spoj_radky(odstavec))
                    odstavec = []
                bloky.append(radek)
            elif radek:
                odstavec.append(radek)
        if odstavec:
            bloky.append(spoj_radky(odstavec))
    if not bloky:
        return None
    obrazek = hlavicka.get("obrazek") or hlavicka.get("obrázek") or None
    r = rozloz_pribeh("\n\n".join(bloky), obrazek)
    return dict(nazev=hlavicka.get("title") or hlavicka.get("nazev") or "",
                uvod=hlavicka.get("lead") or hlavicka.get("uvod") or None,
                text=sloz_pribeh(r["radky"], [h for _, h in r["obrazky"]]),
                kapitol=sum(1 for b in bloky if b.startswith("## ")), obrazek=obrazek, **r)


def rozloz_pribeh(text, obrazek=None):
    """Obrázky v textu příběhu rodu (docs/format-xml.md, element pribeh). obrazek = obrázek úvodu (banner) zvlášť
    (hlavička pribeh.md, pole pribeh.obrazek); bez něj je obrázkem úvodu první řádek *Obrázek:* před první kapitolou.
    Vrací dict(radky, obrazky, banner, chyby): radky = řádky textu, řádek obrázku nahrazený číslem do seznamu obrazky
    [(popis, hodnota)]; banner = první položka seznamu je obrázek úvodu; chyby = dva obrázky v úvodu nebo v kapitole."""
    radky, obrazky, chyby = [], [], []
    uvod = bool(str(obrazek or "").strip())
    if uvod:
        obrazky.append(("příběh rodu, obrázek úvodu", str(obrazek).strip()))
    kapitola, v_kapitole = None, set()
    for radek in (text or "").replace("\r\n", "\n").split("\n"):
        if radek.lstrip().startswith("#"):
            kapitola = radek.strip().lstrip("#").strip()
            v_kapitole = set()
            radky.append(radek)
            continue
        m = RADEK_OBRAZKU.match(radek)
        if not m:
            radky.append(radek)
            continue
        hodnota = m.group(1).strip()
        if not hodnota:
            continue
        if kapitola is None:
            if uvod:
                chyby.append("příběh rodu: obrázek úvodu je zadaný dvakrát (v hlavičce „obrazek:“ nebo řádkem"
                             f" *Obrázek:* před první kapitolou: „{hodnota}“). Nech jen jeden.")
                continue
            uvod = True  # před první kapitolou ještě žádný obrázek kapitoly není, bude první v seznamu
            obrazky.append(("příběh rodu, obrázek úvodu", hodnota))
            continue
        if kapitola in v_kapitole:
            chyby.append(f"příběh rodu, kapitola „{kapitola}“: víc řádků *Obrázek:* („{hodnota}“). Kapitola má jen jeden obrázek.")
            continue
        v_kapitole.add(kapitola)
        radky.append(len(obrazky))
        obrazky.append((f"příběh rodu, kapitola „{kapitola}“", hodnota))
    if uvod:
        radky.insert(0, 0)
    return dict(radky=radky, obrazky=obrazky, banner=uvod, chyby=chyby)


def sloz_pribeh(radky, hodnoty):
    """Opak rozloz_pribeh: text s hodnotami obrázků (None = řádek vynechat). Řádek obrázku je samostatný odstavec,
    obrázek úvodu je na začátku textu (před první kapitolou)."""
    casti = []
    for r in radky:
        if isinstance(r, int):
            if hodnoty[r]:
                casti += ["", f"*Obrázek:* {hodnoty[r]}", ""]
        else:
            casti.append(r)
    return re.sub(r"\n[ \t]*\n(?:[ \t]*\n)+", "\n\n", "\n".join(casti)).strip()


# ---------- obrázky k zajímavostem a sada kreseb appky ----------

def hodnota_obrazku(hodnota):
    """Hodnota z řádku *Obrázek:* nebo z pole obrazek -> (druh, hodnota). Druh: None (nic), "zadny",
    "kresba" (téma nebo varianta, ověří se podle appky), "soubor" (cesta), "neznamy" (nedá se poznat)."""
    h = str(hodnota or "").strip().strip("`").strip()
    if not h:
        return None, None
    if h.lower() in BEZ_OBRAZKU:
        return "zadny", "zadny"
    if "/" in h or "\\" in h or "." in h:
        return "soubor", h
    if KRESBA.match(h):
        return "kresba", h
    return "neznamy", h


def jmeno_v_baliku(cesta):
    """Jméno vlastního obrázku v obrazky/ balíku: jméno souboru, znaky mimo písmena, číslice, - _ . nahradí -."""
    jmeno = re.sub(r"[^\w.-]", "-", os.path.basename(str(cesta).replace("\\", "/")))
    jmeno = re.sub(r"\.{2,}", ".", jmeno).lstrip(".")
    return jmeno[-200:]


def kresby_z_textu(text):
    """Oddíl „Kresby k zajímavostem“ popisu appky (/api/pro-ai, appka.md) -> {téma: {čísla variant}}.
    Prázdný slovník = popis ten oddíl nemá (starší appka)."""
    kresby, v_oddilu = {}, False
    for radek in (text or "").splitlines():
        if radek.startswith("## "):
            v_oddilu = bool(re.match(r"## \d+\. Kresby", radek))
            continue
        m = re.match(r"^- `([a-z0-9_]+)`(.*)$", radek) if v_oddilu else None
        if m:
            kresby[m.group(1)] = {int(c) for c in re.findall(rf"`{re.escape(m.group(1))}-(\d+)`", m.group(2))}
    return kresby


_kresby_pamet = {}


def kresby_appky(url, slozky=()):
    """Sada kreseb, kterou appka má: z jejího popisu (GET /api/pro-ai, veřejný, bez dat rodu), záložně z appka.md
    ve složce (stáhl ho krok 0 skillu). Vrací (kresby, odkud), nebo (None, None), když to nejde zjistit.
    Výsledek si pamatuje (zajímavosti i příběh rodu se ptají jednou)."""
    klic = (url, tuple(slozky))
    if klic not in _kresby_pamet:
        _kresby_pamet[klic] = _kresby_appky(url, slozky)
    return _kresby_pamet[klic]


def _kresby_appky(url, slozky):
    if url:
        try:
            pozadavek = urllib.request.Request(f"{url}/api/pro-ai", headers={"User-Agent": "familysaga-prevod"})
            with urllib.request.urlopen(pozadavek, timeout=20) as o:
                kresby = kresby_z_textu(o.read().decode("utf-8", "replace"))
            if kresby:
                return kresby, f"{url}/api/pro-ai"
        except (urllib.error.URLError, OSError, ValueError):
            pass
    for slozka in slozky:
        cesta = os.path.join(slozka, "appka.md")
        if os.path.isfile(cesta):
            with open(cesta, encoding="utf-8-sig") as f:
                kresby = kresby_z_textu(f.read())
            if kresby:
                return kresby, cesta
    return None, None


def over_kresbu(nazev, kresby):
    """Chyba (text), nebo None, když appka kresbu má."""
    tema, _, cislo = nazev.rpartition("-") if re.search(r"-\d+$", nazev) else (nazev, "", "")
    if not kresby.get(tema):
        podobne = difflib.get_close_matches(tema, list(kresby), n=3)
        return (f"kresbu „{nazev}“ appka nemá" + (f" (podobné: {', '.join(podobne)})" if podobne else "")
                + ". Seznam kreseb je v popisu appky (appka.md), oddíl Kresby k zajímavostem.")
    if cislo and int(cislo) not in kresby[tema]:
        return (f"kresba „{nazev}“: téma {tema} má jen varianty "
                + ", ".join(f"{tema}-{c}" for c in sorted(kresby[tema])) + f" (nebo jen „{tema}“, variantu vybere appka).")
    return None


def over_soubor(cesta, popis):
    """Vlastní obrázek: přípona, existence, velikost, obsah. Vrací chybu (text), nebo None."""
    pripona = os.path.splitext(cesta)[1].lower()
    if pripona not in PRIPONY_OBRAZKU:
        return f"{popis}: obrázek musí být JPG, PNG nebo WebP ({cesta})."
    if not os.path.isfile(cesta):
        return f"{popis}: obrázek {cesta} jsem nenašel."
    if os.path.getsize(cesta) > NEJVIC_OBRAZEK:
        return f"{popis}: obrázek {cesta} má přes 25 MB."
    with open(cesta, "rb") as f:
        hlava = f.read(12)
    if not hlava.startswith(PRIPONY_OBRAZKU[pripona]) or (pripona == ".webp" and hlava[8:12] != b"WEBP"):
        return f"{popis}: soubor {cesta} není obrázek, za který se vydává."
    return None


def stejny_soubor(a, b):
    """Stejná cesta, nebo dva soubory se stejným obsahem (obrázek zápisu použitý i u zajímavosti)."""
    if os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b)):
        return True
    try:
        if os.path.getsize(a) != os.path.getsize(b):
            return False
        with open(a, "rb") as fa, open(b, "rb") as fb:
            return fa.read() == fb.read()
    except OSError:
        return False


def obrazky_zajimavosti(seznam, zaklad, url=None, slozky=(), obsazena=None, overit_kresby=True, popis=None):
    """Obrázky zajímavostí [(nadpis, hodnota)] -> (hodnoty pro XML, soubory {jméno v balíku: cesta}, chyby,
    upozornění, počty). Cesty k souborům jsou relativně ke složce zaklad. obsazena = obrázky zápisů v balíku
    {jméno: cesta}: vlastní obrázek se s nimi nesmí potkat pod stejným jménem. Co neprošlo, má hodnotu None
    (do balíku nejde rozbitý odkaz). overit_kresby=False: názvy kreseb bez ptaní appky (jen tvar).
    popis = jak v hlášení pojmenovat položku podle nadpisu (výchozí „zajímavost „nadpis““, příběh rodu má vlastní)."""
    popis_polozky = popis or (lambda nadpis: f"zajímavost „{nadpis}“")
    obsazena = dict(obsazena or {})
    hodnoty, soubory, chyby, upo = [], {}, [], []
    pocty = {"soubor": 0, "kresba": 0, "zadny": 0}
    kresby = None
    if overit_kresby and any(hodnota_obrazku(h)[0] == "kresba" for _, h in seznam):
        kresby, _ = kresby_appky(url, slozky)
        if kresby is None:
            upo.append("názvy kreseb teď nejde ověřit (appka neodpovídá a appka.md chybí),"
                       " appka je zkontroluje při nahrání.")
    for nadpis, h in seznam:
        druh, hodnota = hodnota_obrazku(h)
        popis = popis_polozky(nadpis)
        xml = None
        if druh == "neznamy":
            chyby.append(f"{popis}: obrázku „{hodnota}“ nerozumím. Platí název kresby (např. mlyn nebo mlyn-2),"
                         " „žádný“, nebo cesta k souboru (obrazky/foto.jpg).")
        elif druh == "kresba":
            chyba = over_kresbu(hodnota, kresby) if kresby is not None else None
            if chyba:
                chyby.append(f"{popis}: {chyba}")
            else:
                xml = hodnota
        elif druh == "zadny":
            xml = hodnota
        elif druh == "soubor":
            cesta = os.path.normpath(hodnota if os.path.isabs(hodnota) else os.path.join(zaklad, hodnota))
            jmeno = jmeno_v_baliku(cesta)
            chyba = over_soubor(cesta, popis)
            if not chyba and not stejny_soubor(obsazena.setdefault(jmeno, cesta), cesta):
                chyba = (f"{popis}: obrázek {hodnota} by měl v balíku stejné jméno „{jmeno}“ jako jiný obrázek"
                         f" ({obsazena[jmeno]}). Přejmenuj soubor.")
            if chyba:
                chyby.append(chyba)
            else:
                soubory[jmeno] = cesta
                xml = jmeno
        if xml:
            pocty[druh] += 1
        hodnoty.append(xml)
    return hodnoty, soubory, chyby, upo, pocty


def obrazky_pribehu(p, zaklad, url=None, slozky=(), obsazena=None, overit_kresby=True):
    """Obrázky příběhu rodu (p z pribeh() nebo rozloz_pribeh()) -> (text pro balík, soubory {jméno: cesta}, chyby,
    upozornění, počty). Jako obrazky_zajimavosti: kresba, „zadny“, nebo soubor relativně ke složce zaklad, který jde
    do obrazky/ balíku pod jménem z jmeno_v_baliku. Co neprošlo, se z textu vynechá."""
    hodnoty, soubory, chyby, upo, pocty = obrazky_zajimavosti(
        p["obrazky"], zaklad, url, slozky, obsazena, overit_kresby, popis=lambda nadpis: nadpis)
    return sloz_pribeh(p["radky"], hodnoty), soubory, list(p["chyby"]) + chyby, upo, pocty


def otisk(data):
    return hashlib.sha1(json.dumps(data, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()


def historie(projekt):
    """Projde commity, které měnily data/, a určí, kdy co přibylo a kdy se naposledy změnilo."""
    log = git(projekt, "log", "--reverse", "--format=%H%x09%cI%x09%s", "--", "data/")
    if not log:
        return bez_historie(projekt)
    posledni = soubor_v_commitu(projekt, log.splitlines()[-1].split("\t", 1)[0], "appka.json")
    rozdel = lambda d: {tuple(k.split(":", 1)): v for k, v in d.items()}
    pridano, zmeneno, otisky, aktualizace = zaklad_z_appky(json.loads(posledni) if posledni else None)
    pridano, zmeneno, otisky = rozdel(pridano), rozdel(zmeneno), rozdel(otisky)
    posledni_stav = None
    for radek in log.splitlines():
        commit, datum, zprava = radek.split("\t", 2)
        try:
            stav = nacti_stav(projekt, commit)
        except Exception as e:  # rozbitý soubor ve starém commitu nevadí, jen ho přeskočíme
            print(f"  přeskakuji {commit[:7]} ({e})", file=sys.stderr)
            continue
        posledni_stav = stav
        aid = commit[:7]
        zmena = False
        for druh, entity in (("o", osoby(stav)), ("z", zapisy(stav)), ("d", dokumenty(stav))):
            for eid, data in entity.items():
                klic, o = (druh, eid), otisk(data)
                if klic not in otisky:
                    pridano[klic] = aid
                    zmena = True
                elif otisky[klic] != o:
                    zmeneno[klic] = aid
                    zmena = True
                otisky[klic] = o
        if zmena:
            aktualizace.append(dict(id=aid, datum=datum, commit=commit, popis=zprava))
    if posledni_stav is None:
        sys.exit("V historii projektu nejsou žádná data (data/osoby.py).")
    return posledni_stav, pridano, zmeneno, aktualizace


def bez_historie(projekt, zapsat=True):
    """Složka bez gitu (nebo bez commitů): stav z disku jako jedna aktualizace s dnešním datem.
    zapsat=False jen spočítá, paměť vedle výzkumu nezmění (kontrola v navaz.py)."""
    if not os.path.exists(os.path.join(projekt, "data", "osoby.py")):
        sys.exit(f"Ve složce {projekt} není výzkum z nástroje Rodokmen (chybí data/osoby.py).")
    import datetime
    stav = nacti_stav(projekt, None)
    dnes = datetime.datetime.now().astimezone().replace(microsecond=0)
    aid = "d" + dnes.strftime("%y%m%d%H%M")
    # Co už bylo nahráno minule, si pamatuje soubor vedle výzkumu: jinak by se každý den všechno tvářilo jako nové.
    soubor = os.path.join(projekt, ".familysaga-vyzkum.json")
    pamet = dict(zip(("pridano", "zmeneno", "otisky", "aktualizace"), zaklad_z_appky(stav.get("appka"))))
    if os.path.exists(soubor):
        try:
            pamet.update(json.load(open(soubor, encoding="utf-8")))
        except ValueError:
            pass
    zmena = False
    for druh, entity in (("o", osoby(stav)), ("z", zapisy(stav)), ("d", dokumenty(stav))):
        for eid, data in entity.items():
            klic, o = f"{druh}:{eid}", otisk(data)
            if klic not in pamet["otisky"]:
                pamet["pridano"][klic] = aid
                zmena = True
            elif pamet["otisky"][klic] != o:
                pamet["zmeneno"][klic] = aid
                zmena = True
            pamet["otisky"][klic] = o
    if zmena:
        pamet["aktualizace"].append(dict(id=aid, datum=dnes.isoformat(), commit=None,
                                         popis="Nahrání výzkumu" if len(pamet["aktualizace"]) == 0 else "Doplnění výzkumu"))
        if zapsat:
            with open(soubor, "w", encoding="utf-8") as f:
                json.dump(pamet, f, ensure_ascii=False, indent=1)
    rozdel = lambda d: {tuple(k.split(":", 1)): v for k, v in d.items()}
    return stav, rozdel(pamet["pridano"]), rozdel(pamet["zmeneno"]), pamet["aktualizace"]


def el(rodic, jmeno, text=None, **atributy):
    e = ET.SubElement(rodic, jmeno, {k: str(v) for k, v in atributy.items() if v not in (None, "")})
    if text:
        e.text = str(text)
    return e


def zapis_xml(rod_id, stav, pridano, zmeneno, aktualizace, cil, projekt):
    web = stav["web"] or {}
    koren = ET.Element("rodokmen", {"id": rod_id, "verze": "1"})
    el(koren, "nazev", web.get("nazev") or f"Rodokmen {rod_id}")
    el(koren, "popis", web.get("popis") or None)
    # Příběh rodu (data/pribeh.md): název, úvodní věta a kapitoly v markdownu. Text se doplní níž, až budou známá
    # jména obrázků v balíku (obrázek úvodu a kapitol, řádky *Obrázek:*).
    if p := pribeh(stav.get("pribeh")):
        e_pribeh = el(koren, "pribeh", nazev=p["nazev"], uvod=p["uvod"])

    e_akt = el(koren, "aktualizace")
    for a in aktualizace:
        el(e_akt, "aktualizace", a["popis"], id=a["id"], datum=a["datum"], commit=a["commit"])

    e_rody = el(koren, "rody")
    for k, (nazev, popis) in sorted((stav["LINES"] or {}).items()):
        el(e_rody, "rod", popis, kekule=k, nazev=nazev)

    # Doklad patří ke každé osobě, o které je (dokumenty.json -> osoby = Kekuleho čísla).
    doklady_osoby = {}
    for did, d in dokumenty(stav).items():
        for k in d.get("osoby", []):
            doklady_osoby.setdefault(k, []).append(did)

    e_osoby = el(koren, "osoby")
    vsechny = osoby(stav)
    poradi = sorted(vsechny, key=lambda i: (0, vsechny[i]["kekule"]) if "kekule" in vsechny[i] else (1, i))
    for oid in poradi:
        o = vsechny[oid]
        e = el(e_osoby, "osoba", id=oid, kekule=o.get("kekule"), vztah=o.get("vztah"), stav=o["stav"],
               pohlavi=o["pohlavi"], pridano=pridano.get(("o", oid)), zmeneno=zmeneno.get(("o", oid)))
        el(e, "jmeno", o["jmeno"])
        el(e, "roky", o["roky"] or None)
        for f in o["fakta"]:
            el(e, "fakt", f)
        # Známí sourozenci jen jako text „Jméno (roky)“: v appce řádek „sourozenci“ v detailu, ne osoby.
        for s in o.get("sourozenci") or []:
            el(e, "sourozenec", s)
        el(e, "poznamka", o["poznamka"] or None)
        for r in odkazy(o, doklady_osoby):
            el(e, "zapis", ref=r)

    obrazky = {}  # jméno v obrazky/ balíku -> soubor na disku
    e_svazky = el(koren, "svazky")
    for sid, s in sorted((stav["svazky"] or {}).items()):
        el(e_svazky, "svazek", id=sid, archiv=s.get("archiv"), nazev=s.get("svazek"), popis=s.get("popis"), url=s.get("url"))

    e_zapisy = el(koren, "zapisy")
    def obrazek_zapisu(klic, z):
        # Výřez je vyrezy/<klíč>.jpg; soubor = jiné jméno (obrázek převzatý z appky).
        jmeno = z.get("soubor") or f"{klic}.jpg"
        if not os.path.exists(os.path.join(projekt, "vyrezy", jmeno)):
            return None
        obrazky[jmeno] = os.path.join(projekt, "vyrezy", jmeno)
        return jmeno

    for klic, z in zapisy(stav).items():
        obrazek = obrazek_zapisu(klic, z)
        e = el(e_zapisy, "zapis", klic=klic, druh=z.get("druh", "J"), datum=z.get("datum"), svazek=z.get("svazek"),
               snimek=z.get("snimek"), odkaz=z.get("odkaz"), obrazek=obrazek,
               pridano=pridano.get(("z", klic)), zmeneno=zmeneno.get(("z", klic)))
        el(e, "nazev", z.get("nazev") or klic)
        if z.get("popis"):  # podtitul zápisu převzatého z appky
            el(e, "popis", z["popis"])
        el(e, "shrnuti", z.get("shrnuti") or None)
        el(e, "original", z["original"] or None)
        el(e, "preklad", z["preklad"] or None)
        for b in z["ramecky"]:
            if len(b) == 4:
                el(e, "ramecek", x0=b[0], y0=b[1], x1=b[2], y1=b[3])

    # Rodinné doklady jsou zápisy druhu D: stejná karta, přepis i zvýraznění novinek jako u matrik.
    for did, d in dokumenty(stav).items():
        obrazek = obrazek_zapisu(did, d)
        if "nazev" in d:
            # Doklad převzatý z appky (navaz.py) nese údaje zvlášť, ať jdou zpět přesně: název, podtitul, shrnutí,
            # datum, odkaz; přepis a překlad jsou v prepisy.json jako u zápisů.
            e = el(e_zapisy, "zapis", klic=did, druh="D", datum=d.get("datum"), svazek=d.get("svazek"),
                   snimek=d.get("snimek"), odkaz=d.get("odkaz"), obrazek=obrazek,
                   pridano=pridano.get(("d", did)), zmeneno=zmeneno.get(("d", did)))
            el(e, "nazev", d["nazev"] or did)
            if d.get("podtitul"):
                el(e, "popis", d["podtitul"])
            el(e, "shrnuti", d.get("shrnuti") or None)
            el(e, "original", d["original"] or None)
            el(e, "preklad", d["preklad"] or None)
            continue
        nazev, zbytek = nazev_dokladu(d.get("popis", "") or did)
        e = el(e_zapisy, "zapis", klic=did, druh="D", obrazek=obrazek,
               pridano=pridano.get(("d", did)), zmeneno=zmeneno.get(("d", did)))
        el(e, "nazev", nazev)
        el(e, "popis", zbytek or None)
        el(e, "shrnuti", d["preklad"] or None)
        el(e, "original", d["original"] or None)

    # Zajímavosti (data/zajimavosti.md); k osobám je přiřadí appka podle jmen v textu. Obrázek určený autorem
    # (řádek *Obrázek:*) jde jako obrazek="..."; co neprošlo kontrolou, se vynechá (chybu hlásí zkontroluj()).
    e_zaj = el(koren, "zajimavosti")
    seznam = zajimavosti(stav.get("zajimavosti"))
    hodnoty, soubory, _, _, _ = obrazky_zajimavosti([(z[0], z[3]) for z in seznam], projekt, obsazena=obrazky,
                                                    overit_kresby=False)
    for jmeno, cesta in soubory.items():
        obrazky.setdefault(jmeno, cesta)  # stejný obrázek jako u zápisu zůstane jako výřez
    for (nadpis, text, podklady, _), obrazek in zip(seznam, hodnoty):
        e = el(e_zaj, "zajimavost", obrazek=obrazek)
        el(e, "nazev", nadpis)
        el(e, "text", text or None)
        el(e, "podklady", podklady or None)

    # Obrázky příběhu rodu stejně jako u zajímavostí: soubor jde do obrazky/ balíku, v textu zůstane jeho jméno;
    # co neprošlo kontrolou, se z textu vynechá (chybu hlásí zkontroluj()).
    if p:
        e_pribeh.text, soubory, _, _, _ = obrazky_pribehu(p, projekt, obsazena=obrazky, overit_kresby=False)
        for jmeno, cesta in soubory.items():
            obrazky.setdefault(jmeno, cesta)

    e_mista = el(koren, "mista")
    for nazev, m in sorted((stav["mista"] or {}).items()):
        if "lat" in m and "lon" in m:
            el(e_mista, "misto", nazev=nazev, lat=m["lat"], lon=m["lon"], re=m.get("re"))
    # Dohledané domy a kostely (data/stavby.json): na kartě osoby tlačítko na mapu. Bez lat/lon = schovaná poloha.
    if stav["stavby"]:
        e_stavby = el(koren, "stavby")
        for nazev, s in stav["stavby"].items():
            el(e_stavby, "stavba", s.get("popis"), nazev=nazev, druh=s.get("druh") or "jine",
               lat=s.get("lat"), lon=s.get("lon"), re=s.get("re"))

    ET.indent(koren, space="  ")
    os.makedirs(cil, exist_ok=True)
    cesta = os.path.join(cil, "rodokmen.xml")
    obsah = '<?xml version="1.0" encoding="utf-8"?>\n' + ET.tostring(koren, encoding="unicode") + "\n"
    stary = open(cesta, encoding="utf-8").read() if os.path.exists(cesta) else None
    if stary != obsah:
        with open(cesta, "w", encoding="utf-8", newline="\n") as f:
            f.write(obsah)
    return cesta, obrazky, stary != obsah


def zkopiruj_obrazky(projekt, obrazky, cil):
    """obrazky = {jméno v balíku: soubor na disku} (výřezy z vyrezy/, vlastní obrázky zajímavostí a příběhu rodu)."""
    slozka = os.path.join(cil, "obrazky")
    os.makedirs(slozka, exist_ok=True)
    nove = 0
    for jmeno in sorted(obrazky):
        zdroj, kam = obrazky[jmeno], os.path.join(slozka, jmeno)
        if not os.path.exists(kam) or os.path.getsize(kam) != os.path.getsize(zdroj) \
                or open(kam, "rb").read() != open(zdroj, "rb").read():
            shutil.copyfile(zdroj, kam)
            nove += 1
    smazane = 0
    for jmeno in os.listdir(slozka):
        if jmeno not in obrazky:
            os.remove(os.path.join(slozka, jmeno))
            smazane += 1
    return nove, smazane


def pocet(n, jedno, dve, pet):
    return f"{n} {jedno if n == 1 else dve if 2 <= n <= 4 else pet}"


def zkontroluj(stav, projekt, url, vyrezy):
    """Příběh rodu a obrázky zajímavostí a příběhu před nahráním. vyrezy = obrázky zápisů v balíku {jméno: cesta}.
    Vrací (chyby, upozornění, řádky přehledu). S chybou se nenahrává (rozbitý odkaz do appky nepatří)."""
    chyby, upo, prehled = [], [], []
    seznam = zajimavosti(stav.get("zajimavosti"))
    _, soubory, ch, up, n = obrazky_zajimavosti([(z[0], z[3]) for z in seznam], projekt, url, [projekt], obsazena=vyrezy)
    chyby += ch
    upo += up
    p = pribeh(stav.get("pribeh"))
    if p:
        _, _, ch_p, up_p, n_p = obrazky_pribehu(p, projekt, url, [projekt], obsazena={**vyrezy, **soubory})
        chyby += ch_p
        upo += [u for u in up_p if u not in upo]
        obrazku = n_p["soubor"] + n_p["kresba"]
        prehled.append(f"příběh rodu: ano, {pocet(p['kapitol'], 'kapitola', 'kapitoly', 'kapitol')}, "
                       + (f"obrázky {obrazku}" + (f" (vlastní {n_p['soubor']}, kresby {n_p['kresba']})" if obrazku else "")
                          if obrazku else "bez obrázků")
                       + (f" („{p['nazev']}“)" if p["nazev"] else ""))
        if not p["nazev"]:
            upo.append("data/pribeh.md nemá v hlavičce název (řádek „title: ...“ mezi ---), appka ukáže příběh bez nadpisu.")
    else:
        prehled.append("příběh rodu: ne (data/pribeh.md chybí nebo je prázdný)")
    if any(n.values()):
        prehled.append(f"obrázky u zajímavostí: {n['soubor']} vlastních, {n['kresba']} vybraných kreseb, {n['zadny']} bez obrázku,"
                       f" u ostatních ({len(seznam) - sum(n.values()) - len(ch)}) vybere kresbu appka")
    return chyby, upo, prehled


def nastaveni_nahravani(url, klic):
    """Adresa appky a klíč: parametr > proměnná prostředí > ~/.familysaga.json."""
    soubor = os.path.join(os.path.expanduser("~"), ".familysaga.json")
    ulozene = {}
    if os.path.exists(soubor):
        try:
            ulozene = json.load(open(soubor, encoding="utf-8"))
        except ValueError as ex:
            sys.exit(f"{soubor} není platný JSON: {ex}")
    url = url or os.environ.get("FAMILYSAGA_URL") or ulozene.get("url") or "https://familysaga.eu"
    klic = klic or os.environ.get("FAMILYSAGA_KLIC") or ulozene.get("klic")
    return url.rstrip("/"), klic


def nahraj(slozka, rod_id, url, klic, popis, zdroj):
    """Zabalí slozka (rodokmen.xml + obrazky/) do ZIP a pošle appce. Vrací True, když appka balík přijala."""
    balik = os.path.join(slozka, "..", f"{rod_id}.zip")
    with zipfile.ZipFile(balik, "w") as z:
        z.write(os.path.join(slozka, "rodokmen.xml"), "rodokmen.xml", compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("nahrani.json", json.dumps({"format": "familysaga", "verze": 1, "popis": popis, "zdroj": zdroj},
                                              ensure_ascii=False), compress_type=zipfile.ZIP_DEFLATED)
        obrazky = os.path.join(slozka, "obrazky")
        for jmeno in sorted(os.listdir(obrazky)) if os.path.isdir(obrazky) else []:
            z.write(os.path.join(obrazky, jmeno), f"obrazky/{jmeno}", compress_type=zipfile.ZIP_STORED)
    velikost = os.path.getsize(balik)
    adresa = f"{url}/api/rody/{rod_id}/nahrani"
    with open(balik, "rb") as data:
        pozadavek = urllib.request.Request(adresa, data=data, method="POST", headers={
            "Authorization": f"Bearer {klic}", "Content-Type": "application/zip", "Content-Length": str(velikost),
            "User-Agent": "familysaga-prevod"})
        try:
            with urllib.request.urlopen(pozadavek, timeout=300) as odpoved:
                vysledek, ok = json.loads(odpoved.read().decode("utf-8")), True
        except urllib.error.HTTPError as ex:
            telo = ex.read().decode("utf-8", errors="replace")
            try:
                vysledek = json.loads(telo)
            except ValueError:
                vysledek = {"chyby": [f"HTTP {ex.code}: {telo[:300]}"]}
            ok = False
        except (urllib.error.URLError, OSError) as ex:
            print(f"  Appka na {url} neodpovídá ({getattr(ex, 'reason', ex)}). Běží? Data se pošlou příště, stav se neztratí.")
            return False
    if ok and vysledek.get("bezeZmeny"):
        print(f"  Appka {url} už tahle data má (dávka {vysledek['davka']}), nic se nezměnilo.")
    elif ok:
        z = vysledek.get("zmeny") or {}
        print(f"  Nahráno do {url}: dávka {vysledek['davka']}, {vysledek['osob']} osob, {vysledek['zapisu']} zápisů,"
              f" {vysledek['obrazku']} obrázků ({velikost / 1024 / 1024:.1f} MB).")
        if z:
            print(f"    změny: osoby +{z['noveOsoby']} ~{z['zmeneneOsoby']} -{z['odebraneOsoby']},"
                  f" zápisy +{z['noveZapisy']} ~{z['zmeneneZapisy']} -{z['odebraneZapisy']}, nové obrázky {z['noveObrazky']}")
        strety = vysledek.get("strety") or []
        if strety:
            print(f"    STŘETY ({len(strety)}): tyhle údaje mezitím někdo upravil v appce jinak, nepřepsaly se"
                  " a čekají na rozhodnutí správce (v appce záložka Změny):")
            for s in strety[:20]:
                print(f"      {s['cil']} {s['klic']}, {s['pole']}: v appce {s['appka']}, ve výzkumu {s['zdroj']}")
            if len(strety) > 20:
                print(f"      ... a dalších {len(strety) - 20}")
        chybi = vysledek.get("chybi") or {}
        # Erby obcí doplňuje komunita (uživatel): obec bez erbu se musí říct, jinak skončí tichem (docs/chybi-v-appce.md).
        obce = chybi.get("obceBezErbu") or []
        if obce:
            print(f"    ERBY, k těmhle obcím appka nemá znak ({len(obce)}): "
                  + ", ".join(o["obec"] + (" (návrh čeká na schválení)" if o.get("navrh") else "") for o in obce)
                  + ". Úřední znak obce jde přidat: familysaga.py erb (osada bez vlastního znaku má znak obce, ke které patří).")
        povolani = chybi.get("povolaniBezIkony") or []
        if povolani:
            print(f"    IKONY, povolání bez ikony ({len(povolani)}, nahlášeno autorům appky): "
                  + ", ".join(f"{p['povolani']} ({p['osob']})" for p in povolani[:15]) + (" a další" if len(povolani) > 15 else ""))
        # Povolání, které appka nepřečte (moc dlouhý údaj): opravit ve výzkumu, jinak karta ukáže jiný údaj.
        neprectena = chybi.get("povolaniNeprectena") or []
        if neprectena:
            print(f"    POVOLÁNÍ, appka je nepřečte ({len(neprectena)}), přepiš je na tvar „švec a kostelník ve Lhotě (sutor; 1710)“,"
                  " povolání na začátek, latinu a doplňky až za místo:")
            for p in neprectena[:20]:
                print(f"      {p['osoba']}: „{p['fakt']}“")
        varianty, pribehy = chybi.get("maloVariantKreseb") or [], chybi.get("pribehyBezKresby") or []
        if varianty:
            print("    KRESBY, hodily by se další varianty: "
                  + ", ".join(f"{v['tema']} +{v['hodilyBySe']} (opakuje se u {v['osob']} osob)" for v in varianty))
        if pribehy:
            print(f"    KRESBY, příběhy bez kresby na míru ({len(pribehy)}): "
                  + ", ".join(f"„{p['nazev']}“" for p in pribehy[:15]) + (" a další" if len(pribehy) > 15 else ""))
    else:
        print(f"  Appka balík ODMÍTLA ({adresa}):")
        for c in vysledek.get("chyby", []):
            print(f"    chyba: {c}")
    for u in vysledek.get("upozorneni", []):
        print(f"    upozornění: {u}")
    return ok


def stav_v_appce(projekt, url, klic, rod_id):
    """Má appka poslední stav výzkumu? Vrací (True/False/None, popis); None = nejde zjistit.
    Zdroj každého nahrání nese „stav <commit>“ (commit výzkumu, ze kterého se nahrávalo). Když se od něj
    nezměnil žádný nahrávaný soubor (data/<SOUBORY>, vyrezy/), appka je aktuální."""
    if not klic:
        return None, "chybí klíč (Nastavení rodokmenu, Nahrávání z výzkumu)"
    pozadavek = urllib.request.Request(f"{url}/api/rody/{rod_id}/davky", headers={"Authorization": f"Bearer {klic}"})
    try:
        with urllib.request.urlopen(pozadavek, timeout=30) as odpoved:
            davky = json.loads(odpoved.read().decode("utf-8"))
    except urllib.error.HTTPError as ex:
        return None, f"appka odpověděla {ex.code}: {ex.read().decode('utf-8', errors='replace')[:200]}"
    except (urllib.error.URLError, OSError) as ex:
        return None, f"appka na {url} neodpovídá ({getattr(ex, 'reason', ex)})"
    head = (git(projekt, "rev-parse", "HEAD") or "").strip()
    if not head:
        return None, "složka výzkumu nemá uložené změny (git)"
    # Vlastní obrázky zajímavostí a příběhu rodu (řádek *Obrázek:* nebo hlavička obrazek: s cestou) se nahrávají
    # taky: jejich změna = appka je pozadu.
    p = pribeh(soubor_v_commitu(projekt, head, "pribeh.md"))
    obrazky = sorted({h for h in [z[3] for z in zajimavosti(soubor_v_commitu(projekt, head, "zajimavosti.md"))]
                      + [h for _, h in (p["obrazky"] if p else [])]
                      for druh, h in [hodnota_obrazku(h)] if druh == "soubor" and not os.path.isabs(h)})
    for d in sorted(davky, key=lambda d: d.get("cas") or "", reverse=True):
        m = re.search(r"stav ([0-9a-f]{40})", d.get("zdroj") or "")
        if not m or git(projekt, "cat-file", "-e", m.group(1) + "^{commit}") is None:
            continue
        rozdil = git(projekt, "diff", "--name-only", m.group(1), head, "--", *[f"data/{s}" for s in SOUBORY], "vyrezy/",
                     *[h.replace("\\", "/") for h in obrazky])
        if rozdil is None:
            continue
        if not rozdil.split():
            return True, "appka má všechno, co je ve výzkumu uložené"
        datum = (git(projekt, "log", "-1", "--format=%cI", m.group(1)) or "").strip()[:10]
        return False, f"od posledního nahrání ({datum}) přibyly ve výzkumu změny, které appka ještě nemá"
    return False, "z tohoto výzkumu appka zatím nemá žádné nahrání"


def neprevzate_zmeny(stav, url, klic, rod_id):
    """Změny z appky, které výzkum ještě nemá. Vrací (text nebo None, smí se nahrát?).
    Nahrát se nesmí, když by se tím něco ztratilo nebo zdvojilo: při prvním nahrání výzkumu nemá appka s čím
    porovnávat a platil by výzkum; nová osoba z appky může stát na místě, kde má výzkum někoho jiného."""
    import zmeny  # až tady: zmeny.py čte výzkum přes tenhle soubor
    try:
        nove = zmeny.stahni(url, klic, rod_id, zmeny.prevzato_do(stav.get("appka"), rod_id, url)).get("zmeny") or []
        zbyva, obsazene = zmeny.chybi_ve_vyzkumu(nove, stav)
        if not zbyva:
            return None, True
        pozadavek = urllib.request.Request(f"{url}/api/rody/{rod_id}/davky", headers={"Authorization": f"Bearer {klic}"})
        with urllib.request.urlopen(pozadavek, timeout=30) as odpoved:
            poprve = not any("vyzkum.py" in (d.get("zdroj") or "") for d in json.loads(odpoved.read().decode("utf-8")))
    except (zmeny.Nejde, urllib.error.URLError, OSError, ValueError) as ex:
        return f"nepodařilo se zjistit, co se změnilo v appce ({ex})", True
    text = f"výzkum ještě nemá {len(zbyva)} změn, které jsou v appce. Vypíše je zmeny.py . --rod {rod_id}"
    if obsazene:
        return text + "; některá nová osoba stojí na místě, kde má výzkum někoho jiného", False
    if poprve:
        return text + "; první nahrání výzkumu by je přepsalo", False
    return text + " (nahrání je nepřepíše)", True


def vypis_praci(projekt, odmitnuto):
    """Podněty z bádání, které čekají na zpracování, a pokyny v CLAUDE.md projektu. Čte se z disku."""
    import nastav_projekt  # až tady: používá tenhle soubor
    cekaji = podnety.cekajici(*(podnety.cti(projekt, s).replace("\r\n", "\n") for s in (podnety.SOUBOR, "zajimavosti.md")))
    if cekaji:
        print(f"PODNĚTY Z BÁDÁNÍ: {len(cekaji)} čeká na zpracování: {'; '.join(n for n, _, _ in cekaji[:5])}"
              f"{f' a dalších {len(cekaji) - 5}' if len(cekaji) > 5 else ''}. Celé je vypíše podnety.py.")
    stav = nastav_projekt.stav_pokynu(projekt)
    if stav == "zastarale":
        print("POKYNY V PROJEKTU jsou ze starší verze skillu: pusť nastav_projekt.py a řekni uživateli, co přibylo.")
    elif stav == "chybi" and "pokyny-v-projektu" not in odmitnuto:
        print("POKYNY V PROJEKTU chybí, bádání pro FamilySaga nic nesbírá. Nabídni je [pokyny-v-projektu] (nastav_projekt.py).")


def vypis_nabidky(projekt):
    """Co by šlo v appce doplnit a matriky to nevyřeší. Bere poslední uložený stav výzkumu, nic neposílá."""
    commit = (git(projekt, "rev-parse", "HEAD") or "").strip() or None
    if commit and git(projekt, "cat-file", "-e", f"{commit}:data/osoby.py") is None:
        commit = None  # výzkum v gitu ještě není uložený: čte se z disku
    stav = nacti_stav(projekt, commit)
    try:
        odmitnuto = nabidky.odmitnute(projekt)
    except ValueError as ex:  # výzkum už může být nahraný, kvůli nabídkám se nekončí chybou
        print(f"NABÍDKY nevypisuji: {ex}. Oprav ho, jinak by se nabízelo i to, co uživatel odmítl.")
        return
    vypis_praci(projekt, odmitnuto)
    seznam = nabidky.nabidky_vyzkumu(stav, osoby(stav), odmitnuto)
    if not seznam:
        print("NABÍDKY: nic dalšího k doplnění.")
        return
    print("NABÍDKY, co by šlo v appce doplnit (nabídni jednu nebo dvě, vlastními slovy):")
    for k, nazev, text in seznam:
        print(f"  {nazev} [{k}]: {text}")
    print("  Co uživatel odmítne, zapiš: familysaga.py odmitnuto <klíč v hranaté závorce>. Uživateli klíče neříkej.")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("projekt", nargs="?", default=".", help="složka výzkumu (obsahuje data/osoby.py)")
    ap.add_argument("--rod", help="označení rodokmenu z adresy appky (familysaga.eu/rod/<označení>)")
    ap.add_argument("--ano", action="store_true", help="opravdu nahrát (uživatel to potvrdil)")
    ap.add_argument("--stav", action="store_true",
                    help="jen zjistit, jestli appka má poslední uložený stav výzkumu (nic neposílá); kód 0 = má, 1 = nemá, 2 = nejde zjistit")
    ap.add_argument("--jen-kdyz-chybi", action="store_true",
                    help="s --ano: nahrát, jen když appka nemá poslední uložený stav výzkumu")
    ap.add_argument("--nabidky", action="store_true", help="jen vypsat, co by šlo v appce doplnit (nic neposílá)")
    ap.add_argument("--url", help="adresa appky (jinak FAMILYSAGA_URL, ~/.familysaga.json, https://familysaga.eu)")
    a = ap.parse_args()
    if not a.rod and not a.nabidky:
        ap.error("chybí --rod (označení rodokmenu z adresy appky)")
    if a.jen_kdyz_chybi and not a.ano:
        ap.error("--jen-kdyz-chybi patří k --ano (bez --ano se nic neposílá)")

    projekt = os.path.abspath(a.projekt)
    if a.nabidky:
        vypis_nabidky(projekt)
        return
    rod_id = slug(a.rod)
    url, klic = nastaveni_nahravani(a.url, None)
    if a.stav:
        ma, popis = stav_v_appce(projekt, url, klic, rod_id)
        print(("APPKA JE AKTUÁLNÍ: " if ma else "APPKA JE POZADU: " if ma is False else "NEJDE ZJISTIT: ") + popis + ".")
        if ma is False:
            print("Nabídni uživateli nahrání (vyzkum.py bez --stav ukáže co, s --ano po souhlasu nahraje).")
        sys.exit(0 if ma else 1 if ma is False else 2)
    if a.jen_kdyz_chybi:
        ma, popis = stav_v_appce(projekt, url, klic, rod_id)
        if ma is None:
            print(f"POZOR: appka nejspíš NEMÁ poslední data výzkumu, {popis}. Až půjde, pusť tenhle příkaz znovu.")
            sys.exit(2)
        if ma:
            print(f"Appka je aktuální: {popis}.")
            return
        print(f"Appka je pozadu: {popis}. Nahrávám.")
    docasna = tempfile.mkdtemp(prefix="familysaga-")
    cil = os.path.join(docasna, rod_id)
    try:
        stav, pridano, zmeneno, aktualizace = historie(projekt)
        _, obrazky, _ = zapis_xml(rod_id, stav, pridano, zmeneno, aktualizace, cil, projekt)
        zkopiruj_obrazky(projekt, obrazky, cil)
        slozka_vyrezu = os.path.join(projekt, "vyrezy")
        vyrezy = {j: c for j, c in obrazky.items() if os.path.dirname(c) == slozka_vyrezu}
        chyby, upozorneni, prehled = zkontroluj(stav, projekt, url, vyrezy)

        lide = osoby(stav)
        predku = sum(1 for o in lide.values() if "kekule" in o)
        generaci = max((o["kekule"].bit_length() for o in lide.values() if "kekule" in o), default=0)
        bez_vyrezu = len(zapisy(stav)) + len(dokumenty(stav)) - len(vyrezy)
        print(f"Výzkum ve složce {projekt}:")
        print(f"  {predku} předků v {generaci} generacích, {len(lide) - predku} dalších příbuzných,")
        print(f"  {len(zapisy(stav))} zápisů z matrik, {len(dokumenty(stav))} rodinných dokladů, {len(obrazky)} obrázků,"
              f" {len(zajimavosti(stav.get('zajimavosti')))} příběhů a zajímavostí, {len(aktualizace)} uložených změn v historii.")
        for radek in prehled:
            print(f"  {radek[0].upper()}{radek[1:]}.")
        if bez_vyrezu > 0:
            print(f"  Upozornění: {bez_vyrezu} zápisů nemá výřez ve složce vyrezy/, nahrají se bez obrázku.")
        for u in upozorneni:
            print(f"  Upozornění: {u}")
        if chyby:
            print(f"  CHYBY ({len(chyby)}), kvůli kterým nic nepošlu. Oprav je ve výzkumu (data/zajimavosti.md, data/pribeh.md):")
            for c in chyby:
                print(f"    {c}")
        posledni = aktualizace[-1] if aktualizace else None
        if posledni and posledni["commit"]:
            print(f"  Poslední uložená změna {posledni['datum'][:10]}: {posledni['popis']}")
            if git(projekt, "status", "--porcelain", "--", "data/"):
                print("  POZOR: ve složce data/ jsou změny, které nástroj Rodokmen ještě neuložil (commit)."
                      " Ty se nenahrají. Nejdřív je ulož.")
        print("  O žijících osobách appka uloží jen jméno, rok narození a povolání.")

        smi = True
        if klic:
            text_zmen, smi = neprevzate_zmeny(stav, url, klic, rod_id)
            if text_zmen:
                print(f"  ZMĚNY Z APPKY: {text_zmen}.")

        if chyby:
            if a.ano:
                sys.exit("Nic jsem neposlal: výzkum má chyby (viz výše).")
            print(f"Nic jsem neposlal. Cíl: {url}/rod/{rod_id}. Po opravě chyb ukaž přehled znovu a s --ano nahraj.")
            return
        if not a.ano:
            print(f"Zatím jsem nic neposlal. Cíl: {url}/rod/{rod_id}. Až to uživatel potvrdí, spusť znovu s --ano.")
            return
        if not klic:
            sys.exit("Chybí klíč. V appce: Nastavení rodokmenu, Nahrávání z výzkumu, vytvořit klíč. Appka ukáže obsah"
                     " souboru .familysaga.json: uložte ho do své domovské složky.")
        if not smi:
            sys.exit("Nic jsem neposlal: nejdřív převezmi změny z appky do výzkumu (zmeny.py), ulož je a potvrď převzetí.")
        popis = posledni["popis"] if posledni else None
        zdroj = f"vyzkum.py, výzkum {posledni['id']}" if posledni else "vyzkum.py"
        # Commit výzkumu, ze kterého se nahrává: podle něj --stav pozná, že appka je aktuální.
        if head := (git(projekt, "rev-parse", "HEAD") or "").strip():
            zdroj += f", stav {head}"
        if not nahraj(cil, rod_id, url, klic, popis, zdroj):
            sys.exit(1)
        if not a.jen_kdyz_chybi:  # háček po commitu nabídky nevypisuje, chodil by s nimi po každém uložení
            vypis_nabidky(projekt)
    finally:
        shutil.rmtree(docasna, ignore_errors=True)


if __name__ == "__main__":
    main()
