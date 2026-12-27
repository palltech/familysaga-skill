#!/usr/bin/env python3
"""Naváže na rodokmen, který už ve FamilySaga je: stáhne ho a založí z něj složku výzkumu pro nástroj Rodokmen.

Použití (v prázdné složce, kde bude výzkum):
    python -I -X utf8 <skill>/tools/navaz.py . --rod novakovi

--rod je označení rodokmenu z adresy appky (familysaga.eu/tree/<označení>). Adresa appky a přístupový klíč:
proměnné FAMILYSAGA_URL a FAMILYSAGA_KLIC, jinak soubor ~/.familysaga.json (vytvoří ho appka v Nastavení
rodokmenu, oddíl Nahrávání z výzkumu). Stahovat smí jen správce rodokmenu.

Bez klíče jde navázat i na archiv, který si správce stáhl sám (Nastavení, Stažení celého rodokmenu):
    python -I -X utf8 <skill>/tools/navaz.py . --archiv familysaga-novakovi-2026-12-14.zip

Co vznikne: data/osoby.py, zaznamy.json, prepisy.json, svazky.json, dokumenty.json, mista.json, web.json,
zajimavosti.md (i s řádky *Obrázek:*), pribeh.md (když rod má příběh, i s obrázkem úvodu a kapitol), appka.json,
STAV.md, obrázky zápisů ve vyrezy/ a vlastní obrázky zajímavostí a příběhu rodu v obrazky/. Každá osoba si nese své stálé id z appky (id="..."),
zápisy svůj klíč. Další bádání přidává do téhož rodokmenu: výsledky nahrává vyzkum.py, appka podle id pozná,
kdo už v ní je, a opravy rodiny nechá být.

Do složky, kde už nějaký výzkum je, nic nezapíše. V appce nic nemění, jen čte.
"""
import argparse, datetime, io, json, os, shutil, sys, tempfile, urllib.error, urllib.request, zipfile
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import zmeny  # noqa: E402  (stejná složka: změny z appky)
import vyzkum  # noqa: E402  (stejná složka: převod výzkumu na balík, podle něj se ověřuje cesta tam a zpátky)

# ---------- stažení ----------

def stahni(url, klic, cesta, kam=None):
    """GET s klíčem. kam = soubor pro velkou odpověď, jinak vrací JSON."""
    pozadavek = urllib.request.Request(f"{url}{cesta}", headers={"Authorization": f"Bearer {klic}",
                                                              "User-Agent": "familysaga"})
    try:
        with urllib.request.urlopen(pozadavek, timeout=300) as odpoved:
            if kam is None:
                return json.loads(odpoved.read().decode("utf-8"))
            with open(kam, "wb") as f:
                shutil.copyfileobj(odpoved, f)
            return None
    except urllib.error.HTTPError as ex:
        telo = ex.read().decode("utf-8", errors="replace")
        try:
            chyby = json.loads(telo).get("chyby") or [telo]
        except (ValueError, AttributeError):
            chyby = [{401: "Klíč neplatí nebo chybí (nebo je appka starší a stažení s klíčem ještě neumí). V appce: Nastavení"
                           " rodokmenu, Nahrávání z výzkumu, vytvořit klíč.",
                      403: "Tenhle účet není správce rodokmenu, stáhnout ho nesmí.",
                      404: "Takový rodokmen appka nezná (nebo je appka starší a stažení s klíčem ještě neumí)."}
                     .get(ex.code, f"HTTP {ex.code}: {telo[:300]}")]
        raise SystemExit("Appka odmítla: " + "; ".join(chyby))
    except (urllib.error.URLError, OSError) as ex:
        raise SystemExit(f"Appka na {url} neodpovídá ({getattr(ex, 'reason', ex)}). Zkuste to za chvíli znovu.")


# ---------- čtení rodokmen.xml (stejně jako appka: text oříznutý, prázdné = nic) ----------

def text(e, jmeno):
    t = (e.findtext(jmeno) or "").strip()
    return t or None


