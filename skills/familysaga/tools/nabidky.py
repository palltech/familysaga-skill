"""Nabídky, co v appce doplnit: společné pro převod (familysaga.py kontrola) i výzkum (vyzkum.py --nabidky).

U výzkumu z nástroje Rodokmen se nabízí jen to, co bádání v matrikách samo nevyřeší: polohy míst, popisy rodů,
domy předků a rodinné doklady. Co chybí v datech předků (narození, sňatky, povolání), je věc bádání.

Co uživatel odmítl, si pamatuje složka v souboru .familysaga-nabidky.json, ať se to v dalším rozhovoru nenabízí
znovu (zapisuje familysaga.py odmitnuto <klíč>). Jen standardní knihovna, nic se nikam neposílá.
"""
import json, os, re, unicodedata
from datetime import date

import podnety  # stejná složka

SOUBOR = ".familysaga-nabidky.json"
KLIC = re.compile(r"^[a-z0-9][a-z0-9-]{0,80}$")
# „* 1. 2. 1900 Litomyšl čp. 512“ -> Litomyšl. Jen narození, křest, sňatek a úmrtí: tam je obec v 1. pádě.
UDALOST = ("*", "~", "×", "†")
MISTO = re.compile(r"(?:\d{4}|\?)\s+([A-ZÁČĎÉĚÍŇÓŘŠŤÚŮÝŽ][^,;(]*?)(?:\s+čp\.|\s+č\.\s*p\.|,|;|\(|$)")
DRUHY_DOMU = ("dům", "domek", "chalupa", "statek", "usedlost", "grunt", "mlýn", "hospoda", "hostinec", "kovárna", "škola", "fara", "dvůr")
DUM = re.compile(r"(?:\d{4}|\?)\s+([A-ZÁČĎÉĚÍŇÓŘŠŤÚŮÝŽ][^,;(]*?)\s+(?:čp\.|č\.\s*p\.)\s*(\d+)")


class PoskozenySoubor(ValueError):
    pass


def klic(*casti):
    """Stálé označení nabídky: klic("dum", "Nová Ves", 512) -> „dum-nova-ves-512“."""
    t = unicodedata.normalize("NFKD", " ".join(str(c) for c in casti)).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", t.lower()).strip("-")[:80]


def nacti(slozka):
    """Celý obsah souboru: odmítnuté nabídky a nástroj na obrázky (obrazky.py). Chybějící soubor = nic, poškozený je chyba."""
    cesta = os.path.join(slozka, SOUBOR)
    if not os.path.isfile(cesta):
        return {"odmitnute": {}}
    try:
        with open(cesta, encoding="utf-8-sig") as f:
            data = json.load(f)
    except ValueError:
        raise PoskozenySoubor(f"soubor {cesta} nejde přečíst") from None
    seznam = data.get("odmitnute") if isinstance(data, dict) else None
    if not isinstance(seznam, dict):
        raise PoskozenySoubor(f"soubor {cesta} nemá očekávaný tvar")
    return data


