#!/usr/bin/env python3
"""Co se změnilo v appce a má to převzít výzkum (opačný směr k vyzkum.py). V appce nic nemění, jen čte.

Použití (ze složky výzkumu):
    python -I -X utf8 <skill>/tools/zmeny.py . --rod novakovi
    python -I -X utf8 <skill>/tools/zmeny.py . --rod novakovi --prevzato 2026-12-09T18:17:00+00:00

Vypíše změny, které správce v appce udělal nebo přijal od minulého převzetí: úpravy a nové osoby z appky, vrácení,
jiné verze údajů a hodnoty z výzkumu, které správce při střetu nepřijal (appka si nechala svou). U každé změny je,
kam patří ve výzkumu (data/osoby.py, zaznamy.json, prepisy.json), přesná hodnota a jestli ji výzkum už má.

Změny se zapracují do výzkumu, výzkum se uloží (commit, když je v gitu) a převzetí se potvrdí: --prevzato s časem,
který vypsal první běh. Čas se uloží do data/appka.json a příště se vypíše jen to, co přibylo po něm.

Hodnoty přebírat PŘESNĚ (stejný text i pořadí faktů): co se liší, appka při příštím nahrání bere jako novou
změnu z výzkumu, a když ji mezitím někdo v appce upravil, jako střet.

--rod je označení rodokmenu z adresy appky (familysaga.eu/rod/<označení>). Adresa appky a klíč jako u nahrávání:
FAMILYSAGA_URL a FAMILYSAGA_KLIC, jinak soubor ~/.familysaga.json. Číst změny smí jen správce rodokmenu.
"""
import argparse
import datetime
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vyzkum as imp  # noqa: E402  (stejná složka: čtení výzkumu a nastavení nahrávání)

STAVY = {"Dolozeno": "doc", "Pravdepodobne": "prob", "Rodina": "fam", "CiziStrom": "mh", "Nezname": "unk"}
POHLAVI = {"Muz": "M", "Zena": "F", "Nezname": ""}
# Appka posílá výčty jako čísla (PuvodUdaje, StavZmeny).
PUVOD = {0: "z vyprávění", 1: "z rodinného dokladu", 2: "z matriky"}
JINA_VERZE = 3
# Pole appky -> klíč v data/osoby.py (P a SIDE se liší jen u poznámky a vazby).
POLE_P = {"jmeno": "n", "roky": "y", "stav": "st", "pohlavi": "sex", "fakta": "f", "poznamka": "note",
          "sourozenci": "sib", "zapisy": "r", "kekule": "číslo v P", "vztah": "k"}
POLE_SIDE = dict(POLE_P, poznamka="t", kekule="(v P pod tímto číslem)")
POLE_ZAPISU = {"original": "prepisy.json[klíč].orig", "preklad": "prepisy.json[klíč].cs"}


class Nejde(Exception):
    """Změny se nepodařilo zjistit (text pro uživatele)."""


# ---------- hodnoty appky -> hodnoty výzkumu ----------

def hodnota_pro_vyzkum(pole, json_text):
    """JSON hodnota z appky -> hodnota, jak se píše ve výzkumu."""
    if json_text is None:
        return None
    h = json.loads(json_text)
    if pole == "stav":
        return STAVY.get(h, h)
    if pole == "pohlavi":
        return POHLAVI.get(h, h)
    return h


def osoba_pro_vyzkum(cela):
    """Celá osoba z appky (JSON všech polí) -> dict pro data/osoby.py."""
    o = json.loads(cela)
    vysledek = {"n": o.get("jmeno")}
    if o.get("roky"):
        vysledek["y"] = o["roky"]
    vysledek["st"] = STAVY.get(o.get("stav"), "fam")
    if POHLAVI.get(o.get("pohlavi")):
        vysledek["sex"] = POHLAVI[o["pohlavi"]]
    vysledek["f"] = o.get("fakta") or []
    if o.get("sourozenci"):
        vysledek["sib"] = o["sourozenci"]
    if o.get("zapisy"):
        vysledek["r"] = o["zapisy"]
    return o, vysledek


def kde_ve_vyzkumu(cil, klic, osoby):
    if cil == "zapis":
        return f"zápis „{klic}“ (data/zaznamy.json, přepis a překlad v prepisy.json)"
    o = osoby.get(klic)
    if o is None:
        return f"osoba {klic} (ve výzkumu není)"
    if o.get("kekule") is not None:
        return f"osoba {klic}: {o['jmeno']} (data/osoby.py, P[{o['kekule']}])"
    return f"osoba {klic}: {o['jmeno']} (data/osoby.py, SIDE, k={o.get('vztah')})"