def precti(koren):
    """rodokmen.xml -> slovník se vším, co appka o rodu má."""
    r = dict(nazev=text(koren, "nazev"), popis=text(koren, "popis"))
    r["aktualizace"] = [dict(id=a.get("id"), datum=a.get("datum"), commit=a.get("commit"), popis=(a.text or "").strip())
                        for a in koren.findall("aktualizace/aktualizace")]
    r["rody"] = [(int(x.get("kekule")), x.get("nazev") or "", (x.text or "").strip()) for x in koren.findall("rody/rod")]
    r["osoby"] = [dict(id=o.get("id"), kekule=int(o.get("kekule")) if o.get("kekule") else None,
                       vztah=int(o.get("vztah")) if o.get("vztah") else None,
                       stav=o.get("stav") if o.get("stav") in ("doc", "prob", "fam", "mh") else "unk",
                       pohlavi=o.get("pohlavi") if o.get("pohlavi") in ("M", "F") else "",
                       pridano=o.get("pridano"), zmeneno=o.get("zmeneno"),
                       jmeno=text(o, "jmeno") or "?", roky=text(o, "roky"),
                       fakta=[(f.text or "").strip() for f in o.findall("fakt")],
                       sourozenci=[s for s in ((x.text or "").strip() for x in o.findall("sourozenec")) if s],
                       vazby=[(v.get("druh"), v.get("osoba")) for v in o.findall("vazba")],
                       poznamka=text(o, "poznamka"),
                       vzpominky=[bez_prazdnych(dict(zip(("text", "kdo", "kdy"), vyzkum.vzpominka({"text": v.text, "kdo": v.get("kdo"), "kdy": v.get("kdy")}))))
                                  for v in o.findall("vzpominka")],
                       fotky=[(f.get("obrazek"), (f.text or "").strip() or None, f.get("rok")) for f in o.findall("fotka")],
                       zapisy=[z.get("ref") for z in o.findall("zapis") if z.get("ref") is not None])
                  for o in koren.findall("osoby/osoba")]
    r["svazky"] = [dict(id=s.get("id"), archiv=s.get("archiv"), nazev=s.get("nazev"), popis=s.get("popis"), url=s.get("url"))
                   for s in koren.findall("svazky/svazek")]
    r["zapisy"] = [dict(klic=z.get("klic"), druh=z.get("druh") or "J", datum=z.get("datum"), svazek=z.get("svazek"),
                        snimek=int(z.get("snimek")) if z.get("snimek") else None, odkaz=z.get("odkaz"),
                        obrazek=z.get("obrazek"), pridano=z.get("pridano"), zmeneno=z.get("zmeneno"),
                        nazev=text(z, "nazev") or "", popis=text(z, "popis"), shrnuti=text(z, "shrnuti"),
                        original=text(z, "original"), preklad=text(z, "preklad"))
                   for z in koren.findall("zapisy/zapis")]
    r["zajimavosti"] = [dict(nazev=text(z, "nazev") or "", text=text(z, "text") or "", podklady=text(z, "podklady"),
                             obrazek=(z.get("obrazek") or "").strip() or None)
                        for z in koren.findall("zajimavosti/zajimavost")]
    p = koren.find("pribeh")
    r["pribeh"] = (dict(nazev=(p.get("nazev") or "").strip(), uvod=(p.get("uvod") or "").strip() or None,
                        text=p.text.strip()) if p is not None and (p.text or "").strip() else None)
    r["mista"] = [dict(nazev=m.get("nazev"), lat=float(m.get("lat")), lon=float(m.get("lon")), re=m.get("re"))
                  for m in koren.findall("mista/misto")]
    r["stavby"] = [dict(nazev=s.get("nazev"), druh=s.get("druh"), lat=float(s.get("lat")) if s.get("lat") else None,
                        lon=float(s.get("lon")) if s.get("lon") else None, re=s.get("re"), popis=(s.text or "").strip() or None)
                   for s in koren.findall("stavby/stavba")]
    return r


# ---------- převod na soubory výzkumu ----------

def py(hodnota):
    """Hodnota jako zápis v Pythonu (texty a seznamy textů; JSON je tu platný Python)."""
    return "None" if hodnota is None else json.dumps(hodnota, ensure_ascii=False)


