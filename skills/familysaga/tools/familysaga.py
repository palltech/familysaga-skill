#!/usr/bin/env python3
"""Pomocník převodního skillu FamilySaga: z pracovního souboru rodokmen.json udělá balík a nahraje ho do appky.

AI plní jen rodokmen.json (osoby a kdo je čí otec a matka). Tenhle program:
  popis     stáhne z appky platný popis toho, co appka umí a jak ji naplnit (uloží appka.md)
  kontrola  zkontroluje rodokmen.json, vypíše souhrn a příležitosti, co by šlo doplnit
  balik     sestaví balík pro FamilySaga (rodokmen.xml, nahrani.json, obrazky/) a ZIP
  nahraj    sestaví balík a pošle ho do appky (bez --ano jen ukáže, co by poslal)
  stav      jestli appka má poslední podobu rodokmen.json (nic neposílá; kód 0 = má, 1 = nemá)
  odmitnuto zapíše nabídku, kterou uživatel odmítl, ať se nenabízí znovu (klíč z výpisu v hranaté závorce)
  chybi     zeptá se appky, co rodokmenu chybí: obce bez erbu, povolání bez ikony, erby čekající na schválení
  nastroj   ukáže nebo zapíše, jaký nástroj na obrázky uživatel má (chatgpt, gemini, jiny, zadny)
  prompt    napíše zadání na jeden obrázek k příběhu ve stylu kreseb appky (nic neposílá)
  kresby    z hotového obrázku nebo archu udělá kresby jako v appce
  navrhy    pošle autorům appky nápady na obecné kresby a ikony (bez ptaní, uživatel to ale musí vědět a může to vypnout)
  propoj    za jednorázový kód z appky vyzvedne klíč a uloží ho do ~/.familysaga.json (klíč nevypisuje)
  erb       přidá erb k obci, ke které ho appka nemá (komunitní erby; bez --ano jen ukáže, co by poslal)

Použití (ze složky s rodokmen.json):
    python -I -X utf8 <skill>/tools/familysaga.py popis
    python -I -X utf8 <skill>/tools/familysaga.py kontrola rodokmen.json
    python -I -X utf8 <skill>/tools/familysaga.py nahraj rodokmen.json --popis "První převod z tabulky" --ano

Adresa appky a klíč: soubor ~/.familysaga.json ({"url": "...", "klic": "fs_..."}) nebo proměnné
FAMILYSAGA_URL a FAMILYSAGA_KLIC. Soubor zapíše příkaz propoj. Klíč nikdy nepatří do složky s rodokmenem
ani do rozhovoru, jednorázový kód k propojení do rozhovoru smí.
Jen standardní knihovna Pythonu, nic se neinstaluje.
"""
import argparse, hashlib, json, os, re, shutil, sys, urllib.error, urllib.parse, urllib.request, zipfile
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nabidky  # noqa: E402  (stejná složka: domy předků a paměť na odmítnuté nabídky)
import obrazky  # noqa: E402  (stejná složka: kresby na míru a návrhy obrázků)
import vyzkum  # noqa: E402  (stejná složka: obrázky zajímavostí, příběh rodu a sada kreseb appky jako u výzkumu)

for _s in (sys.stdout, sys.stderr):
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8", errors="replace")

VYCHOZI_URL = "https://familysaga.eu"
STAVY = {"doc", "prob", "fam", "mh", "unk"}
ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,60}$")
KLIC = re.compile(r"^[a-z0-9][a-z0-9_]{0,100}$")
OBRAZKY = {".jpg": b"\xff\xd8\xff", ".jpeg": b"\xff\xd8\xff", ".png": b"\x89PNG", ".webp": b"RIFF"}
ROK = re.compile(r"(?<!\d)(1[5-9]\d\d|20\d\d)(?!\d)")
ZNACKY = ("*", "~", "×", "†", "pohřben")


CHYBI_KLIC = ("Chybí klíč. V appce: Nastavení, záložka Data, Nahrávání z výzkumu, Propojit s AI. Appka ukáže kód,"
              " ten předejte příkazem „familysaga.py propoj <kód>“ a klíč se uloží sám.")
RUCNE = ("Jde to i ručně: v appce Nastavení, záložka Data, Nahrávání z výzkumu, Ruční postup. Appka ukáže obsah"
         " souboru .familysaga.json, ten si uživatel uloží do své domovské složky sám.")


class Chyba(Exception):
    pass


def soubor_nastaveni():
    return os.path.join(os.path.expanduser("~"), ".familysaga.json")


def nastaveni():
    """Adresa appky a klíč: proměnné prostředí, jinak ~/.familysaga.json."""
    url, klic = os.environ.get("FAMILYSAGA_URL"), os.environ.get("FAMILYSAGA_KLIC")
    soubor = soubor_nastaveni()
    if os.path.isfile(soubor):
        try:
            with open(soubor, encoding="utf-8-sig") as f:
                n = json.load(f)
            url, klic = url or n.get("url"), klic or n.get("klic")
        except (ValueError, OSError) as ex:
            raise Chyba(f"Soubor {soubor} nejde přečíst: {ex}")
    return (url or VYCHOZI_URL).rstrip("/"), klic


def nacti(cesta):
    try:
        with open(cesta, encoding="utf-8-sig") as f:
            return json.load(f)
    except OSError as ex:
        raise Chyba(f"{cesta}: {ex}")
    except ValueError as ex:
        raise Chyba(f"{cesta} není platný JSON: {ex}")


def seznam_fotek(o):
    """Pole fotky u osoby: seznam, nebo rovnou jedna fotka."""
    f = o.get("fotky") or []
    return f if isinstance(f, list) else [f]