# ---------- dotaz na appku ----------

def stahni(url, klic, rod, od):
    adresa = f"{url}/api/rody/{rod}/zmeny/pro-vyzkum"
    if od:
        adresa += "?od=" + urllib.parse.quote(od)
    pozadavek = urllib.request.Request(adresa, headers={"Authorization": f"Bearer {klic}", "User-Agent": "familysaga-prevod"})
    try:
        with urllib.request.urlopen(pozadavek, timeout=60) as odpoved:
            return json.loads(odpoved.read().decode("utf-8"))
    except urllib.error.HTTPError as ex:
        telo = ex.read().decode("utf-8", errors="replace")
        try:
            chyby = json.loads(telo).get("chyby") or [telo]
        except (ValueError, AttributeError):
            chyby = [{401: "Klíč neplatí nebo chybí. V appce: Nastavení rodokmenu, Nahrávání z výzkumu, vytvořit klíč.",
                      403: "Tenhle účet není správce rodokmenu, změny číst nesmí.",
                      404: "Takový rodokmen appka nezná."}.get(ex.code, f"HTTP {ex.code}: {telo[:300]}")]
        raise Nejde("Appka odmítla: " + "; ".join(chyby))
    except (urllib.error.URLError, OSError, ValueError) as ex:
        raise Nejde(f"Appka na {url} neodpovídá ({getattr(ex, 'reason', ex)}). Zkuste to za chvíli znovu.")


# ---------- co už výzkum převzal ----------

def klic_prevzeti(rod, url):
    """Stejně označený rod může být ve víc appkách (web, vlastní počítač): každá má svůj čas převzetí."""
    return f"{rod}@{urllib.parse.urlsplit(url).netloc}"


def prevzato_do(appka, rod, url):
    """Čas posledního převzetí změn z téhle appky, None = ještě žádné."""
    appka = appka or {}
    rody = appka.get("rody") or {}
    if klic_prevzeti(rod, url) in rody:
        return rody[klic_prevzeti(rod, url)].get("prevzato_do")
    # Starší zápis jen pod označením rodu: platí pro appku, ze které je výzkum převzatý (navaz.py).
    puvodni = (appka.get("navazano") or {}).get("url")
    return (rody.get(rod) or {}).get("prevzato_do") if puvodni and puvodni.rstrip("/") == url else None


def zapis_prevzeti(appka, rod, url, cas):
    appka.setdefault("rody", {})[klic_prevzeti(rod, url)] = {"prevzato_do": cas}


def platna(z):
    """JSON hodnota, která po téhle změně v appce platí (u střetu a jiné verze ta původní)."""
    return z.get("puvodni") if z.get("davkaId") or z["stav"] == JINA_VERZE else z.get("nova")


def uz_ve_vyzkumu(z, osoby, prepisy):
    """Má výzkum to, co v appce po změně platí? True/False, None = nejde porovnat."""
    pole, plati = z["pole"], platna(z)
    if z["cil"] == "osoba":
        o = osoby.get(z["klicCile"])
        if pole == "*":
            return (o is None) == (plati is None)
        if o is None:
            return False
        if pole not in ("jmeno", "roky", "stav", "pohlavi", "fakta", "sourozenci", "poznamka", "kekule", "vztah"):
            return None
        ma = o.get(pole)
    elif pole in POLE_ZAPISU:
        ma = ((prepisy or {}).get(z["klicCile"]) or {}).get({"original": "orig", "preklad": "cs"}[pole])
    else:
        return None
    return (ma or None) == (hodnota_pro_vyzkum(pole, plati) or None)


def misto_obsazene(z, osoby):
    """Nová osoba z appky na místě ve stromu, kde má výzkum někoho jiného: vrátí toho druhého."""
    if z["cil"] != "osoba" or z["pole"] != "*" or not platna(z) or z["klicCile"] in osoby:
        return None
    n = json.loads(platna(z)).get("kekule")
    return next((o for o in osoby.values() if n is not None and o.get("kekule") == n), None)