def osoba_py(pary):
    return "dict(" + ", ".join(f"{k}={py(v)}" for k, v in pary) + ")"


def osoby_py(rod, doklady):
    """data/osoby.py: předci do P pod svým číslem, ostatní do SIDE, každý se svým id z appky."""
    cisla = {o["kekule"] for o in rod["osoby"] if o["kekule"] is not None}
    doklady_predka = {}  # číslo předka -> doklady v pořadí dokumenty.json (stejně je skládá vyzkum.py)
    for d in doklady:
        for k in d["osoby"]:
            doklady_predka.setdefault(k, []).append(d["img"])
    klice_dokladu = {d["img"] for d in doklady}

    def odkazy(o, predek):
        r = [z for z in o["zapisy"] if z not in klice_dokladu]
        dok = [z for z in o["zapisy"] if z in klice_dokladu]
        pary = []
        if r:
            pary.append(("r", r))
        if dok and not predek:
            pary.append(("dok", dok))
        if o["fotky"]:
            pary.append(("fotky", [bez_prazdnych({"soubor": f"fotky/{s}", "popis": p, "rok": rok}) for s, p, rok in o["fotky"]]))
        if o["vzpominky"]:
            pary.append(("vzpominky", o["vzpominky"]))
        slozene = list(dict.fromkeys(r + (doklady_predka.get(o["kekule"], []) if predek else dok)))
        if slozene != o["zapisy"]:
            pary.append(("poradi", o["zapisy"]))
        return pary

    radky_p, radky_side = [], []
    for o in sorted((o for o in rod["osoby"] if o["kekule"] is not None), key=lambda o: o["kekule"]):
        n = o["kekule"]
        pary = [("n", o["jmeno"])]
        if o["roky"]:
            pary.append(("y", o["roky"]))
        pary += [("st", o["stav"]), ("f", o["fakta"])]
        if o["sourozenci"]:
            pary.append(("sib", o["sourozenci"]))
        if o["poznamka"]:
            pary.append(("note", o["poznamka"]))
        pary += odkazy(o, True)
        if (n == 1 and o["pohlavi"]) or (n > 1 and o["pohlavi"] != ("M" if n % 2 == 0 else "F")):
            pary.append(("sex", o["pohlavi"]))
        pary.append(("id", o["id"]))
        radky_p.append(f" {n}: {osoba_py(pary)},")
    for o in (o for o in rod["osoby"] if o["kekule"] is None):
        pary = [("k", o["vztah"]), ("n", o["jmeno"]), ("y", o["roky"] or ""), ("st", o["stav"])]
        if o["pohlavi"]:
            pary.append(("sex", o["pohlavi"]))
        pary.append(("f", o["fakta"]))
        if o["sourozenci"]:
            pary.append(("sib", o["sourozenci"]))
        if o["poznamka"]:
            pary.append(("t", o["poznamka"]))
        if o["vazby"]:
            pary.append(("vazby", o["vazby"]))
        pary += odkazy(o, False)
        pary.append(("id", o["id"]))
        radky_side.append(f" {osoba_py(pary)},")
    rody = [f" {k}: ({py(nazev)}, {py(popis)})," for k, nazev, popis in sorted(rod["rody"])]
    return "\n".join([
        "# Převzato z rodokmenu ve FamilySaga (navaz.py). Formát: nástroj Rodokmen, reference/data.md.",
        "# Přímí předci podle čísel: 1 = výchozí osoba, otec osoby n má číslo 2n, matka 2n+1.",
        "#   n jméno, y roky, st stav doložení (doc matrika, prob pravděpodobné, fam od rodiny, mh cizí strom, unk neznámé),",
        "#   f fakta, sib sourozenci jen textem, note poznámka, r klíče zápisů z data/zaznamy.json.",
        "#   id = stálé id osoby ve FamilySaga. NEMĚNIT A NEMAZAT: podle něj appka pozná, že je to tentýž člověk.",
        "#   fotky fotky člověka v pořadí, první je portrét: soubor ve složce výzkumu, popis, rok.",
        "#   vzpominky co se o člověku vypráví: text, kdo to vypráví, kdy.",
        "#   Nově dohledaný předek id nemá (dostane ho sám podle čísla). poradi a dok u osoby nech být.",
        "", "P = {", *radky_p, "}", "",
        "# Rody = větve podle pradědečků a prababiček (čísla 8-15): (název, popis).",
        "LINES = {", *rody, "}", "",
        "# Příbuzní mimo přímou linii: k = číslo předka, ke kterému patří, t = poznámka,",
        "#   vazby = čí je to dítě (rodic), partner nebo sourozenec: (druh, číslo předka nebo id osoby).",
        "SIDE = [", *radky_side, "]", "",
        "ISSUES = [", "]", "", "HYPOTEZY = [", "]", "", "SAME = {}", ""])