def uloz(slozka, data):
    with open(os.path.join(slozka, SOUBOR), "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
        f.write("\n")


def odmitnute(slozka):
    """Odmítnuté nabídky složky: klíč -> datum."""
    return nacti(slozka)["odmitnute"]


def zapis_odmitnuti(slozka, k, zpet=False):
    data = nacti(slozka)
    seznam = dict(data["odmitnute"])
    if zpet:
        seznam.pop(k, None)
    else:
        seznam.setdefault(k, date.today().isoformat())
    uloz(slozka, {**data, "odmitnute": dict(sorted(seznam.items()))})
    return seznam


def mista_z_faktu(fakta):
    """Obce z údajů o narození, křtu, sňatku a úmrtí jedné osoby."""
    for f in fakta:
        if f.startswith(UDALOST) and (m := MISTO.search(f)):
            yield m.group(1).strip()


def vzor_stavby(nazev, vyraz=None):
    """Výraz, podle kterého se dům pozná v údajích. Bez vlastního (dům zapsaný ručně v appce ho nemá) z názvu:
    „Dům čp. 512 v Lipnici“ je i „Lipnice čp. 512“. Stejně to dělá appka."""
    m = None if vyraz else re.search(r"\bč\.?\s*p\.?\s*(\d+)", nazev, re.I)
    if not m:
        return re.compile(vyraz or re.escape(nazev), re.I)
    slova = re.findall(r"\w+", nazev[:m.start()] + " " + nazev[m.end():])
    # Obec = slova od posledního velkého písmena po předložce („v Nové Vsi“), jinak od prvního, které není druh domu.
    od = next((i + 1 for i, s in enumerate(slova) if s in ("v", "ve", "na") and slova[i + 1:i + 2] and slova[i + 1][0].isupper()), None)
    if od is None:
        od = next((i for i, s in enumerate(slova) if s[0].isupper() and s.lower() not in DRUHY_DOMU), len(slova))
    obec = r"\s+".join(r"V(?:es|s[ií])\w*" if s.lower() in ("ves", "vsi") else re.escape(s if len(s) < 4 else s[:max(3, len(s) - 3)]) + r"\w*" for s in slova[od:])
    return re.compile((rf"(?<!\w){obec}[^,;\d]{{0,20}}" if obec else r"(?<!\w)") + rf"č\.?\s*p\.?\s*{m.group(1)}(?!\d)", re.I)


def domy(osoby, vzory):
    """Domy z údajů zemřelých předků, které ještě nejsou mezi stavbami. osoby: [(jméno, fakta)], vzory:
    regulární výrazy zapsaných domů. Vrací [(obec, čp., [jména])], nejdřív domy s nejvíc předky."""
    ven = {}
    for jmeno, fakta in osoby:
        for f in fakta:
            m = DUM.search(f) if f.startswith(UDALOST) else None
            if m and not any(v.search(f) for v in vzory):
                kdo = ven.setdefault((m.group(1).strip(), int(m.group(2))), [])
                if jmeno not in kdo:
                    kdo.append(jmeno)
    return sorted(((o, c, k) for (o, c), k in ven.items()), key=lambda x: (-len(x[2]), x[0], x[1]))


def nabidka_domu(osoby, vzory, odmitnuto=()):
    """Text nabídky domů, nebo None. Vypíše nejvýš pět domů s klíči, ať jde odmítnout i jeden."""
    d = [x for x in domy(osoby, vzory) if klic("dum", x[0], x[1]) not in odmitnuto]
    if not d:
        return None
    return (f"{len(d)} domů s číslem popisným nemá dohledané místo (stavby): "
            + "; ".join(f"{o} čp. {c}, {', '.join(k[:3])}{f' a další {len(k) - 3}' if len(k) > 3 else ''}"
                        f" [{klic('dum', o, c)}]" for o, c, k in d[:5])
            + (f" a dalších {len(d) - 5}" if len(d) > 5 else ""))


def nabidky_vyzkumu(stav, lide, odmitnuto=()):
    """Co nabídnout u výzkumu: [(klíč, název, text)]. stav = vyzkum.nacti_stav, lide = vyzkum.osoby."""
    from familysaga import zije  # až tady: familysaga.py si sám načítá vyzkum.py
    predci = sorted(((o["kekule"], o) for o in lide.values() if "kekule" in o), key=lambda x: x[0])
    ven = []

    vzory = [re.compile(m.get("re") or re.escape(n)) for n, m in (stav.get("mista") or {}).items()]
    bez = {}
    for o in lide.values():
        for n in mista_z_faktu(o["fakta"]):
            if not any(v.search(n) for v in vzory) and klic("poloha", n) not in odmitnuto:
                bez[n] = bez.get(n, 0) + 1
    if bez:
        poradi = sorted(bez, key=lambda n: (-bez[n], n))
        ven.append(("mapa-a-erby-obci", "Mapa a erby obcí", f"bez polohy je {len(bez)} míst z údajů: "
                    + ", ".join(f"{n} [{klic('poloha', n)}]" for n in poradi[:8])
                    + (f" a dalších {len(bez) - 8}" if len(bez) > 8 else "") + ". Zapisuje se do data/mista.json."))

    linie = {int(k): v for k, v in (stav.get("LINES") or {}).items()}
    chybi = [o["jmeno"] for k, o in predci if 8 <= k <= 15
             and not (isinstance(linie.get(k), (tuple, list)) and len(linie[k]) > 1 and str(linie[k][1]).strip())]
    if chybi:
        ven.append(("rody", "Rody", f"bez názvu nebo popisu je {len(chybi)} linií: {', '.join(chybi)}."
                    " Zapisuje se do LINES v data/osoby.py."))

    stavby = [vzor_stavby(n, s.get("re")) for n, s in (stav.get("stavby") or {}).items()
              if s.get("druh") != "kostel"]
    if text := nabidka_domu([(o["jmeno"], o["fakta"]) for k, o in predci if not zije(o, k)], stavby, odmitnuto):
        ven.append(("domy-predku", "Domy předků", text + ". Zapisuje se do data/stavby.json."))

    if not any(d.get("img") for d in stav.get("dokumenty") or []):
        ven.append(("rodinne-doklady", "Rodinné doklady", "žádný doklad: křestní a oddací listy, parte nebo stránky"
                    " z kroniky, které má rodina doma, jdou přiložit i s obrázkem. Zapisuje se do data/dokumenty.json."))

    from vyzkum import zajimavosti
    starsi = [(n, druh) for n, druh in podnety.k_rozvedeni([z[:3] for z in zajimavosti(stav.get("zajimavosti"))])
              if klic("rozvest", n) not in odmitnuto]
    if starsi:
        ven.append(("starsi-zajimavosti", "Starší zajímavosti k doplnění z internetu", f"{len(starsi)} jich možná jde doplnit o to, co se tehdy"
                    " dělo nebo jak se tehdy žilo. Hrubý výběr podle slov, přečti je a nabídni jen ty, kde to dává smysl: "
                    + "; ".join(f"{n} ({druh}) [{klic('rozvest', n)}]" for n, druh in starsi)
                    + ". Zapisuje se do data/zajimavosti.md."))
    return [n for n in ven if n[0] not in odmitnuto]