def chybi_ve_vyzkumu(zmeny, stav):
    """Změny, které výzkum ještě nemá: u každého údaje rozhoduje jen ta poslední. Vrací (změny, obsazená místa)."""
    osoby, prepisy = imp.osoby(stav), stav.get("prepisy")
    posledni = {(z["cil"], z["klicCile"], z["pole"]): z for z in zmeny}
    # Osoba, která v appce už není a ve výzkumu taky ne: starší úpravy jejích údajů nic neznamenají.
    pryc = {(c, k) for (c, k, p), z in posledni.items() if p == "*" and platna(z) is None and k not in osoby}
    zbyva = [z for (c, k, _), z in posledni.items() if (c, k) not in pryc and not uz_ve_vyzkumu(z, osoby, prepisy)]
    return zbyva, [(z, o) for z in zbyva if (o := misto_obsazene(z, osoby))]


# ---------- výpis ----------

def popis_zmeny(z):
    """Co se s údajem stalo, srozumitelně."""
    if z.get("davkaId"):
        if z["stav"] == JINA_VERZE:
            return "střet: appka nechala svou hodnotu, hodnotu z výzkumu uložila jako jinou verzi"
        return "střet: správce hodnotu z výzkumu nepřijal, v appce platí jiná"
    if z["stav"] == JINA_VERZE:
        return "jiná verze údaje (v appce platí dál ta stará, tahle je vedle ní)"
    if z.get("vraci"):
        return f"vrácení změny č. {z['vraci']}"
    if z["pole"] == "*" and z.get("puvodni") is None:
        return "nová osoba přidaná v appce" if z["cil"] == "osoba" else "nový záznam"
    if z["pole"] == "*" and z.get("nova") is None:
        return "odebráno v appce"
    return "úprava v appce"


