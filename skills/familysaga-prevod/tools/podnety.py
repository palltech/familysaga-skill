#!/usr/bin/env python3
"""Podněty na zajímavosti: co nástroj Rodokmen při bádání nabídl, uživatel schválil a tenhle skill má zpracovat.

    python -I -X utf8 <skill>/tools/podnety.py <složka výzkumu>                                   co čeká
    python -I -X utf8 <skill>/tools/podnety.py <složka výzkumu> --hotovo "<název>" --jako zajimavost
    python -I -X utf8 <skill>/tools/podnety.py <složka výzkumu> --hotovo "<název>" --jako smazano

Fronta je data/podnety.md ve výzkumu, zapisuje do ní bádání podle pokynů v CLAUDE.md (nastav_projekt.py).
Do appky se nenahrává. --hotovo podnět z fronty odebere a nechá po něm řádek v oddílu Vyřízené, ať se nenabízí znovu.
Hotovou zajímavost musí předtím někdo zapsat do data/zajimavosti.md, program ji nepíše. Nic neposílá.

Starší způsob, řádek „*Podnět pro FamilySaga (...):* ...“ přímo v zajimavosti.md, se bere jako čekající podnět taky:
zajímavost už je, má se rozvést. --hotovo pak odebere jen ten řádek.
"""
import argparse, os, re, sys
from datetime import date

for _s in (sys.stdout, sys.stderr):
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8", errors="replace")

SOUBOR = "podnety.md"
VYRIZENE = "# Vyřízené"
# Celý odstavec: řádek s podnětem a jeho pokračování až po prázdný řádek, další *Popisek:* nebo nadpis.
STARSI = re.compile(r"^[ \t]*\*Podnět pro FamilySaga[^*\n]*:?\*:?[^\n]*(?:\n(?![ \t]*(?:\n|\*|#|$))[^\n]+)*\n?", re.M)
# Obecné události, ke kterým se dá najít souvislost i mimo matriky.
UDALOST = re.compile(r"\b(hladomor|hladov|epidemi|choler|mor(?:u|em|ová|ové)?\b|neštovic|tyf|červenk|úplavic|chřipk|válk|válečn"
                     r"|vojsk|voják|vojác|lazaret|požár|povod[eň]|neúrod|drahot|revolu|toleranč|žebr|robot)", re.I)
# Řemesla, stavby a zvyky se hledají jen v nadpisu: v textu je řemeslo skoro u každého předka.
TEMATA = (
    ("řemeslo", re.compile(r"\b(soukeni|soukení|postřihač|tkad|tkalc|barvíř|mlynář|mlýn|kovář|kovárn|švec|ševc|obuvn|krejč|zední|tesař|truhlář"
                           r"|hrnčíř|bednář|kolář|řezní|řeznic|pekař|sklář|sklárn|havíř|horní[kc]|forman|hostinsk|hospod|pivovar|kantor|rychtář"
                           r"|konšel|hrobní|hrobař|porodní b|pasák|ovčák|myslive|vorař|uhlíř|cech)", re.I)),
    ("stavba", re.compile(r"\b(kostel(?!ní[kc])|hřbitov|hrad(?:u|em|ě|y)?\b|zám(?:ek|k)|klášter|kapl|far[auy]\b|škol|špitál|nádraží|železnic)", re.I)),
    ("zvyk nebo právo", re.compile(r"\b(evangel|protestant|židov|nepomu|svatořeč|pou[tť]|masopust|posvícen|věno|výmin|výměn[ek]"
                                   r"|nezletil|překážk|příbuzenstv|poddan|vyvaz|rukuj|odvod|konskrip)", re.I)))
VNEJSI = "z vnějších zdrojů"
# Odkaz jinam než na snímek v archivu = zajímavost už vnější zdroj má.
ODKAZ = re.compile(r"https?://([^/\s)]+)")
ARCHIV = re.compile(r"archiv|portafontium|ebadatelna|badatelna|actapublica|soapraha|aron|vademecum|familysearch|matricula|cuzk", re.I)


def bez_podnetu(text):
    """zajimavosti.md bez řádků pro FamilySaga: rodina v appce pokyny k práci vidět nemá."""
    return STARSI.sub("", text or "")


def oddily(text):
    """[(nadpis, začátek, konec)] oddílů „## “; oddíl končí dalším nadpisem první nebo druhé úrovně."""
    hranice = [(m.start(), m.group(1), m.group(2).strip()) for m in re.finditer(r"^(##?) (.*)$", text, re.M)]
    return [(n, a, hranice[i + 1][0] if i + 1 < len(hranice) else len(text))
            for i, (a, uroven, n) in enumerate(hranice) if uroven == "##"]


def cekajici(podnety, zajimavosti):
    """Co čeká: [(název, text, "fronta"|"zajimavost")]."""
    ven = [(n, podnety[a:b].partition("\n")[2].strip(), "fronta") for n, a, b in oddily(podnety or "")]
    for n, a, b in oddily(zajimavosti or ""):
        for m in STARSI.finditer(zajimavosti[a:b]):
            ven.append((n, m.group(0).strip(), "zajimavost"))
    return ven