def otisk(x):
    return hashlib.sha256(json.dumps(x, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def seznam(x):
    return [str(i).strip() for i in (x or []) if str(i).strip()]


def idcka(x):
    """Pole partner a sourozenec: jedno id, nebo seznam."""
    return seznam([x] if isinstance(x, str) else x)


def vazby_osoby(oid, podle, kekule, vztah, partneri, sourozenci):
    """Vazby příbuzného pro appku: čí je dítě, partner a sourozenec (jen lidé, kteří se přenášejí)."""
    def je(i):
        return i in kekule or i in vztah

    def rodice(i):
        return [podle[i][r] for r in ("otec", "matka") if podle[i].get(r) and je(podle[i][r])]
    # Druhý rodič společného dítěte je partner, i když to nikdo nenapsal.
    druzi = {r for d in podle if je(d) and oid in rodice(d) for r in rodice(d) if r != oid}
    # Mezi dvěma příbuznými stačí vazba u jednoho z nich.
    v = [("rodic", r) for r in rodice(oid)]
    v += [("partner", r) for r in sorted(partneri.get(oid, set()) | druzi) if r in kekule or (r in vztah and oid < r)]
    v += [("sourozenec", r) for r in sorted(sourozenci.get(oid, set()))
          if (r in kekule or (r in vztah and oid < r)) and not set(rodice(oid)) & set(rodice(r))]
    return [x for i, x in enumerate(v) if x[1] not in [y[1] for y in v[:i]]]


# ---------- rozbor a kontrola ----------

def rozbor(data, slozka, url=None):
    """Zkontroluje pracovní soubor a spočítá místa ve stromu. Vrací (chyby, upozorneni, strom).
    url = adresa appky, podle jejíhož popisu se ověří názvy kreseb u zajímavostí (bez ní z nastavení)."""
    chyby, upo = [], []
    osoby = data.get("osoby") or []
    if not isinstance(osoby, list) or not osoby:
        return ["V souboru nejsou žádné osoby (pole „osoby“)."], upo, None
    podle = {}
    for i, o in enumerate(osoby, 1):
        oid = str(o.get("id") or "")
        if not ID.match(oid) or oid.startswith("app-"):
            chyby.append(f"osoba č. {i} ({o.get('jmeno') or '?'}): id „{oid}“ není platné (malá písmena, číslice, - a _, nezačíná app-).")
            continue
        if oid in podle:
            chyby.append(f"id „{oid}“ mají dvě osoby ({podle[oid].get('jmeno')} a {o.get('jmeno')}).")
            continue
        podle[oid] = o
        if not str(o.get("jmeno") or "").strip():
            chyby.append(f"osoba „{oid}“ nemá jméno.")
        if o.get("stav") and o["stav"] not in STAVY:
            chyby.append(f"osoba „{oid}“: neznámý stav „{o['stav']}“ (doc, prob, fam, mh, unk).")
        if o.get("pohlavi") and o["pohlavi"] not in ("M", "F"):
            chyby.append(f"osoba „{oid}“: pohlaví má být M nebo F.")
    for oid, o in podle.items():
        for role, chci in (("otec", "M"), ("matka", "F")):
            r = o.get(role)
            if not r:
                continue
            if r not in podle:
                chyby.append(f"osoba „{oid}“: {role} „{r}“ v souboru není.")
            elif r == oid:
                chyby.append(f"osoba „{oid}“ je sama sobě rodičem.")
            elif podle[r].get("pohlavi") and podle[r]["pohlavi"] != chci:
                upo.append(f"osoba „{oid}“: {role} „{r}“ má jiné pohlaví, než role čeká.")
        chyby += vyzkum.chyby_vzpominek(f"osoba „{oid}“", o.get("vzpominky") or [])
        if o.get("sourozenci"):
            # Seznam jen se jmény FamilySaga zrušila. Kdo z něj už v appce je, má tam id <id osoby>-sib-<jméno>.
            chyby.append(f"osoba „{oid}“: pole sourozenci už FamilySaga nevede, každý sourozenec je osoba. Zapiš je mezi osoby"
                         f" (otec a matka jako u „{oid}“, nebo \"sourozenec\": \"{oid}\") a pole smaž. Id, ať se v appce nezdvojí: "
                         + ", ".join(f"„{r}“ = {vyzkum.id_sourozence(oid, re.sub(r'\s*\(.*$', '', str(r)).strip() or str(r)[:60])}"
                                     for r in seznam(o["sourozenci"])) + ".")
        for role in ("partner", "sourozenec"):
            for r in idcka(o.get(role)):
                if r not in podle:
                    chyby.append(f"osoba „{oid}“: {role} „{r}“ v souboru není.")
                elif r == oid:
                    chyby.append(f"osoba „{oid}“ je sama sobě: {role}.")
    vychozi = data.get("vychozi")
    if vychozi not in podle:
        chyby.append(f"výchozí osoba („vychozi“: „{vychozi}“) v souboru není.")
    if chyby:
        return chyby, upo, None

    # Kekulého čísla: výchozí 1, otec 2n, matka 2n+1. Při sňatku příbuzných platí menší číslo.
    kekule, fronta = {}, [(vychozi, 1)]
    while fronta:
        oid, k = fronta.pop(0)
        if k > 2 ** 40:
            chyby.append(f"osoba „{oid}“: rodiče tvoří kruh (někdo je svým vlastním předkem).")
            break
        if oid in kekule:
            if k < kekule[oid]:
                kekule[oid] = k
            else:
                continue
        else:
            kekule[oid] = k
        o = podle[oid]
        if o.get("otec"):
            fronta.append((o["otec"], 2 * k))
        if o.get("matka"):
            fronta.append((o["matka"], 2 * k + 1))
    if chyby:
        return chyby, upo, None

    # Partneři a sourozenci platí z obou stran, ať je zapsaný u kohokoli.
    partneri, sourozenci = {}, {}
    for oid, o in podle.items():
        for role, kam in (("partner", partneri), ("sourozenec", sourozenci)):
            for r in idcka(o.get(role)):
                kam.setdefault(oid, set()).add(r)
                kam.setdefault(r, set()).add(oid)

    vztah, mimo = {}, []
    for oid, o in podle.items():
        if oid in kekule:
            continue
        p = o.get("patri_k")
        if p:
            if p in kekule:
                vztah[oid] = kekule[p]
            else:
                chyby.append(f"osoba „{oid}“: patri_k „{p}“ není přímý předek výchozí osoby.")
            continue
        # Dítě předka, které samo předkem není = sourozenec předka o generaci níž.
        rodic = next((kekule[o[r]] for r in ("otec", "matka") if o.get(r) in kekule), None)
        if rodic is not None:
            vztah[oid] = max(rodic // 2, 1)
        else:
            mimo.append(oid)
    # Manželé, děti a sourozenci příbuzných patří ke stejnému předkovi jako ten, přes koho jsou v rodině.
    while mimo:
        nalezeno = {}
        for oid in mimo:
            o = podle[oid]
            blizci = [o[r] for r in ("otec", "matka") if o.get(r)] + sorted(partneri.get(oid, set()) | sourozenci.get(oid, set()))
            # Druhý rodič dítěte, které už v rodině je (třeba druhá manželka jen jako matka nevlastního bratra).
            blizci += [x[r] for x in podle.values() if oid in (x.get("otec"), x.get("matka"))
                       for r in ("otec", "matka") if x.get(r) not in (None, "", oid)]
            ke = next((b for b in blizci if b in kekule or b in vztah), None)
            if ke is not None:
                nalezeno[oid] = kekule.get(ke) or vztah[ke]
        if not nalezeno:
            break
        vztah.update(nalezeno)
        mimo = [i for i in mimo if i not in nalezeno]
    vazby = {oid: v for oid in vztah if (v := vazby_osoby(oid, podle, kekule, vztah, partneri, sourozenci))}
    for oid in mimo:
        upo.append(f"osoba „{oid}“ ({podle[oid].get('jmeno')}) není předek ani nepatří k žádnému předkovi (patri_k): do appky se nepřenese.")

    # Doklady a obrázky.
    doklady, obrazky = {}, {}
    for d in data.get("doklady") or []:
        k = str(d.get("klic") or "")
        if not KLIC.match(k):
            chyby.append(f"doklad „{k}“: klíč má být malými písmeny bez diakritiky, s podtržítky.")
            continue
        if k in doklady:
            chyby.append(f"klíč dokladu „{k}“ je dvakrát.")
            continue
        doklady[k] = d
        if not str(d.get("nazev") or "").strip():
            upo.append(f"doklad „{k}“ nemá název.")
        obr = d.get("obrazek")
        if obr:
            cesta = obr if os.path.isabs(obr) else os.path.join(slozka, obr)
            pripona = os.path.splitext(obr)[1].lower()
            if pripona not in OBRAZKY:
                chyby.append(f"doklad „{k}“: obrázek musí být JPG, PNG nebo WebP ({obr}).")
            elif not os.path.isfile(cesta):
                chyby.append(f"doklad „{k}“: obrázek {obr} jsem nenašel.")
            elif os.path.getsize(cesta) > 25 * 1024 * 1024:
                chyby.append(f"doklad „{k}“: obrázek {obr} má přes 25 MB.")
            else:
                with open(cesta, "rb") as f:
                    if not f.read(12).startswith(OBRAZKY[pripona]):
                        chyby.append(f"doklad „{k}“: soubor {obr} není obrázek, za který se vydává.")
                obrazky[k] = (cesta, k + (".jpg" if pripona == ".jpeg" else pripona))
    for oid, o in podle.items():
        for k in seznam(o.get("doklady")):
            if k not in doklady:
                chyby.append(f"osoba „{oid}“ odkazuje na doklad „{k}“, který v souboru není.")
    pouzite = {k for o in podle.values() for k in seznam(o.get("doklady"))}
    for k in doklady:
        if k not in pouzite:
            upo.append(f"doklad „{k}“ nepatří k žádné osobě (pole „doklady“ u osoby).")

    # Fotky lidí: první je portrét. Soubory jsou relativně ke složce, do balíku jdou jako ostatní obrázky.
    fotky, soubory_fotek, ch = vyzkum.fotky_osob(
        {oid: (str(o.get("jmeno")), seznam_fotek(o)) for oid, o in podle.items() if o.get("fotky")}, slozka,
        {jmeno: cesta for cesta, jmeno in obrazky.values()})
    chyby += ch

    # Místa.
    mista = {}
    for m in data.get("mista") or []:
        n = str(m.get("nazev") or "").strip()
        try:
            lat, lon = float(m.get("lat")), float(m.get("lon"))
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                raise ValueError
        except (TypeError, ValueError):
            chyby.append(f"místo „{n}“: neplatné souřadnice (lat, lon v desetinných stupních).")
            continue
        if not n:
            chyby.append("místo bez názvu.")
        elif n in mista:
            chyby.append(f"místo „{n}“ je dvakrát.")
        else:
            mista[n] = (lat, lon)

    # Stavby: dohledané domy a kostely s tlačítkem na mapu u osoby.
    stavby = []
    for s in data.get("stavby") or []:
        n = str(s.get("nazev") or "").strip()
        druh = s.get("druh") or "jine"
        if not n:
            chyby.append("stavba bez názvu.")
            continue
        if n in {x["nazev"] for x in stavby}:
            chyby.append(f"stavba „{n}“ je dvakrát.")
            continue
        if druh not in ("dum", "kostel", "jine"):
            chyby.append(f"stavba „{n}“: druh má být dum, kostel nebo jine.")
        try:
            lat, lon = float(s.get("lat")), float(s.get("lon"))
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                raise ValueError
        except (TypeError, ValueError):
            chyby.append(f"stavba „{n}“: neplatné souřadnice (lat, lon v desetinných stupních).")
            continue
        try:
            vzor = re.compile(s.get("re") or re.escape(n), re.I)
        except re.error:
            chyby.append(f"stavba „{n}“: neplatný regulární výraz v poli re.")
            continue
        if not any(vzor.search(str(f)) for o in podle.values() for f in seznam(o.get("fakta"))):
            upo.append(f"stavba „{n}“ se nepozná v údajích žádné osoby, takže ji appka nikde neukáže (uprav pole re).")
        stavby.append({"nazev": n, "druh": druh, "lat": lat, "lon": lon, "re": s.get("re"), "popis": s.get("popis")})

    # Rody (linie): předek s číslem 8-15.
    rody = []
    for r in data.get("rody") or []:
        p = r.get("predek")
        if p not in kekule or not 8 <= kekule[p] <= 15:
            chyby.append(f"rod „{r.get('nazev')}“: „predek“ má být pradědeček nebo prababička výchozí osoby (místa 8-15 ve stromu).")
        else:
            rody.append((kekule[p], str(r.get("nazev") or "").strip(), str(r.get("popis") or "").strip()))

    # Příběh rodu (nepovinný): {"nazev": ..., "uvod": ..., "obrazek": obrázek úvodu, "text": markdown s kapitolami
    # „## Nadpis (roky)“ a řádky „*Obrázek:* ...“ v kapitolách}. Obrázky se zpracují níž, s obrázky zajímavostí.
    pribeh = None
    if data.get("pribeh") is not None:
        p = data["pribeh"]
        if not isinstance(p, dict):
            chyby.append("„pribeh“ má být objekt {\"nazev\": ..., \"uvod\": ..., \"text\": ...}.")
        elif not str(p.get("text") or "").strip():
            chyby.append("příběh rodu nemá text (pribeh.text).")
        else:
            if not str(p.get("nazev") or "").strip():
                upo.append("příběh rodu nemá název (pribeh.nazev), appka ho ukáže bez nadpisu.")
            text = vyzkum.bez_odkazu(str(p["text"]).replace("\r\n", "\n")).strip()
            obrazek = p.get("obrazek")
            if obrazek is not None and not isinstance(obrazek, str):
                chyby.append("pribeh.obrazek má být text: název kresby, „zadny“ nebo cesta k souboru.")
                obrazek = None
            pribeh = {"nazev": str(p.get("nazev") or "").strip(), "uvod": str(p.get("uvod") or "").strip() or None,
                      "text": text, "kapitol": len(re.findall(r"^## ", text, re.M)),
                      **vyzkum.rozloz_pribeh(text, obrazek)}

    # Obrázky u zajímavostí: kresba appky („mlyn“, „mlyn-2“), „zadny“, nebo soubor relativně ke složce.
    zajimavosti = [z for z in data.get("zajimavosti") or [] if isinstance(z, dict)]
    hodnoty, soubory, ch, up, _ = vyzkum.obrazky_zajimavosti(
        [(str(z.get("nazev") or "?"), z.get("obrazek")) for z in zajimavosti], slozka,
        (url or nastaveni()[0]).rstrip("/"), [slozka, os.getcwd()],
        obsazena={**{jmeno: cesta for cesta, jmeno in obrazky.values()}, **soubory_fotek})
    chyby += ch
    upo += up

    # Obrázky v příběhu rodu (úvod a kapitoly) stejně jako u zajímavostí; text pak nese jména souborů v balíku.
    soubory_pribehu = {}
    if pribeh:
        pribeh["text"], soubory_pribehu, ch, up, n = vyzkum.obrazky_pribehu(
            pribeh, slozka, (url or nastaveni()[0]).rstrip("/"), [slozka, os.getcwd()],
            obsazena={**{jmeno: cesta for cesta, jmeno in obrazky.values()}, **soubory_fotek, **soubory})
        pribeh["obrazku"] = n["soubor"] + n["kresba"]
        chyby += ch
        upo += [u for u in up if u not in upo]

    for oid, k in kekule.items():
        o = podle[oid]
        if k <= 7 and zije(o, k) and not ROK.search(str(o.get("roky") or "") + " ".join(seznam(o.get("fakta")))):
            upo.append(f"osoba „{oid}“ ({o.get('jmeno')}) nemá rok narození ani úmrtí: appka ji vezme jako žijící a nechá jen jméno."
                       " Zeptej se, jestli žije. Když ne, dej jí roky „† ?“ nebo známé roky.")

    strom = {"podle": podle, "kekule": kekule, "vztah": vztah, "vazby": vazby, "doklady": doklady, "obrazky": obrazky,
             "fotky": fotky, "soubory_fotek": soubory_fotek,
             "mista": mista, "stavby": stavby, "rody": sorted(rody), "pribeh": pribeh,
             "zajimavosti": list(zip(zajimavosti, hodnoty)), "obrazky_zajimavosti": soubory,
             "obrazky_pribehu": soubory_pribehu}
    return chyby, upo, strom


def zije(o, kekule):
    """Stejné pravidlo jako appka (zijici.md): bez úmrtí a narozen(a) v posledních 100 letech."""
    roky, fakta = str(o.get("roky") or ""), seznam(o.get("fakta"))
    if any(f.startswith("†") or f.lower().startswith("pohřben") for f in fakta):
        return False
    if re.search(r"\d\s*-\s*(\d|\?)", roky) or "†" in roky:
        return False
    zdroj = roky + " " + " ".join(f for f in fakta if f.startswith(("*", "~")))
    m = ROK.search(zdroj)
    if m:
        return datetime.now().year - int(m.group(1)) < 100
    return kekule is not None and kekule <= 7


def je_povolani(f):
    return not f.startswith(ZNACKY) and not f.lower().startswith("pohřben")


def prilezitosti(data, strom, odmitnuto=()):
    """Co appka umí ukázat a v datech pro to zatím nic není. Podklad pro nabídku uživateli."""
    podle, kekule = strom["podle"], strom["kekule"]
    prenesene = [o for i, o in podle.items() if i in kekule or i in strom["vztah"]]
    predci = [(k, podle[i]) for i, k in sorted(kekule.items(), key=lambda x: x[1])]
    zemreli = [(k, o) for k, o in predci if not zije(o, k)]
    cisla = set(kekule.values())
    ven = []

    def jmena(seznam_osob, n=6):
        j = [f"{o.get('jmeno')}" for _, o in seznam_osob[:n]]
        return ", ".join(j) + (f" a dalších {len(seznam_osob) - n}" if len(seznam_osob) > n else "")

    # První generace, která není úplná: tam je nejbližší místo, kde strom pokračuje.
    nejvyssi = max(k.bit_length() for k in cisla)
    for g in range(2, nejvyssi + 2):
        chybi = []
        for i, kk in sorted(kekule.items(), key=lambda x: x[1]):
            if kk.bit_length() != g - 1:
                continue
            kdo = [n for k, n in ((2 * kk, "otce"), (2 * kk + 1, "matku")) if k not in cisla]
            if kdo:
                chybi.append(f"{podle[i].get('jmeno')} (neznáme {' ani '.join(kdo)})")
        if chybi:
            ma = sum(1 for k in cisla if k.bit_length() == g)
            ven.append(("Strom", f"{g}. generace: známe {ma} z {2 ** (g - 1)} předků. Rodiče chybí u: " + "; ".join(chybi[:8])
                        + (f" a dalších {len(chybi) - 8}" if len(chybi) > 8 else "")))
            break
    bez_povolani = [(k, o) for k, o in predci if not any(je_povolani(f) for f in seznam(o.get("fakta")))]
    if bez_povolani:
        ven.append(("Povolání a ikony řemesel", f"bez povolání je {len(bez_povolani)} z {len(predci)} předků: {jmena(bez_povolani)}"))
    bez_narozeni = [(k, o) for k, o in zemreli if not any(f.startswith(("*", "~")) for f in seznam(o.get("fakta")))]
    if bez_narozeni:
        ven.append(("Narození", f"datum nebo místo narození chybí u {len(bez_narozeni)} předků: {jmena(bez_narozeni)}"))
    bez_umrti = [(k, o) for k, o in zemreli if not any(f.startswith("†") for f in seznam(o.get("fakta")))]
    if bez_umrti:
        ven.append(("Úmrtí a dožitý věk", f"úmrtí chybí u {len(bez_umrti)} předků: {jmena(bez_umrti)}"))
    bez_snatku = [(k, o) for k, o in zemreli if k % 2 == 0 and k > 1 and not any(f.startswith("×") for f in seznam(o.get("fakta")))]
    if bez_snatku:
        ven.append(("Sňatky", f"sňatek chybí u {len(bez_snatku)} párů: {jmena(bez_snatku)}"))
    # Místa: jména z faktů, která nemají souřadnice.
    ve_faktech = {}
    for o in prenesene:
        for f in seznam(o.get("fakta")):
            if f.startswith(("*", "~", "×", "†")):
                m = re.search(r"(?:\d{4}|\?)\s+([A-ZÁČĎÉĚÍŇÓŘŠŤÚŮÝŽ][^,;(]*?)(?:\s+čp\.|\s+č\.\s*p\.|,|;|\(|$)", f)
                if m:
                    ve_faktech[m.group(1).strip()] = ve_faktech.get(m.group(1).strip(), 0) + 1
    bez_polohy = sorted((n for n in ve_faktech if n not in strom["mista"] and nabidky.klic("poloha", n) not in odmitnuto), key=lambda n: -ve_faktech[n])
    if bez_polohy:
        ven.append(("Mapa a erby obcí", f"bez polohy je {len(bez_polohy)} míst z údajů: " + ", ".join(f"{n} [{nabidky.klic('poloha', n)}]" for n in bez_polohy[:10])
                    + (f" a dalších {len(bez_polohy) - 10}" if len(bez_polohy) > 10 else "")))
    elif not strom["mista"]:
        ven.append(("Mapa a erby obcí", "v údajích nejsou žádná místa: mapa i erby zůstanou prázdné."))
    linie = {k for k, _, _ in strom["rody"]}
    chybi_linie = sorted((k, podle[i]) for i, k in kekule.items() if 8 <= k <= 15 and k not in linie)
    if chybi_linie:
        ven.append(("Rody (linie příjmení)", f"bez názvu a popisu je {len(chybi_linie)} linií: {jmena(chybi_linie, 8)}"))
    vzory = [nabidky.vzor_stavby(s["nazev"], s.get("re")) for s in strom["stavby"] if s["druh"] != "kostel"]
    if domy := nabidky.nabidka_domu([(o.get("jmeno"), seznam(o.get("fakta"))) for _, o in zemreli], vzory, odmitnuto):
        ven.append(("Domy předků", domy))
    if not strom["doklady"]:
        ven.append(("Rodinné doklady", "žádný doklad: křestní a oddací listy, parte nebo stránky z kroniky jdou přiložit i s obrázkem."))
    else:
        bez_obr = [k for k, d in strom["doklady"].items() if not d.get("obrazek")]
        if bez_obr:
            ven.append(("Rodinné doklady", f"{len(bez_obr)} dokladů nemá obrázek: " + ", ".join(bez_obr[:6])))
    if not strom["fotky"]:
        ven.append(("Fotky lidí", "žádná fotka: stačí po jedné, první je portrét na kartě ve stromu i v detailu."))
    if not data.get("zajimavosti"):
        ven.append(("Příběhy a zajímavosti", "žádný příběh: rodinné vzpomínky, vojna, stěhování, řemeslo, dům."))
    elif not any(z.get("obrazek") for z in data["zajimavosti"] if isinstance(z, dict)):
        ven.append(("Obrázky u zajímavostí", f"u {len(data['zajimavosti'])} zajímavostí vybírá kresbu appka sama. Ke každé jde"
                    " dát vlastní fotku nebo sken (pole obrazek), jinou kresbu ze sady appky, nebo žádný obrázek."))
    if strom["pribeh"] and not strom["pribeh"]["obrazky"]:
        ven.append(("Obrázky v příběhu rodu", f"příběh rodu ({strom['pribeh']['kapitol']} kapitol) nemá žádný obrázek. Úvod"
                    " (pribeh.obrazek) i každá kapitola (řádek „*Obrázek:* ...“ pod nadpisem) můžou mít vlastní fotku nebo"
                    " sken, kresbu ze sady appky, nebo „zadny“."))
    if not strom["pribeh"] and nejvyssi >= 4:
        ven.append(("Příběh rodu", f"rodokmen má {nejvyssi} generací, ale žádný souvislý příběh rodu (pole pribeh):"
                    " appka ho ukáže jako vyprávění po kapitolách od nejstaršího předka k dnešku."))
    bez_sourozencu = sum(1 for k, o in predci if k > 1 and not any(v == k for v in strom["vztah"].values()))
    if bez_sourozencu:
        ven.append(("Sourozenci předků", f"u {bez_sourozencu} předků neznáme žádného sourozence."))
    nedolozeni = sum(1 for o in prenesene if (o.get("stav") or "fam") != "doc")
    if nedolozeni:
        ven.append(("Doložení matrikou", f"{nedolozeni} z {len(prenesene)} osob není doloženo matrikou: dohledat jdou bádáním s nástrojem Rodokmen."))
    return [n for n in ven if nabidky.klic(n[0]) not in odmitnuto]


def prijmeni(o):
    j = re.split(r",|\(| roz\.", str(o.get("jmeno") or ""))[0].split()
    return j[-1] if j else ""


def koren_slova(s):
    """Hrubý kmen příjmení: Novák, Nováková, Nowak -> stejná linie se pozná podle začátku."""
    return re.sub(r"(ová|á)$", "", s.lower())[:4]


def postrehy(data, strom, odmitnuto=()):
    """Čeho si v datech stojí za to všimnout: silná místa rodokmenu a co z nich jde udělat. Každý postřeh
    je věta pro uživatele („Všiml jsem si, že ...“), návrh, co s tím, a klíč pro odmítnutí. AI je nabízí po jednom."""
    podle, kekule = strom["podle"], strom["kekule"]
    podle_cisla = {k: podle[i] for i, k in kekule.items()}
    pribehy = " ".join(str(z.get("nazev") or "") + " " + str(z.get("text") or "") for z in data.get("zajimavosti") or [])
    ven = []

    # Dlouhá linie po otcích: materiál na souvislý příběh rodu.
    nejdelsi = (0, None, None)
    for k, o in podle_cisla.items():
        if k * 2 in podle_cisla:
            continue  # začínáme u nejstaršího známého muže linie
        if k % 2 or k == 1:
            continue
        retez, c = [o], k
        while c % 2 == 0 and c // 2 in podle_cisla:
            c //= 2
            retez.append(podle_cisla[c])
        if len(retez) > nejdelsi[0]:
            nejdelsi = (len(retez), o, retez[-1])
    if nejdelsi[0] >= 4 and prijmeni(nejdelsi[1]) and not strom["pribeh"]:
        ven.append((f"rod {prijmeni(nejdelsi[1])} má už {nejdelsi[0]} generací po sobě: od {nejdelsi[1].get('jmeno')} až k {nejdelsi[2].get('jmeno')}",
                    f"je to dost materiálu na souvislý příběh rodu, ne jen jednotlivé údaje. Nabídni sepsání příběhu „{prijmeni(nejdelsi[1])}“"
                    " do pole pribeh (název, úvodní věta, kapitoly „## Nadpis (roky)“ od nejstaršího předka k dnešku).",
                    nabidky.klic("pribeh-rodu")))

    # Řemeslo, které se dědilo z otce na syna.
    for k, o in sorted(podle_cisla.items()):
        otec = podle_cisla.get(2 * k)
        if not otec or k % 2 and k != 1:
            continue
        moje = {f.split()[0].lower() for f in seznam(o.get("fakta")) if je_povolani(f)}
        jeho = {f.split()[0].lower() for f in seznam(otec.get("fakta")) if je_povolani(f)}
        spolecne = sorted(moje & jeho)
        if spolecne and spolecne[0] not in pribehy.lower():
            ven.append((f"{otec.get('jmeno')} i jeho syn {o.get('jmeno')} byli oba „{spolecne[0]}“",
                        "řemeslo se v rodině dědilo. Zeptej se, jestli se o dílně, mlýně nebo živnosti něco vypráví, a nabídni krátký příběh.",
                        nabidky.klic("remeslo", spolecne[0], prijmeni(o))))
            break

    # Místo, kde rodina žila dlouho.
    mista = {}
    for k, o in podle_cisla.items():
        for f in seznam(o.get("fakta")):
            if f.startswith(("*", "~")):
                m = re.search(r"(?:\d{4}|\?)\s+([A-ZÁČĎÉĚÍŇÓŘŠŤÚŮÝŽ][^,;(]*?)(?:\s+čp\.|\s+č\.\s*p\.|,|;|\(|$)", f)
                if m:
                    mista.setdefault(m.group(1).strip(), set()).add(k.bit_length())
    for misto, generace in sorted(mista.items(), key=lambda x: -len(x[1])):
        if len(generace) >= 3:
            if misto in strom["mista"]:
                ven.append((f"v obci {misto} se narodily {len(generace)} generace předků",
                            "appka k ní ukáže erb a místo na mapě. Zeptej se, jestli rodina zná dům nebo číslo popisné, a nabídni krátký text o tom, co rodinu s obcí pojí.",
                            nabidky.klic("obec", misto)))
            else:
                ven.append((f"v obci {misto} se narodily {len(generace)} generace předků, ale obec nemá zapsanou polohu, takže u ní chybí erb i místo na mapě",
                            "nabídni doplnění polohy. U častého jména obce se zeptej na okres.",
                            nabidky.klic("poloha", misto)))
        break

    # Obce z údajů bez polohy = bez erbu.
    bez = sorted(m for m in mista if m not in strom["mista"] and nabidky.klic("poloha", m) not in odmitnuto)
    if bez and not any("nemá zapsanou polohu" in v for v, _, _ in ven):
        ven.append((f"u obce {bez[0]} chybí poloha" + (f" (a u dalších {len(bez) - 1})" if len(bez) > 1 else "") + ", proto k ní appka neukáže erb ani místo na mapě",
                    "nabídni doplnění. Polohu navrhni a nech potvrdit.", nabidky.klic("poloha", bez[0])))

    # Dlouhá poznámka, ze které by mohl být příběh.
    for k, o in sorted(podle_cisla.items()):
        p = str(o.get("poznamka") or "")
        if len(p) >= 160 and str(o.get("jmeno") or "").split()[0] not in pribehy and not zije(o, k):
            ven.append((f"u {o.get('jmeno')} je delší vzpomínka v poznámce",
                        "nabídni, že z ní bude krátký příběh na kartě předka. Piš jen to, co v poznámce je.",
                        nabidky.klic("poznamka", o.get("jmeno"))))
            break

    # Doklad bez obrázku.
    bez_obr = [d for d in strom["doklady"].values() if not d.get("obrazek")]
    if bez_obr:
        ven.append((f"doklad „{bez_obr[0].get('nazev')}“ je zapsaný, ale bez obrázku",
                    "zeptej se, jestli ho má uživatel doma. Stačí fotka mobilem.", nabidky.klic("doklad", bez_obr[0].get("klic"))))

    # Nejstarší předek: kam dál.
    nejstarsi = min(((int(m.group(1)), o) for o in podle_cisla.values()
                     for m in [ROK.search(str(o.get("roky") or "") + " " + " ".join(seznam(o.get("fakta"))))] if m),
                    key=lambda x: x[0], default=None)
    if nejstarsi and all((o.get("stav") or "fam") != "doc" for o in podle_cisla.values()):
        ven.append((f"nejstarší známý předek je {nejstarsi[1].get('jmeno')} (kolem roku {nejstarsi[0]}) a nic zatím není doloženo matrikou",
                    "řekni, že matriky z té doby bývají na internetu a že dál jde pokračovat bádáním s nástrojem Rodokmen. Nenaléhej.", nabidky.klic("badani")))
    return [p for p in ven if p[2] not in odmitnuto]


def souhrn(data, strom):
    kekule = strom["kekule"]
    generace = max(k.bit_length() for k in kekule.values())
    ziji = sum(1 for i, k in kekule.items() if zije(strom["podle"][i], k))
    koren = strom["podle"][data["vychozi"]]
    return (f"Výchozí osoba: {koren.get('jmeno')}. Předků {len(kekule)} v {generace} generacích, bočních příbuzných "
            f"{len(strom['vztah'])}, dokladů {len(strom['doklady'])} (s obrázkem {len(strom['obrazky'])}), "
            f"míst {len(strom['mista'])}, příběhů {len(data.get('zajimavosti') or [])}, příběh rodu "
            f"{'ano (kapitol: ' + str(strom['pribeh']['kapitol']) + ', obrázků: ' + str(strom['pribeh']['obrazku']) + ')' if strom['pribeh'] else 'ne'}. Žijících {ziji} "
            f"(appka u nich nechá jen jméno, rok narození a povolání).")


# ---------- balík ----------

def el(rodic, jmeno, text=None, **atributy):
    e = ET.SubElement(rodic, jmeno, {k: str(v) for k, v in atributy.items() if v not in (None, "")})
    if text:
        e.text = str(text)
    return e


def sestav(data, strom, slozka, popis):
    """Zapíše balík do <slozka>/familysaga-balik a ZIP vedle něj. Vrací (cesta k ZIP, rod, počet změn)."""
    rod = str(data.get("rod") or "").strip()
    if not ID.match(rod):
        raise Chyba("V rodokmen.json chybí „rod“: označení rodokmenu z adresy appky (familysaga.eu/tree/<označení>).")
    cil = os.path.join(slozka, "familysaga-balik")
    shutil.rmtree(cil, ignore_errors=True)
    os.makedirs(os.path.join(cil, "obrazky"))
    soubor_stavu = os.path.join(slozka, ".familysaga-stav.json")
    stav = nacti(soubor_stavu) if os.path.isfile(soubor_stavu) else {"aktualizace": [], "polozky": {}}
    podle, kekule, vztah = strom["podle"], strom["kekule"], strom["vztah"]

    obsah = {}
    for oid, o in podle.items():
        if oid in kekule or oid in vztah:
            # „sourozenci“ už pole není (vždy None): v otisku zůstává, ať se nezmění u všech osob naráz.
            obsah["osoba:" + oid] = otisk([o.get(k) for k in ("jmeno", "roky", "stav", "pohlavi", "fakta", "sourozenci", "poznamka", "doklady")]
                                          + [kekule.get(oid), vztah.get(oid)] + ([o["fotky"]] if o.get("fotky") else [])
                                          + ([strom["vazby"][oid]] if strom["vazby"].get(oid) else [])
                                          + ([{"vzpominky": o["vzpominky"]}] if o.get("vzpominky") else []))
    for k, d in strom["doklady"].items():
        obsah["doklad:" + k] = otisk(d)
    zmeny = [k for k, h in obsah.items() if stav["polozky"].get(k, {}).get("otisk") != h]
    if zmeny:
        ted = datetime.now(timezone.utc).astimezone()
        akt = "p" + ted.strftime("%y%m%d%H%M%S")
        stav["aktualizace"].append({"id": akt, "datum": ted.isoformat(timespec="seconds"), "popis": popis or "Převod podkladů"})
        for k in zmeny:
            puvodni = stav["polozky"].get(k)
            stav["polozky"][k] = {"otisk": obsah[k], "pridano": puvodni["pridano"] if puvodni else akt,
                                  "zmeneno": akt if puvodni else None}
    for k in [k for k in stav["polozky"] if k not in obsah]:
        del stav["polozky"][k]

    koren = ET.Element("rodokmen", id=rod, verze="1")
    el(koren, "nazev", data.get("nazev") or "Rodokmen")
    el(koren, "popis", data.get("popis"))
    if strom["pribeh"]:
        el(koren, "pribeh", strom["pribeh"]["text"], nazev=strom["pribeh"]["nazev"], uvod=strom["pribeh"]["uvod"])
    akce = el(koren, "aktualizace")
    for a in stav["aktualizace"]:
        el(akce, "aktualizace", a["popis"], id=a["id"], datum=a["datum"])
    rody = el(koren, "rody")
    for k, nazev, text in strom["rody"]:
        el(rody, "rod", text, kekule=k, nazev=nazev)
    osoby = el(koren, "osoby")
    poradi = sorted(kekule, key=lambda i: kekule[i]) + sorted(vztah, key=lambda i: (vztah[i], i))
    for oid in poradi:
        o, p = podle[oid], stav["polozky"]["osoba:" + oid]
        e = el(osoby, "osoba", id=oid, kekule=kekule.get(oid), vztah=vztah.get(oid), stav=o.get("stav") or "fam",
               pohlavi=o.get("pohlavi"), pridano=p["pridano"], zmeneno=p["zmeneno"])
        el(e, "jmeno", str(o.get("jmeno")).strip())
        el(e, "roky", o.get("roky"))
        for f in seznam(o.get("fakta")):
            el(e, "fakt", f)
        for druh, koho in strom["vazby"].get(oid, []):
            el(e, "vazba", druh=druh, osoba=koho)
        el(e, "poznamka", o.get("poznamka"))
        for text, kdo, kdy in map(vyzkum.vzpominka, o.get("vzpominky") or []):
            el(e, "vzpominka", text, kdo=kdo, kdy=kdy)
        for k in seznam(o.get("doklady")):
            el(e, "zapis", ref=k)
        for jmeno, popisek, rok in strom["fotky"].get(oid, []):
            el(e, "fotka", popisek, obrazek=jmeno, rok=rok)
    el(koren, "svazky")
    zapisy = el(koren, "zapisy")
    for k, d in strom["doklady"].items():
        p = stav["polozky"]["doklad:" + k]
        obr = strom["obrazky"].get(k)
        e = el(zapisy, "zapis", klic=k, druh="D", datum=d.get("datum"), obrazek=obr[1] if obr else None,
               pridano=p["pridano"], zmeneno=p["zmeneno"])
        el(e, "nazev", d.get("nazev"))
        el(e, "popis", d.get("popis"))
        el(e, "shrnuti", d.get("shrnuti"))
        el(e, "original", d.get("original"))
        if obr:
            shutil.copyfile(obr[0], os.path.join(cil, "obrazky", obr[1]))
    zaj = el(koren, "zajimavosti")
    for z, obrazek in strom["zajimavosti"]:
        e = el(zaj, "zajimavost", obrazek=obrazek)
        el(e, "nazev", z.get("nazev"))
        el(e, "text", z.get("text"))
        el(e, "podklady", z.get("podklady"))
    for jmeno, cesta in {**strom["obrazky_zajimavosti"], **strom["obrazky_pribehu"], **strom["soubory_fotek"]}.items():
        shutil.copyfile(cesta, os.path.join(cil, "obrazky", jmeno))
    mista = el(koren, "mista")
    for n, (lat, lon) in sorted(strom["mista"].items()):
        el(mista, "misto", nazev=n, lat=f"{lat:.5f}", lon=f"{lon:.5f}")
    if strom["stavby"]:
        stavby = el(koren, "stavby")
        for s in strom["stavby"]:
            el(stavby, "stavba", s["popis"], nazev=s["nazev"], druh=s["druh"], lat=f"{s['lat']:.6f}", lon=f"{s['lon']:.6f}", re=s["re"])
    ET.indent(koren)
    ET.ElementTree(koren).write(os.path.join(cil, "rodokmen.xml"), encoding="utf-8", xml_declaration=True)

    zdroj = f"Převod: familysaga, {str(data.get('zdroj') or 'podklady uživatele')[:150]}"
    with open(os.path.join(cil, "nahrani.json"), "w", encoding="utf-8") as f:
        json.dump({"format": "familysaga", "verze": 1, "popis": (popis or "Převod podkladů")[:500], "zdroj": zdroj[:200]},
                  f, ensure_ascii=False)
    balik = os.path.join(slozka, f"familysaga-{rod}.zip")
    with zipfile.ZipFile(balik, "w") as z:
        z.write(os.path.join(cil, "rodokmen.xml"), "rodokmen.xml", compress_type=zipfile.ZIP_DEFLATED)
        z.write(os.path.join(cil, "nahrani.json"), "nahrani.json", compress_type=zipfile.ZIP_DEFLATED)
        for jmeno in sorted(os.listdir(os.path.join(cil, "obrazky"))):
            z.write(os.path.join(cil, "obrazky", jmeno), f"obrazky/{jmeno}", compress_type=zipfile.ZIP_STORED)
    with open(soubor_stavu, "w", encoding="utf-8") as f:
        json.dump(stav, f, ensure_ascii=False, indent=1)
    return balik, rod, len(zmeny)


def posli(balik, rod, url, klic, slozka):
    adresa = f"{url}/api/rody/{rod}/nahrani"
    with open(balik, "rb") as data:
        pozadavek = urllib.request.Request(adresa, data=data, method="POST", headers={
            "Authorization": f"Bearer {klic}", "Content-Type": "application/zip",
            "Content-Length": str(os.path.getsize(balik)), "User-Agent": "familysaga"})
        try:
            with urllib.request.urlopen(pozadavek, timeout=300) as odpoved:
                v, ok = json.loads(odpoved.read().decode("utf-8")), True
        except urllib.error.HTTPError as ex:
            telo = ex.read().decode("utf-8", errors="replace")
            try:
                v = json.loads(telo)
            except ValueError:
                v = {"chyby": [f"HTTP {ex.code}: {telo[:300]}"]}
            ok = False
        except (urllib.error.URLError, OSError) as ex:
            raise Chyba(f"Appka na {url} neodpovídá ({getattr(ex, 'reason', ex)}). Nic se neztratilo, zkuste to později.")
    if ok and v.get("bezeZmeny"):
        print(f"Appka už tahle data má (nahrání {v['davka']}), nic se nezměnilo.")
    elif ok:
        z = v.get("zmeny") or {}
        print(f"NAHRÁNO do {url}/tree/{rod}: {v['osob']} osob, {v['zapisu']} dokladů, {v['obrazku']} obrázků.")
        if z:
            print(f"  osoby: nové {z['noveOsoby']}, změněné {z['zmeneneOsoby']}, odebrané {z['odebraneOsoby']};"
                  f" doklady: nové {z['noveZapisy']}, změněné {z['zmeneneZapisy']}, odebrané {z['odebraneZapisy']}")
        for s in (v.get("strety") or [])[:20]:
            print(f"  STŘET: {s['cil']} {s['klic']}, {s['pole']}: v appce {s['appka']}, v převodu {s['zdroj']}."
                  " Hodnota z appky zůstala, rozhodne správce v Novinkách, v záložce Čeká na rozhodnutí.")
    else:
        print("Appka balík ODMÍTLA, v appce se nic nezměnilo:")
        for c in v.get("chyby", []):
            print(f"  chyba: {c}")
    for u in v.get("upozorneni", []):
        print(f"  upozornění appky: {u}")
    if ok and v.get("chybi"):
        vypis_chybi(v["chybi"], slozka)
    return ok


def podklady(slozka):
    """Z pracovního souboru nebo z výzkumu ve složce: ([(nadpis, text)] zajímavostí, {místo: výraz}, [jména osob])."""
    cesta = os.path.join(slozka, "rodokmen.json")
    if os.path.isfile(cesta):
        d = nacti(cesta)
        return ([(str(z.get("nazev") or ""), str(z.get("text") or "")) for z in d.get("zajimavosti") or [] if isinstance(z, dict)],
                {str(m["nazev"]): None for m in d.get("mista") or [] if m.get("nazev")},
                [str(o.get("jmeno") or "") for o in d.get("osoby") or []])
    if os.path.isfile(os.path.join(slozka, "data", "osoby.py")):
        stav = vyzkum.nacti_stav(slozka, None)
        return *vyzkum.pribehy_a_mista(stav), [o["jmeno"] for o in vyzkum.osoby(stav).values()]
    raise Chyba(f"Ve složce {slozka} není rodokmen.json ani výzkum (data/osoby.py).")


def vypis_chybi(c, slozka):
    """Co rodokmenu chybí podle appky. Erby doplní uživatel (komunita), ikony povolání a kresby dokreslujeme my."""
    obce, povolani, cekaji = c.get("obceBezErbu") or [], c.get("povolaniBezIkony") or [], c.get("erbyCekaji") or []
    if obce:
        print("\nOBCE BEZ ERBU (appka k nim erb nemá; uživatel ho může přidat a pak poslouží všem rodokmenům, příkaz erb):")
        for o in obce:
            print(f"  {o['obec']} ({o['lat']:.4f}, {o['lon']:.4f})")
    if cekaji:
        print("\nERBY ČEKAJÍCÍ NA SCHVÁLENÍ (v tomto rodokmenu už vidět jsou, ostatním se ukážou po schválení):")
        for e in cekaji:
            print(f"  {e['obec']} (návrh {e['navrh']})")
    if povolani:
        print("\nPOVOLÁNÍ BEZ VLASTNÍ IKONY (appka to už nahlásila provozovateli, ikony dokreslujeme):")
        for p in povolani:
            print(f"  {p['povolani']}: {p['osob']}x, např. {', '.join(p['priklady'])}")
    neprectena = c.get("povolaniNeprectena") or []
    if neprectena:
        print("\nPOVOLÁNÍ, KTERÁ APPKA NEPŘEČTE (údaj je moc dlouhý; přepiš ho na „švec a kostelník ve Lhotě (sutor; 1710)“,"
              " povolání na začátek, latinu a doplňky až za místo):")
        for p in neprectena:
            print(f"  {p['osoba']}: „{p['fakt']}“")
    pribehy, varianty = c.get("pribehyBezKresby") or [], c.get("maloVariantKreseb") or []
    if pribehy or varianty:
        print("\nKRESBY K PŘÍBĚHŮM, KTERÉ BY SE HODILY (appka to už nahlásila provozovateli):")
        for p in pribehy:
            print(f"  nová kresba: „{p['nazev']}“ (zatím " + (f"náhradní: {p['misto']}" if p.get("misto") else "bez obrázku") + ")")
        for v in varianty:
            print(f"  další varianta: {v['tema']}, appka má {v['mame']}, hodily by se ještě {v['hodilyBySe']} "
                  f"(opakuje se u {v['osob']} osob, např. „{'“, „'.join(v['priklady'])}“)")
    if not (obce or cekaji or povolani):
        print("\nAppka má ke všem obcím erb a ke všem povoláním ikonu.")
    zajimavosti, mista, _ = podklady(slozka)
    obrazky.vypis(c, slozka, zajimavosti, mista)


def zavolej(metoda, adresa, klic, data=None, typ=None):
    hlavicky = {"Authorization": f"Bearer {klic}", "User-Agent": "familysaga"}
    if typ:
        hlavicky["Content-Type"] = typ
    try:
        with urllib.request.urlopen(urllib.request.Request(adresa, data=data, method=metoda, headers=hlavicky), timeout=120) as o:
            return json.loads(o.read().decode("utf-8")), True
    except urllib.error.HTTPError as ex:
        telo = ex.read().decode("utf-8", errors="replace")
        try:
            return json.loads(telo), False
        except ValueError:
            return {"chyby": [f"HTTP {ex.code}: {telo[:300]}"]}, False
    except (urllib.error.URLError, OSError) as ex:
        raise Chyba(f"Appka neodpovídá ({getattr(ex, 'reason', ex)}).")


def propoj(arg):
    """Za jednorázový kód z appky vyzvedne klíč a uloží ho. Klíč se nikdy nevypisuje, ani při chybě."""
    soubor, ulozene = soubor_nastaveni(), {}
    try:
        with open(soubor, encoding="utf-8-sig") as f:
            ulozene = json.load(f)
    except (ValueError, OSError):
        pass  # chybí nebo je poškozený: stejně ho přepíšeme
    if not isinstance(ulozene, dict):
        ulozene = {}
    url = (arg.url or os.environ.get("FAMILYSAGA_URL") or ulozene.get("url") or VYCHOZI_URL).rstrip("/")
    pozadavek = urllib.request.Request(f"{url}/api/propojeni", data=json.dumps({"kod": arg.kod.strip()}).encode("utf-8"), method="POST",
                                       headers={"Content-Type": "application/json", "User-Agent": "familysaga"})
    try:
        with urllib.request.urlopen(pozadavek, timeout=60) as o:
            v = json.loads(o.read().decode("utf-8"))
    except urllib.error.HTTPError as ex:
        telo = ex.read().decode("utf-8", errors="replace")
        if ex.code in (400, 429):
            try:
                raise Chyba(str(json.loads(telo)))
            except ValueError:
                pass
        raise Chyba(f"Appka na {url} propojení kódem neumí (HTTP {ex.code}). {RUCNE}")
    except ValueError:
        raise Chyba(f"Appka na {url} propojení kódem neumí. {RUCNE}")
    except (urllib.error.URLError, OSError) as ex:
        raise Chyba(f"Appka na {url} neodpovídá ({getattr(ex, 'reason', ex)}). Kód platí dál, zkuste to za chvíli znovu.")
    klic = v.get("klic") if isinstance(v, dict) else None
    if not isinstance(klic, str) or not klic.startswith("fs_"):
        raise Chyba(f"Appka na {url} propojení kódem neumí. {RUCNE}")

    # Nejdřív vedle a s právy jen pro majitele, pak přejmenovat: klíč nikdy neleží v souboru čitelném pro ostatní.
    docasny = soubor + ".novy"
    try:
        if os.path.exists(docasny):
            os.remove(docasny)
        with os.fdopen(os.open(docasny, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8", newline="\n") as f:
            json.dump({"url": url, "klic": klic}, f, ensure_ascii=False)
            f.write("\n")
        os.replace(docasny, soubor)
    except OSError as ex:
        raise Chyba(f"Klíč se nepodařilo uložit do {soubor} ({ex}). Klíč v appce vznikl: v Nastavení ho zrušte"
                    " (je v seznamu poslední) a nechte si ukázat nový kód.")
    print(f"Propojeno s {url}. Klíč je uložený v {soubor}, nikam ho neopisujte.")
    if ulozene.get("klic") and ulozene.get("klic") != klic:
        print("Soubor už klíč měl, nahradil ho nový. Starý klíč v appce platí dál: kdo ho nepoužívá jinde, zruší ho v Nastavení.")
    if os.environ.get("FAMILYSAGA_KLIC"):
        print("POZOR: je nastavená proměnná FAMILYSAGA_KLIC a ta má před souborem přednost.")
    return 0


def pripojeni(url_z_prikazu):
    url, klic = nastaveni()
    if not klic:
        raise Chyba(CHYBI_KLIC)
    return (url_z_prikazu or url).rstrip("/"), klic


def oznaceni(rod, soubor):
    """Označení rodokmenu z parametru --rod, jinak z rodokmen.json."""
    rod = vyzkum.oznaceni_rodu(rod) if rod else str(nacti(soubor).get("rod") or "").strip()
    if not ID.match(rod):
        raise Chyba("V rodokmen.json chybí „rod“: označení rodokmenu z adresy appky.")
    return rod


def nastroj(arg):
    """Příkaz nastroj: na co se skill zeptal jednou, to si složka pamatuje."""
    podklady(arg.slozka)  # jen ve složce rodokmenu, jinde by odpověď nikdo nenašel
    if arg.nastroj:
        n = obrazky.zapis_nastroj(arg.slozka, arg.nastroj, arg.nazev)
        print(f"Zapsáno, nástroj na obrázky: {n['nazev']}." + (" Kresby na míru nenabízej." if arg.nastroj == "zadny" else ""))
    elif n := obrazky.nastroj(arg.slozka):
        print(f"Nástroj na obrázky: {n['nazev']} ({n['nastroj']}, zapsáno {n.get('zapsano')}).")
    else:
        print("Nástroj na obrázky zatím nevíme. Zeptej se jednou uživatele a zapiš ho: familysaga.py nastroj chatgpt|gemini|jiny|zadny.")
    return 0


def prompt(arg):
    """Příkaz prompt: hotové zadání jednoho obrázku. Jména osob v něm být nesmějí."""
    _, _, jmena = podklady(arg.slozka)
    if nalezena := [s for s in obrazky.jmena_v_textu(arg.motiv, jmena) if s[0].isupper()]:
        raise Chyba(f"V motivu jsou jména z rodokmenu ({', '.join(nalezena)}). Popiš jen, co je na obrázku vidět, třeba „a miller“.")
    if arg.rok and not 1000 <= arg.rok <= datetime.now().year:
        raise Chyba(f"Rok {arg.rok} nedává smysl.")
    druh = arg.nastroj or (obrazky.nastroj(arg.slozka) or {}).get("nastroj") or "chatgpt"
    if druh == "zadny":
        raise Chyba("Uživatel nástroj na obrázky nemá, kresbu na míru nenabízej (změna: familysaga.py nastroj).")
    print("ZADÁNÍ (dej ho uživateli celé, ať ho vloží do nástroje na obrázky):\n")
    print(obrazky.prompt(arg.motiv, arg.misto, arg.rok, arg.zasazeni, druh, arg.predloha))
    if arg.misto and (arg.predloha or druh == "jiny"):
        print("\nK zadání musí uživatel přiložit fotku nebo starou pohlednici toho místa, bez ní ho nástroj nezná.")
    print("\nHotový obrázek ulož do složky a převeď: familysaga.py kresby <obrázek> --jmena <jméno> --kam obrazky")
    return 0


def navrhy(arg):
    """Příkaz navrhy: nápady na obecné kresby a ikony pro autory appky. Na souhlas se neptá, ale poprvé to uživatel musí
    vědět (--oznameno) a může to vypnout. Texty před odesláním nevidí, proto je shoda se jmény zastaví (--zkontrolovano)."""
    if obrazky.NAVRHY in nabidky.odmitnute(arg.slozka):
        raise Chyba(f"Uživatel posílání návrhů vypnul, nic se neposlalo (zapnout: familysaga.py odmitnuto {obrazky.NAVRHY} --zpet).")
    data, chyby = obrazky.zkontroluj_navrhy(nacti(arg.soubor))
    if chyby:
        raise Chyba("Návrhy se neposlaly:\n  " + "\n  ".join(chyby))
    rod = oznaceni(arg.rod, os.path.join(arg.slozka, "rodokmen.json"))
    _, mista, jmena = podklady(arg.slozka)
    podezrele = False
    for druh in ("kresby", "ikony"):
        for n in data[druh]:
            print(f"  {n.get('tema') or n.get('povolani')}: {n['motiv']}")
            # Místo mívá stejné jméno jako věc (most, písek), příjmení jako řemeslo: rozhodne ten, kdo to čte.
            if shoda := obrazky.jmena_v_textu(f"{n['motiv']} {n['anglicky']}", [*jmena, *mista]):
                podezrele = True
                print(f"    ZKONTROLUJ, že to není jméno osoby nebo místa: {', '.join(shoda)}")
    if podezrele and not arg.zkontrolovano:
        raise Chyba("Nic se neposlalo. Jména osob a míst z návrhů odstraň. Když je to jen stejně znějící obecné slovo, přidej --zkontrolovano.")
    if not (arg.oznameno or obrazky.navrhy_oznameny(arg.slozka)):
        print(f"Zatím jsem nic neposlal, uživatel o tom ještě neví. Řekni mu: „{obrazky.OZNAMENI}“ Pak spusť znovu s --oznameno.")
        return 0
    url, klic = pripojeni(arg.url)
    if arg.oznameno:
        obrazky.zapis_oznameni(arg.slozka)
    v, ok = zavolej("POST", f"{url}/api/rody/{rod}/navrhy-obrazku", klic, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json")
    if not ok:
        chyba = "; ".join(v.get("chyby") or ["appka návrhy odmítla"])
        raise Chyba("Tahle verze appky návrhy ještě nepřijímá, nic se neposlalo." if re.match("HTTP 40[45]", chyba) else chyba)
    print(f"POSLÁNO autorům appky, nových návrhů: {v['novych']}. Jsou bez jmen a bez označení rodokmenu.")
    return 0


def chybi_a_erb(arg):
    """Příkazy chybi a erb: mluví s appkou o rodokmenu z rodokmen.json (chybi s --rod i o výzkumu ve složce)."""
    rod = oznaceni(getattr(arg, "rod", None), arg.soubor)
    url, klic = pripojeni(arg.url)
    if arg.prikaz == "chybi":
        v, ok = zavolej("GET", f"{url}/api/rody/{rod}/chybi", klic)
        if not ok:
            raise Chyba("; ".join(v.get("chyby") or ["appka odmítla"]))
        vypis_chybi(v, os.path.dirname(os.path.abspath(arg.soubor)))
        return 0
    cesta = arg.obrazek if os.path.isabs(arg.obrazek) else os.path.join(os.path.dirname(os.path.abspath(arg.soubor)), arg.obrazek)
    if not os.path.isfile(cesta):
        raise Chyba(f"Obrázek {arg.obrazek} jsem nenašel.")
    with open(cesta, "rb") as f:
        obsah = f.read()
    if len(obsah) > 2 * 1024 * 1024:
        raise Chyba("Obrázek erbu je větší než 2 MB.")
    typ = ("image/png" if obsah.startswith(b"\x89PNG") else "image/jpeg" if obsah.startswith(b"\xff\xd8\xff")
           else "image/webp" if obsah[:4] == b"RIFF" and obsah[8:12] == b"WEBP" else None)
    if not typ:
        raise Chyba("Erb musí být obrázek PNG, JPG nebo WebP.")
    if not arg.ano:
        print(f"Zatím jsem nic neposlal. Erb pro obec {arg.obec} ({len(obsah) // 1024} kB), původ: {arg.puvod}."
              " Ukaž uživateli obrázek a původ; až potvrdí, že je to znak té obce, spusť znovu s --ano.")
        return 0
    adresa = f"{url}/api/rody/{rod}/erby?" + urllib.parse.urlencode({"obec": arg.obec, "puvod": arg.puvod})
    v, ok = zavolej("POST", adresa, klic, obsah, typ)
    if not ok:
        raise Chyba("; ".join(v.get("chyby") or ["appka erb odmítla"]))
    print(f"ERB PŘIDÁN: {v['obec']} (návrh {v['navrh']}). {v['zprava']}")
    return 0


# ---------- příkazy ----------

def priprav(cesta, url=None):
    data = nacti(cesta)
    slozka = os.path.dirname(os.path.abspath(cesta))
    chyby, upo, strom = rozbor(data, slozka, url)
    for u in upo:
        print(f"upozornění: {u}")
    if chyby:
        print("CHYBY, které je třeba opravit v rodokmen.json:")
        for c in chyby:
            print(f"  {c}")
        raise Chyba(f"{len(chyby)} chyb, balík nevznikl.")
    return data, slozka, strom


def kresby(arg):
    """Obrázek nebo arch rytin (hnědé čáry na bílém) -> kresby jako v appce: průhledné pozadí, krytí podle
    tmavosti čar, 800 x 400. Appka je pak vybarví podle vzhledu. Soubor dostane jméno kresba-<jméno>.webp,
    podle předpony appka pozná, že je to kresba a ne fotka."""
    try:
        from PIL import Image, ImageOps
    except ImportError:
        raise Chyba("Pro kresby je potřeba knihovna Pillow: pip install pillow")
    sloupcu, radku = (int(x) for x in arg.mrizka.lower().split("x"))
    jmena = [j.strip() for j in arg.jmena.split(",") if j.strip()]
    if len(jmena) != sloupcu * radku:
        raise Chyba(f"Mřížka {arg.mrizka} má {sloupcu * radku} obrázků, jmen je {len(jmena)}. Prázdnou buňku označ „-“.")
    im = Image.open(arg.obrazek).convert("RGB")
    w, h = im.width / sloupcu, im.height / radku
    o = round(min(w, h) * .012)
    os.makedirs(arg.kam, exist_ok=True)
    for i, jmeno in enumerate(jmena):
        if jmeno == "-":
            continue
        r_, s_ = divmod(i, sloupcu)
        bunka = ImageOps.grayscale(im.crop((round(s_ * w) + o, round(r_ * h) + o, round((s_ + 1) * w) - o, round((r_ + 1) * h) - o)))
        kryti = bunka.point(lambda v: 0 if v >= 238 else 255 if v <= 50 else round((238 - v) * 255 / 188))
        okraj = kryti.point(lambda v: 255 if v > 40 else 0).getbbox()
        if not okraj:
            raise Chyba(f"Buňka {i + 1} ({jmeno}) je prázdná: sedí mřížka?")
        kryti = kryti.crop(okraj)
        pomer = min(800 / kryti.width, 400 / kryti.height)
        kryti = kryti.resize((round(kryti.width * pomer), round(kryti.height * pomer)), Image.LANCZOS)
        platno = Image.new("L", (800, 400), 0)
        platno.paste(kryti, ((800 - kryti.width) // 2, 400 - kryti.height))
        platno = platno.point(lambda v: round(v / 17) * 17)
        vysledek = Image.new("RGBA", (800, 400), (106, 69, 35, 0))
        vysledek.putalpha(platno)
        jmeno = re.sub(r"[^a-z0-9_-]+", "-", jmeno.lower()).strip("-")
        cesta = os.path.join(arg.kam, f"kresba-{jmeno}.webp")
        vysledek.save(cesta, quality=60, method=4)
        print(f"  {cesta}")
    return 0


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    s = p.add_subparsers(dest="prikaz", required=True)
    a = s.add_parser("popis", help="stáhne z appky popis pro AI")
    a.add_argument("--url")
    a.add_argument("--kam", default="appka.md")
    a = s.add_parser("propoj", help="za jednorázový kód z appky vyzvedne klíč a uloží ho")
    a.add_argument("kod", help="kód z appky (Nastavení, Data, Nahrávání z výzkumu, Propojit s AI), třeba ABCD-EFGH")
    a.add_argument("--url", help="adresa appky (jinak FAMILYSAGA_URL, ~/.familysaga.json, https://familysaga.eu)")
    a = s.add_parser("stav", help="má appka poslední podobu rodokmen.json?")
    a.add_argument("soubor", nargs="?", default="rodokmen.json")
    for jmeno in ("kontrola", "balik", "nahraj"):
        a = s.add_parser(jmeno)
        a.add_argument("soubor", nargs="?", default="rodokmen.json")
        if jmeno != "kontrola":
            a.add_argument("--popis", help="co tohle nahrání přináší (ukáže se v appce v Novinkách)")
        if jmeno == "nahraj":
            a.add_argument("--ano", action="store_true", help="opravdu poslat (uživatel to potvrdil)")
            a.add_argument("--url")
    a = s.add_parser("odmitnuto", help="zapíše odmítnutou nabídku, ať se nenabízí znovu")
    a.add_argument("klic", help="klíč z výpisu v hranaté závorce, třeba rody nebo dum-litomysl-512")
    a.add_argument("--slozka", default=".", help="složka s rodokmen.json nebo složka výzkumu")
    a.add_argument("--zpet", action="store_true", help="zrušit odmítnutí, uživatel si to rozmyslel")
    a = s.add_parser("chybi", help="co rodokmenu chybí podle appky")
    a.add_argument("soubor", nargs="?", default="rodokmen.json")
    a.add_argument("--rod", help="označení rodokmenu (ve složce výzkumu, kde rodokmen.json není)")
    a.add_argument("--url")
    a = s.add_parser("nastroj", help="jaký nástroj na obrázky uživatel má")
    a.add_argument("nastroj", nargs="?", choices=list(obrazky.NASTROJE), help="bez něj jen vypíše, co je zapsané")
    a.add_argument("--nazev", help="jméno jiného nástroje")
    a.add_argument("--slozka", default=".", help="složka s rodokmen.json nebo složka výzkumu")
    a = s.add_parser("prompt", help="zadání na jeden obrázek k příběhu")
    a.add_argument("--motiv", required=True, help="co je na obrázku vidět, anglicky, bez jmen osob")
    a.add_argument("--misto", help="přesný název skutečného místa, třeba „kostel svatého Jakuba, Lhota u Litomyšle“")
    a.add_argument("--rok", type=int, help="rok příběhu")
    a.add_argument("--zasazeni", help="krajina a kraj anglicky, když to nejsou Čechy a Morava")
    a.add_argument("--predloha", action="store_true", help="uživatel přiloží vlastní fotku nebo pohlednici místa")
    a.add_argument("--nastroj", choices=[n for n in obrazky.NASTROJE if n != "zadny"], help="jinak ten zapsaný ve složce")
    a.add_argument("--slozka", default=".", help="složka s rodokmen.json nebo složka výzkumu")
    a = s.add_parser("navrhy", help="pošle autorům appky nápady na obecné kresby a ikony")
    a.add_argument("soubor", help="JSON s návrhy: {\"kresby\": [...], \"ikony\": [...]}")
    a.add_argument("--rod", help="označení rodokmenu (jinak z rodokmen.json ve složce)")
    a.add_argument("--slozka", default=".", help="složka s rodokmen.json nebo složka výzkumu")
    a.add_argument("--oznameno", action="store_true", help="uživatel ví, že se návrhy posílají a že to jde vypnout (stačí jednou)")
    a.add_argument("--zkontrolovano", action="store_true", help="slova označená ZKONTROLUJ nejsou jména osob ani míst")
    a.add_argument("--url")
    a = s.add_parser("erb", help="přidá erb k obci rodokmenu")
    a.add_argument("soubor", help="rodokmen.json")
    a.add_argument("obec", help="název obce přesně jako v mista")
    a.add_argument("obrazek", help="PNG, JPG nebo WebP do 2 MB")
    a.add_argument("--puvod", required=True, help="odkud znak je (stránka obce, Wikimedia Commons)")
    a.add_argument("--ano", action="store_true", help="opravdu poslat (uživatel to potvrdil)")
    a.add_argument("--url")
    a = s.add_parser("kresby", help="rozřeže arch rytin na kresby jako v appce (barva podle vzhledu)")
    a.add_argument("obrazek", help="obrázek nebo arch (hnědé čáry na bílém pozadí)")
    a.add_argument("--mrizka", default="1x1", help="sloupců x řádků, např. 2x4 (výchozí 1x1 = jeden obrázek)")
    a.add_argument("--jmena", required=True, help="jména zleva doprava, shora dolů, čárkou; prázdná buňka „-“")
    a.add_argument("--kam", default="obrazky", help="složka pro kresby (výchozí obrazky)")
    arg = p.parse_args()
    try:
        if arg.prikaz in ("kresby", "nastroj", "prompt", "navrhy"):
            return {"kresby": kresby, "nastroj": nastroj, "prompt": prompt, "navrhy": navrhy}[arg.prikaz](arg)
        if arg.prikaz == "propoj":
            return propoj(arg)
        if arg.prikaz == "odmitnuto":
            if not nabidky.KLIC.match(arg.klic):
                raise Chyba(f"„{arg.klic}“ není klíč nabídky (malá písmena bez diakritiky, číslice a spojovníky).")
            if not any(os.path.isfile(os.path.join(arg.slozka, *c)) for c in (("rodokmen.json",), ("data", "osoby.py"))):
                raise Chyba(f"Ve složce {arg.slozka} není rodokmen.json ani výzkum (data/osoby.py).")
            nabidky.zapis_odmitnuti(arg.slozka, arg.klic, arg.zpet)
            print(f"„{arg.klic}“ se zase bude nabízet." if arg.zpet else f"Zapsáno, „{arg.klic}“ se už nebude nabízet (zpátky: --zpet).")
            return 0
        if arg.prikaz == "popis":
            url = (arg.url or nastaveni()[0]).rstrip("/")
            try:
                with urllib.request.urlopen(urllib.request.Request(f"{url}/api/pro-ai", headers={"User-Agent": "familysaga"}), timeout=60) as o:
                    text = o.read().decode("utf-8")
            except (urllib.error.URLError, OSError) as ex:
                raise Chyba(f"Popis z {url}/api/pro-ai se nepodařilo stáhnout ({getattr(ex, 'reason', ex)}).")
            with open(arg.kam, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
            print(f"Popis appky uložen do {arg.kam} ({len(text)} znaků, {text.splitlines()[0].strip('<!- >')}). Přečti ho celý.")
            import verze
            verze.ohlas()
            return 0
        if arg.prikaz in ("chybi", "erb"):
            return chybi_a_erb(arg)
        if arg.prikaz == "stav":
            # Co appka naposledy přijala, si pamatuje složka (.familysaga-odeslano.json, zapisuje nahraj).
            data = nacti(arg.soubor)
            soubor = os.path.join(os.path.dirname(os.path.abspath(arg.soubor)), ".familysaga-odeslano.json")
            odeslano = nacti(soubor) if os.path.isfile(soubor) else None
            if odeslano and odeslano.get("otisk") == otisk(data):
                print(f"APPKA JE AKTUÁLNÍ: má poslední podobu {arg.soubor} (nahráno {odeslano.get('cas', '')[:10]}).")
                return 0
            kdy = f" od posledního nahrání ({odeslano.get('cas', '')[:10]})" if odeslano else ", zatím se nenahrával"
            print(f"APPKA JE POZADU: {arg.soubor} se změnil{kdy}. Nabídni uživateli nahrání (nahraj, po souhlasu --ano).")
            return 1
        data, slozka, strom = priprav(arg.soubor, getattr(arg, "url", None))
        print(souhrn(data, strom))
        if arg.prikaz == "kontrola":
            odmitnuto = nabidky.odmitnute(slozka)
            pr = prilezitosti(data, strom, odmitnuto)
            print("\nPŘÍLEŽITOSTI (co appka umí ukázat a v datech pro to zatím chybí):" if pr else "\nNic zjevného nechybí.")
            for nazev, text in pr:
                print(f"  {nazev} [{nabidky.klic(nazev)}]: {text}")
            po = postrehy(data, strom, odmitnuto)
            if po:
                print("\nPOSTŘEHY (nabízej po jednom, vlastními slovy: „Všiml jsem si, že ... Chcete ...?“):")
                for vec, navrh, k in po:
                    print(f"  Kontrola si všimla, že {vec}. [{k}]\n    -> {navrh}")
            if pr or po:
                print("\nCo uživatel odmítne, zapiš: familysaga.py odmitnuto <klíč v hranaté závorce>. Uživateli klíče neříkej.")
            return 0
        balik, rod, zmen = sestav(data, strom, slozka, arg.popis)
        print(f"Balík: {balik} (změněných položek od minula: {zmen}).")
        if arg.prikaz == "balik":
            return 0
        url, klic = nastaveni()
        url = (arg.url or url).rstrip("/")
        if not klic:
            raise Chyba(CHYBI_KLIC)
        if not arg.ano:
            print(f"Zatím jsem nic neposlal. Cíl: {url}/tree/{rod}. Až to uživatel potvrdí, spusť znovu s --ano.")
            return 0
        if not posli(balik, rod, url, klic, slozka):
            return 1
        with open(os.path.join(slozka, ".familysaga-odeslano.json"), "w", encoding="utf-8") as f:
            json.dump({"rod": rod, "otisk": otisk(data), "cas": datetime.now(timezone.utc).isoformat()}, f, ensure_ascii=False)
        return 0
    except (Chyba, nabidky.PoskozenySoubor) as ex:
        print(f"CHYBA: {ex}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