def vypis_zmenu(z, osoby, vyrizeno):
    cil, klic_cile, pole = z["cil"], z["klicCile"], z["pole"]
    side = cil == "osoba" and klic_cile in osoby and osoby[klic_cile].get("kekule") is None
    kdo = z.get("rozhodl") or z.get("autor")
    puvod = PUVOD.get(z.get("puvod"), "") if not z.get("davkaId") else ""
    hlava = f"  č. {z['id']}, {(z.get('rozhodnuto') or z['cas'])[:16].replace('T', ' ')}, {z.get('autor')}"
    if kdo and kdo != z.get("autor"):
        hlava += f" (schválil {kdo})"
    if puvod:
        hlava += f", {puvod}"
    print(hlava + f": {popis_zmeny(z)}" + (" [vyřízeno: výzkum to má, nebo platí novější změna]" if vyrizeno else ""))
    if z.get("poznamka"):
        print(f"    poznámka: {z['poznamka']}")
    if pole == "*" and cil == "osoba" and z.get("nova"):
        o, d = osoba_pro_vyzkum(z["nova"])
        if o.get("kekule") is not None:
            print(f"    do P[{o['kekule']}] (přímý předek):")
            d = {"id": klic_cile, **d}
            if o.get("poznamka"):
                d["note"] = o["poznamka"]
        else:
            print(f"    do SIDE (patří k osobě {o.get('vztah')}); jméno bez závorek, roky a fakta zvlášť:")
            d = {"id": klic_cile, "k": o.get("vztah"), **d, "t": o.get("poznamka") or ""}
        print("    " + repr(d))
        return
    if pole == "*":
        print(f"    bylo: {z.get('puvodni')}")
        print(f"    je:   {z.get('nova')}")
        return
    if cil == "osoba":
        kam = (POLE_SIDE if side else POLE_P).get(pole, pole)
    else:
        kam = POLE_ZAPISU.get(pole, pole)
    print(f"    {pole} ({kam}) v appce platí: {hodnota_pro_vyzkum(pole, platna(z))!r}")
    if z.get("davkaId"):
        print(f"    výzkum navrhoval:     {hodnota_pro_vyzkum(pole, z.get('nova'))!r}")
    elif z["stav"] == JINA_VERZE:
        print(f"    jiná verze:           {hodnota_pro_vyzkum(pole, z.get('nova'))!r}")
        print("    (stačí zmínit v poznámce, údaj se nemění)")
    else:
        print(f"    předtím:              {hodnota_pro_vyzkum(pole, z.get('puvodni'))!r}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("projekt", nargs="?", default=".", help="složka výzkumu (obsahuje data/osoby.py)")
    ap.add_argument("--rod", required=True, help="označení rodokmenu z adresy appky (familysaga.eu/rod/<označení>)")
    ap.add_argument("--url", help="adresa appky (jinak FAMILYSAGA_URL, ~/.familysaga.json, https://familysaga.eu)")
    ap.add_argument("--vse", action="store_true", help="všechny změny, ne jen od minulého převzetí")
    ap.add_argument("--prevzato", metavar="CAS", help="potvrdit převzetí změn do tohoto času (vypíše ho běh bez parametru)")
    ap.add_argument("--json", action="store_true", help="vypsat odpověď appky tak, jak přišla")
    a = ap.parse_args()

    projekt = os.path.abspath(a.projekt)
    if not os.path.isfile(os.path.join(projekt, "data", "osoby.py")):
        sys.exit(f"Ve složce {projekt} není výzkum (data/osoby.py). Rodokmen z appky do prázdné složky převezme navaz.py.")
    rod = imp.slug(a.rod)
    url, klic = imp.nastaveni_nahravani(a.url, None)
    soubor = os.path.join(projekt, "data", "appka.json")
    ulozene = {}
    if os.path.exists(soubor):
        with open(soubor, encoding="utf-8-sig") as f:
            ulozene = json.load(f)

    if a.prevzato:
        try:
            datetime.datetime.fromisoformat(a.prevzato)
        except ValueError:
            sys.exit(f"„{a.prevzato}“ není čas. Patří sem přesně to, co vypsal běh bez --prevzato.")
        zapis_prevzeti(ulozene, rod, url, a.prevzato)
        with open(soubor, "w", encoding="utf-8", newline="\n") as f:
            json.dump(ulozene, f, ensure_ascii=False, indent=1)
            f.write("\n")
        print(f"Převzetí potvrzeno: změny rodu '{rod}' z {url} do {a.prevzato}. Uloženo v data/appka.json"
              " (když je výzkum v gitu, patří do commitu).")
        return

    if not klic:
        sys.exit("Chybí klíč. V appce: Nastavení rodokmenu, Nahrávání z výzkumu, vytvořit klíč. Appka ukáže obsah"
                 " souboru .familysaga.json: uložte ho do své domovské složky.")
    if not a.json:
        import verze
        verze.ohlas()  # zmeny.py se pouští na začátku sezení, tady se to uživatel dozví včas
    od = None if a.vse else prevzato_do(ulozene, rod, url)
    try:
        odpoved = stahni(url, klic, rod, od)
    except Nejde as ex:
        sys.exit(str(ex))
    if a.json:
        print(json.dumps(odpoved, ensure_ascii=False, indent=1))
        return
    zmeny = odpoved.get("zmeny") or []
    od_text = f"od {od}" if od else "od začátku"
    if not zmeny:
        print(f"Appka {url}, rod '{rod}': žádné nové změny ({od_text}). Není co převzít.")
        return

    # Stav na disku, ne poslední commit: rozhoduje, co je ve složce právě teď.
    stav = imp.nacti_stav(projekt, None)
    osoby = imp.osoby(stav)
    zbyva, obsazene = chybi_ve_vyzkumu(zmeny, stav)
    chybi = {z["id"] for z in zbyva}
    prikaz = os.environ.get("FAMILYSAGA_PRIKAZ_ZMENY") or f'"{os.path.abspath(__file__)}"'
    print(f"Appka {url}, rod '{rod}': {len(zmeny)} změn {od_text}, výzkum z nich ještě nemá {len(zbyva)}.")
    if zbyva:
        print("Zapracuj je do výzkumu s přesnými hodnotami, výzkum ulož a potvrď převzetí:")
    else:
        print("Výzkum už má všechno. Stačí potvrdit převzetí:")
    print(f'  python -I -X utf8 {prikaz} "{projekt}" --rod {rod} --prevzato {odpoved["posledni"]}'
          + (f" --url {url}" if a.url else ""))
    for z, o in obsazene:
        print(f"POZOR: {json.loads(platna(z)).get('jmeno')} ({z['klicCile']}) je v appce na místě č. {o['kekule']}, kde má"
              f" výzkum osobu {o['jmeno']}. Když je to tentýž člověk, doplň mu ve výzkumu id=\"{z['klicCile']}\"."
              " Když ne, ať rozhodne uživatel.")

    podle_cile = {}
    for z in zmeny:
        podle_cile.setdefault((z["cil"], z["klicCile"]), []).append(z)
    for (cil, klic_cile), seznam in podle_cile.items():
        print()
        print("== " + kde_ve_vyzkumu(cil, klic_cile, osoby))
        for z in seznam:
            vypis_zmenu(z, osoby, z["id"] not in chybi)


if __name__ == "__main__":
    main()