def k_rozvedeni(seznam):
    """Starší zajímavosti bez vnějších zdrojů, ke kterým by se něco mohlo najít: [(nadpis, druh)].
    seznam = [(nadpis, text, podklady)]. Je to hrubý výběr podle slov, rozhoduje ten, kdo text přečte."""
    v = []
    for i, (n, t, p) in enumerate(seznam):
        vse = f"{t} {p}"
        if VNEJSI in vse.lower() or any(not ARCHIV.search(h) for h in ODKAZ.findall(vse)):
            continue
        tema = next((d for d, vzor in TEMATA if vzor.search(n)), None)
        if UDALOST.search(n):
            v.append((0, i, n, "událost"))
        elif tema:
            v.append((1, i, n, tema))
        elif UDALOST.search(t):
            v.append((2, i, n, "událost v textu"))
    return [(n, druh) for _, _, n, druh in sorted(v)]


def vyrid(podnety, zajimavosti, nazev, jako, dnes):
    """Odebere podnět. Vrací nové texty (podnety, zajimavosti), nebo None, když takový nečeká."""
    fronta = [(a, b) for n, a, b in oddily(podnety) if n == nazev]
    if fronta:
        a, b = fronta[0]
        podnety = podnety[:a] + podnety[b:]
    else:
        for n, a, b in oddily(zajimavosti):
            if n == nazev and STARSI.search(zajimavosti[a:b]):
                zajimavosti = zajimavosti[:a] + re.sub(r"\n{3,}", "\n\n", STARSI.sub("", zajimavosti[a:b])) + zajimavosti[b:]
                break
        else:
            return None
    if not podnety.strip():
        podnety = "# Podněty pro FamilySaga\n"
    if not re.search(rf"^{VYRIZENE}[ \t]*$", podnety, re.M):
        podnety = podnety.rstrip("\n") + f"\n\n{VYRIZENE}\n"
    popis = {"zajimavost": "zajímavost", "smazano": "smazáno"}[jako]
    radek = f"- {nazev}: {popis}, {dnes.day}. {dnes.month}. {dnes.year}\n"
    podnety = re.sub(rf"^{VYRIZENE}[ \t]*\n+", lambda m: f"{VYRIZENE}\n\n{radek}", podnety + "\n", count=1, flags=re.M)
    return podnety.rstrip("\n") + "\n", zajimavosti


def cti(slozka, jmeno):
    cesta = os.path.join(slozka, "data", jmeno)
    if not os.path.isfile(cesta):
        return ""
    with open(cesta, encoding="utf-8", newline="") as f:
        return f.read()


def zapis(slozka, jmeno, text, puvodni):
    if "\r\n" in puvodni:
        text = text.replace("\n", "\r\n")
    with open(os.path.join(slozka, "data", jmeno), "w", encoding="utf-8", newline="") as f:
        f.write(text)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("slozka", nargs="?", default=".", help="složka výzkumu")
    ap.add_argument("--hotovo", metavar="NAZEV", help="vyřízený podnět (název přesně z výpisu)")
    ap.add_argument("--jako", choices=("zajimavost", "smazano"), help="jak podnět dopadl")
    a = ap.parse_args()
    if bool(a.hotovo) != bool(a.jako):
        ap.error("--hotovo a --jako patří k sobě")
    if not os.path.isfile(os.path.join(a.slozka, "data", "osoby.py")):
        sys.exit(f"Ve složce {os.path.abspath(a.slozka)} není výzkum (data/osoby.py).")
    p0, z0 = cti(a.slozka, SOUBOR), cti(a.slozka, "zajimavosti.md")
    p, z = p0.replace("\r\n", "\n"), z0.replace("\r\n", "\n")

    if a.hotovo:
        if a.jako == "zajimavost" and a.hotovo not in [n for n, _, _ in oddily(z)]:
            print(f"Pozor: v data/zajimavosti.md není nadpis „{a.hotovo}“. Když se jmenuje jinak, je to v pořádku.")
        nove = vyrid(p, z, a.hotovo, a.jako, date.today())
        if nove is None:
            sys.exit(f"Podnět „{a.hotovo}“ nečeká. Nic jsem nezměnil.")
        zapis(a.slozka, SOUBOR, nove[0], p0)
        if nove[1] != z:
            zapis(a.slozka, "zajimavosti.md", nove[1], z0)
        print(f"Vyřízeno: {a.hotovo}. Změněné soubory v data/ patří do uloženého výzkumu (commit).")
        return
    seznam = cekajici(p, z)
    print(f"Čekajících podnětů: {len(seznam)}")
    for nazev, text, kde in seznam:
        print(f"\n== {nazev}" + (" (zajímavost už je, má se rozvést)" if kde == "zajimavost" else ""))
        print(text)


if __name__ == "__main__":
    main()