def bez_prazdnych(d):
    return {k: v for k, v in d.items() if v not in (None, "")}


def zaloz(rod, rod_id, url, zip_soubor, cil):
    """Zapíše soubory výzkumu do složky cil (prázdné, nebo s prázdnou kostrou projektu nástroje Rodokmen)."""
    data = os.path.join(cil, "data")
    os.makedirs(data, exist_ok=True)
    os.makedirs(os.path.join(cil, "vyrezy"), exist_ok=True)
    predci = {o["id"]: o["kekule"] for o in rod["osoby"] if o["kekule"] is not None}

    # Obrázky pod jménem z appky; výřez zápisu se jmenuje <klíč>.jpg, jiné jméno si zápis pamatuje (soubor).
    # Vlastní obrázky zajímavostí a příběhu rodu jdou do obrazky/ složky výzkumu (řádek *Obrázek:* na ně ukazuje),
    # fotky lidí do fotky/ (pole fotky u osoby).
    pribeh = vyzkum.rozloz_pribeh(rod["pribeh"]["text"]) if rod["pribeh"] else None
    k_zajimavostem = {z["obrazek"] for z in rod["zajimavosti"] if z["obrazek"] and "." in z["obrazek"]} \
        | {h for _, h in (pribeh["obrazky"] if pribeh else []) if "." in h}
    k_fotkam = {f[0] for o in rod["osoby"] for f in o["fotky"]}
    k_zapisum = {z["obrazek"] for z in rod["zapisy"] if z["obrazek"]}
    obrazky = set()
    with zipfile.ZipFile(zip_soubor) as z:
        for jmeno in z.namelist():
            zaklad = os.path.basename(jmeno)
            if jmeno == f"obrazky/{zaklad}" and zaklad and not zaklad.startswith("."):
                slozky = (["vyrezy"] if zaklad in k_zapisum or zaklad not in k_zajimavostem | k_fotkam else []) \
                    + (["obrazky"] if zaklad in k_zajimavostem else []) + (["fotky"] if zaklad in k_fotkam else [])
                for slozka in slozky:
                    os.makedirs(os.path.join(cil, slozka), exist_ok=True)
                    with z.open(jmeno) as zdroj, open(os.path.join(cil, slozka, zaklad), "wb") as f:
                        shutil.copyfileobj(zdroj, f)
                obrazky.add(zaklad)

    zaznamy, doklady, prepisy = [], [], {}
    for z in rod["zapisy"]:
        soubor = z["obrazek"] if z["obrazek"] in obrazky and z["obrazek"] != f"{z['klic']}.jpg" else None
        if z["original"] or z["preklad"]:
            prepisy[z["klic"]] = bez_prazdnych({"orig": z["original"], "cs": z["preklad"]})
        if z["druh"] == "D":
            # Rodinný doklad: popis je popisek pro web nástroje Rodokmen, ostatní pole drží přesně údaje appky.
            kdo = sorted({predci[o["id"]] for o in rod["osoby"] if o["id"] in predci and z["klic"] in o["zapisy"]})
            doklady.append(dict({"img": z["klic"], "popis": ", ".join(x for x in (z["nazev"], z["popis"]) if x),
                                 "osoby": kdo, "nazev": z["nazev"]},
                                **bez_prazdnych({"podtitul": z["popis"], "shrnuti": z["shrnuti"], "datum": z["datum"],
                                                 "svazek": z["svazek"], "snimek": z["snimek"], "odkaz": z["odkaz"],
                                                 "soubor": soubor})))
        else:
            zaznamy.append(bez_prazdnych({"klic": z["klic"], "svazek": z["svazek"], "snimek": z["snimek"],
                                          "druh": z["druh"], "datum": z["datum"], "nazev": z["nazev"],
                                          "popis": z["popis"], "shrnuti": z["shrnuti"], "odkaz": z["odkaz"],
                                          "soubor": soubor}))

    def uloz(jmeno, obsah):
        with open(os.path.join(data, jmeno), "w", encoding="utf-8", newline="\n") as f:
            f.write(obsah if isinstance(obsah, str) else json.dumps(obsah, ensure_ascii=False, indent=1) + "\n")

    uloz("osoby.py", osoby_py(rod, doklady))
    uloz("zaznamy.json", zaznamy)
    uloz("dokumenty.json", doklady)
    uloz("prepisy.json", prepisy)
    uloz("svazky.json", {s["id"]: bez_prazdnych({"archiv": s["archiv"], "svazek": s["nazev"], "popis": s["popis"],
                                                 "url": s["url"]}) for s in rod["svazky"]})
    uloz("mista.json", {m["nazev"]: bez_prazdnych({"re": m["re"], "lat": m["lat"], "lon": m["lon"]}) for m in rod["mista"]})
    if rod["stavby"]:
        uloz("stavby.json", {s["nazev"]: bez_prazdnych({k: v for k, v in s.items() if k != "nazev"}) for s in rod["stavby"]})
    if not os.path.exists(os.path.join(data, "zvyrazneni.json")):
        uloz("zvyrazneni.json", {})
    def ve_vyzkumu(h):
        # Hodnota obrázku z appky -> zápis ve výzkumu: „žádný“, kresba, nebo cesta k souboru v obrazky/.
        return "žádný" if h == "zadny" else f"obrazky/{h}" if "." in h else h

    def radek_obrazku(h):
        return f"*Obrázek:* {ve_vyzkumu(h)}\n\n" if h else ""

    uloz("zajimavosti.md", "".join(
        f"## {z['nazev']}\n\n{z['text']}\n\n" + radek_obrazku(z["obrazek"])
        + (f"*Podklady:* {z['podklady']}\n\n" if z["podklady"] else "")
        for z in rod["zajimavosti"]))
    if rod["pribeh"]:
        # Obrázek úvodu do hlavičky (obrazek:), obrázky kapitol zůstanou řádky *Obrázek:* s cestou obrazky/<soubor>.
        p = rod["pribeh"]
        hodnoty = [ve_vyzkumu(h) for _, h in pribeh["obrazky"]]
        uvodni = hodnoty[0] if pribeh["banner"] else None
        text = vyzkum.sloz_pribeh(pribeh["radky"], [None] + hodnoty[1:] if pribeh["banner"] else hodnoty)
        uloz("pribeh.md", "---\n" + f"title: {p['nazev']}\n" + (f"lead: {p['uvod']}\n" if p["uvod"] else "")
             + (f"obrazek: {uvodni}\n" if uvodni else "") + f"---\n\n{text}\n")

    # web.json: název a popis rodokmenu; ostatní nastavení webu z kostry projektu zůstane.
    web = {}
    if os.path.exists(os.path.join(data, "web.json")):
        try:
            web = json.load(open(os.path.join(data, "web.json"), encoding="utf-8-sig"))
        except ValueError:
            web = {}
    web["nazev"], web["popis"] = rod["nazev"] or "", rod["popis"] or ""
    uloz("web.json", web)

    # Co appka měla ve chvíli převzetí (data/appka.json -> navazano): vyzkum.py podle toho pozná, co je od té
    # doby nové, a aktualizace z appky pošle zpátky beze změny. Otisky počítá stejný kód jako při nahrání.
    stav = vyzkum.nacti_stav(cil, None)
    otisky = {f"{druh}:{eid}": vyzkum.otisk(x)
              for druh, entity in (("o", vyzkum.osoby(stav)), ("z", vyzkum.zapisy(stav)), ("d", vyzkum.dokumenty(stav)))
              for eid, x in entity.items()}
    pridano, zmeneno = {}, {}
    for o in rod["osoby"]:
        for kam, co in ((pridano, o["pridano"]), (zmeneno, o["zmeneno"])):
            if co:
                kam[f"o:{o['id']}"] = co
    for z in rod["zapisy"]:
        for kam, co in ((pridano, z["pridano"]), (zmeneno, z["zmeneno"])):
            if co:
                kam[f"{'d' if z['druh'] == 'D' else 'z'}:{z['klic']}"] = co
    ted = datetime.datetime.now().astimezone().replace(microsecond=0).isoformat()
    appka = {"navazano": {"rod": rod_id, "url": url, "kdy": ted, "aktualizace": rod["aktualizace"],
                          "pridano": pridano, "zmeneno": zmeneno, "otisky": otisky}}
    uloz("appka.json", appka)
    return appka, len(obrazky)


def stav_md(rod, rod_id, url, cil):
    """data/STAV.md: vstupní bod nástroje Rodokmen. Existující (kostra projektu) jen doplní."""
    predku = sum(1 for o in rod["osoby"] if o["kekule"] is not None)
    dnes = datetime.date.today()
    oddil = "\n".join([
        "## Navázáno na rodokmen ve FamilySaga",
        "",
        f"- {dnes.day}. {dnes.month}. {dnes.year} převzato z {url}/tree/{rod_id} (nástroj navaz.py převodního skillu):",
        f"  {predku} předků, {len(rod['osoby']) - predku} dalších příbuzných, {len(rod['zapisy'])} zápisů a dokladů.",
        "- Osoby mají v `data/osoby.py` své `id` z appky. **Neměnit a nemazat**, jinak appka osobu založí znovu.",
        "  Nově dohledaný předek se zapíše běžně pod svým číslem, bez `id`.",
        "- Většina převzatých údajů je od rodiny (`fam`), ne z matriky. Bádání je má ověřit a doložit zápisy.",
        f"- Výsledky se nahrávají do téhož rodokmenu: `python -I -X utf8 <převodní skill>/tools/vyzkum.py . --rod {rod_id}`",
        "  (nejdřív bez `--ano`, po souhlasu uživatele s `--ano`). Co rodina opravila v appce, se nepřepíše.",
        f"- Co rodina mezitím změnila v appce: `python -I -X utf8 <převodní skill>/tools/zmeny.py . --rod {rod_id}`",
        "  Pustit na začátku každého sezení a před každým nahráním, změny zapracovat sem a převzetí potvrdit.",
        f"- Co rodina badateli vzkazuje: `python -I -X utf8 <převodní skill>/tools/poznamky.py . --rod {rod_id}`",
        "- Od prvního nahrání je zdrojem rodokmenu tahle složka. Nový soubor GEDCOM už do něj appka nevezme.",
        ""])
    cesta = os.path.join(cil, "data", "STAV.md")
    if os.path.exists(cesta):
        with open(cesta, "a", encoding="utf-8", newline="\n") as f:
            f.write("\n" + oddil)
    else:
        with open(cesta, "w", encoding="utf-8", newline="\n") as f:
            f.write(f"# Stav výzkumu: {rod['nazev'] or rod_id}\n\n" + oddil
                    + "\n## Rozpracováno\n\n- Zatím nic. Začni tím, kterou větev chce uživatel prozkoumat.\n")


# ---------- kontrola: dá výzkum zpátky přesně to, co appka má? ----------

def porovnej(puvodni, zpet):
    """Rozdíly mezi rodem z appky a tím, co by z nové složky poslal vyzkum.py. Prázdný seznam = beze ztrát."""
    rozdily = []

    def podle(seznam, klic):
        return {x[klic]: x for x in seznam}

    for nazev, klic, jmeno in (("osoby", "id", "osoba"), ("zapisy", "klic", "zápis"), ("svazky", "id", "svazek"),
                               ("mista", "nazev", "místo"), ("stavby", "nazev", "stavba")):
        a, b = podle(puvodni[nazev], klic), podle(zpet[nazev], klic)
        for k in a.keys() - b.keys():
            rozdily.append(f"{jmeno} {k}: ve složce výzkumu chybí")
        for k in b.keys() - a.keys():
            rozdily.append(f"{jmeno} {k}: ve složce výzkumu je navíc")
        for k in a.keys() & b.keys():
            for pole in a[k]:
                if a[k][pole] != b[k][pole]:
                    rozdily.append(f"{jmeno} {k}, {pole}: appka {a[k][pole]!r}, výzkum {b[k][pole]!r}")
    for pole in ("nazev", "popis", "aktualizace", "rody", "zajimavosti", "pribeh"):
        x, y = puvodni[pole], zpet[pole]
        if pole == "rody":
            x, y = sorted(x), sorted(y)
        if x != y:
            rozdily.append(f"{pole}: po převodu se liší")
    return rozdily


def over(rod, rod_id, cil):
    docasna = tempfile.mkdtemp(prefix="familysaga-navaz-")
    try:
        stav, pridano, zmeneno, aktualizace = vyzkum.bez_historie(cil, zapsat=False)
        cesta, _, _ = vyzkum.zapis_xml(rod_id, stav, pridano, zmeneno, aktualizace, docasna, cil)
        return porovnej(rod, precti(ET.parse(cesta).getroot()))
    finally:
        shutil.rmtree(docasna, ignore_errors=True)


# ---------- hlavní ----------

def co_brani(cil):
    """Proč do složky nejde navázat (už v ní výzkum je), nebo None."""
    data = os.path.join(cil, "data")
    if os.path.exists(os.path.join(cil, "rodokmen.json")):
        return "je v ní pracovní soubor převodu (rodokmen.json)"
    if os.path.isdir(os.path.join(cil, "vyrezy")) and os.listdir(os.path.join(cil, "vyrezy")):
        return "složka vyrezy/ už obsahuje obrázky"
    if not os.path.isdir(data) or not os.listdir(data):
        return None
    # Čerstvě založený projekt nástroje Rodokmen (prázdné kostry) nevadí, cokoli vyplněného ano.
    try:
        stav = vyzkum.nacti_stav(cil, None)
    except Exception as ex:
        return f"data/ se nepodařilo přečíst ({ex})"
    if stav["P"] or stav["SIDE"] or stav["zaznamy"] or stav["dokumenty"] or stav["prepisy"] or stav["svazky"]:
        return "v data/ už jsou osoby nebo zápisy"
    if (stav.get("appka") or {}).get("navazano") or vyzkum.zajimavosti(stav.get("zajimavosti")) \
            or vyzkum.pribeh(stav.get("pribeh")):
        return "v data/ už je převzatý rodokmen, sepsané zajímavosti nebo příběh rodu"
    return None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("slozka", nargs="?", default=".", help="prázdná složka, kde bude výzkum")
    ap.add_argument("--rod", help="označení rodokmenu z adresy appky (familysaga.eu/tree/<označení>)")
    ap.add_argument("--archiv", help="místo stahování použít archiv rodokmenu stažený z appky (ZIP)")
    ap.add_argument("--url", help="adresa appky (jinak FAMILYSAGA_URL, ~/.familysaga.json, https://familysaga.eu)")
    a = ap.parse_args()

    cil = os.path.abspath(a.slozka)
    if not a.rod and not a.archiv:
        ap.error("chybí --rod (označení rodokmenu z adresy appky)")
    brani = co_brani(cil)
    if brani:
        sys.exit(f"Ve složce {cil} už výzkum je ({brani}). Nic jsem nezměnil.\n"
                 "Navázat jde jen do prázdné složky nebo do čerstvě založeného projektu nástroje Rodokmen.\n"
                 "Když tady už bádáte, výsledky nahrajte příkazem vyzkum.py. Jinak zvolte novou prázdnou složku.")
    url, klic = vyzkum.nastaveni_nahravani(a.url, None)
    if not klic and not a.archiv:
        sys.exit("Chybí klíč. V appce: Nastavení, záložka Data, Nahrávání z výzkumu, Propojit s AI. Appka ukáže kód,"
                 " ten předejte příkazem „familysaga.py propoj <kód>“ a klíč se uloží sám.")

    docasna = tempfile.mkdtemp(prefix="familysaga-navaz-")
    try:
        if a.archiv:
            archiv = os.path.abspath(a.archiv)
            if not os.path.isfile(archiv):
                sys.exit(f"Archiv {archiv} neexistuje. Nic jsem nezměnil.")
        else:
            rod_id = vyzkum.oznaceni_rodu(a.rod)
            archiv = os.path.join(docasna, "rod.zip")
            stahni(url, klic, f"/api/rody/{rod_id}/stazeni", archiv)
        try:
            with zipfile.ZipFile(archiv) as z:
                koren = ET.parse(io.BytesIO(z.read("rodokmen.xml"))).getroot()
        except (zipfile.BadZipFile, KeyError, ET.ParseError) as ex:
            sys.exit(f"Appka neposlala archiv rodokmenu, kterému rozumím ({ex}). Nic jsem nezměnil.")
        rod = precti(koren)
        if a.archiv:
            rod_id = vyzkum.slug(koren.get("id") or "")
            if not rod_id or (a.rod and vyzkum.oznaceni_rodu(a.rod) != rod_id):
                sys.exit(f"Archiv patří k rodokmenu „{koren.get('id')}“, ne k „{a.rod}“. Nic jsem nezměnil.")
        if not rod["osoby"]:
            sys.exit(f"Rodokmen {url}/tree/{rod_id} je zatím prázdný, není na co navázat. Nic jsem nezměnil.")
        # Čas poslední změny v appce: převzatý stav ji už obsahuje, výzkum se na ni příště nemá ptát znovu.
        try:
            posledni = None if a.archiv else stahni(url, klic, f"/api/rody/{rod_id}/zmeny/pro-vyzkum").get("posledni")
        except SystemExit:
            posledni = None

        os.makedirs(cil, exist_ok=True)
        appka, obrazku = zaloz(rod, rod_id, url, archiv, cil)
        if posledni:
            zmeny.zapis_prevzeti(appka, rod_id, url, posledni)
            with open(os.path.join(cil, "data", "appka.json"), "w", encoding="utf-8", newline="\n") as f:
                f.write(json.dumps(appka, ensure_ascii=False, indent=1) + "\n")
        stav_md(rod, rod_id, url, cil)
    finally:
        shutil.rmtree(docasna, ignore_errors=True)

    predku = [o["kekule"] for o in rod["osoby"] if o["kekule"] is not None]
    print(f"Převzato z {'archivu ' + archiv if a.archiv else f'{url}/tree/{rod_id}'} do {cil}:")
    print(f"  {len(predku)} předků v {max(predku, default=0).bit_length()} generacích, {len(rod['osoby']) - len(predku)}"
          f" dalších příbuzných, {len(rod['zapisy'])} zápisů a dokladů, {obrazku} obrázků, {len(rod['mista'])} míst.")
    doplnit = [o["jmeno"] for o in rod["osoby"] if "(doplňte)" in o["jmeno"]]
    if doplnit:
        print(f"  Místa ve stromu, která v appce ještě nikdo nevyplnil: {', '.join(doplnit)}. Zeptej se na ně"
              " uživatele a doplň je v data/osoby.py (id nech), jinak není od čeho bádat.")
    rozdily = over(rod, rod_id, cil)
    if not rozdily:
        print("  Kontrola: složka dává zpátky přesně to, co appka má. Nahrání hned teď by nic nezměnilo.")
    else:
        print(f"  POZOR, {len(rozdily)} údajů by se při nahrání vrátilo jinak, než je appka má:")
        for r in rozdily[:30]:
            print(f"    {r}")
        if len(rozdily) > 30:
            print(f"    ... a dalších {len(rozdily) - 30}")
        print("  Nahrávání to nebrání (appka tyhle údaje vezme jako změnu z výzkumu), ale řekněte to uživateli.")
    print("Dál: bádání s nástrojem Rodokmen v této složce (začni u data/STAV.md), výsledky nahrává")
    print(f"  python -I -X utf8 <skill>/tools/vyzkum.py . --rod {rod_id}")


if __name__ == "__main__":
    main()
