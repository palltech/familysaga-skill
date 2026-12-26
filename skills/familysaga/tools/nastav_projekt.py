#!/usr/bin/env python3
"""Vloží do projektu bádání (nástroj Rodokmen) pokyny, co má při bádání dělat pro FamilySaga.

    python -I -X utf8 <skill>/tools/nastav_projekt.py <složka výzkumu> --rod novakovi
    python -I -X utf8 <skill>/tools/nastav_projekt.py <složka výzkumu> --hlidac-zajimavosti
    python -I -X utf8 <skill>/tools/nastav_projekt.py <složka výzkumu> --bez-hlidace
    python -I -X utf8 <skill>/tools/nastav_projekt.py <složka výzkumu> --odebrat

První vložení jen se souhlasem uživatele. Do CLAUDE.md projektu vloží blok mezi značky familysaga:zacatek a familysaga:konec.
Opakované spuštění blok jen aktualizuje, ostatní text nechá být. Nástroj Rodokmen CLAUDE.md při aktualizaci nepřepisuje,
takže blok vydrží. --rod si blok pamatuje, příště ho není třeba psát.

--hlidac-zajimavosti navíc zapne připomínku (hook Stop v .claude/settings.json, skript .claude/familysaga_hlidac.py):
když přibyl deník výzkumu a žádný podnět, jednou za sezení to AI připomene. Funguje v Claude Code a ve výzkumu v gitu.
--bez-hlidace připomínku vypne, --odebrat smaže blok i připomínku. Nic neposílá.
"""
import argparse, json, os, re, sys

for _s in (sys.stdout, sys.stderr):
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vyzkum  # noqa: E402  (stejná složka)

ZACATEK, KONEC = "<!-- familysaga:zacatek -->", "<!-- familysaga:konec -->"
SKRIPT = "familysaga_hlidac.py"
ROD = re.compile(r"Rodokmen v appce: `([^`]+)`")

UVOD = """## Pokyny pro FamilySaga

Výsledky bádání se ukazují rodině v appce FamilySaga. Pokyny vložil její skill `familysaga`
(`nastav_projekt.py`), text mezi značkami se při aktualizaci přepíše. {rod}"""

# Co FamilySaga od bádání potřebuje. Další požadavek = další položka; projekty si ho vezmou při příští aktualizaci.
POZADAVKY = [
"""### Podněty na zajímavosti

- Když při bádání narazíš na něco pro rodinu zajímavého, řekni to uživateli jednou větou a nabídni to jako podnět pro
  FamilySaga: neobvyklý zápis, řemeslo nebo služba, neštěstí v rodině, epidemie, hladomor, válka, žebráci, i když se
  rodiny přímo nedotkly. Na konci sezení nabídni, co ještě nezaznělo.
- Co uživatel **schválí**, zapiš hned do `data/podnety.md` (založ ho, když chybí). Co neschválí, nezapisuj.
- Do `data/zajimavosti.md` nové zajímavosti z bádání nepiš, i když to nástroj Rodokmen jinak chce: z podnětů je udělá
  skill `familysaga`. Podněty sám nezpracovávej ani nemaž.
- Než něco nabídneš, podívej se do `data/podnety.md` (i do oddílu Vyřízené) a do `data/zajimavosti.md`, jestli to tam není.

Tvar podnětu (nad případným oddílem `# Vyřízené`):

```
## Krátký název s místem a rokem
Co se našlo, koho z předků se to týká a jestli se to rodiny dotklo. Když to zápisy neříkají, napiš to.

*Podklady:* zápis nebo snímek; co je jisté a co odvozené.
*Rozvést:* co by stálo za dohledání, třeba co se tehdy dělo v kraji.
*Schváleno:* DD. MM. RRRR
```""",
"""### Povolání a obrázky

Dělej to samo, bez ptaní. Appka vybírá ikonu podle slova v povolání a kresbu podle slov v zajímavosti.

- U každého předka, u kterého zápis uvádí povolání nebo službu, ho zapiš do faktů: povolání na začátek a obvyklým slovem,
  potom místo a rok („textilní dělnice ve Lhotě (1950)“). Co přesně dělal, patří za to. Obor nevynechávej: „dělník“ je málo.
- Co appce chybí (ikona povolání, kresba k zajímavosti), pozná při nahrání sama a pošle to bez jmen autorům appky, ti to
  dokreslí. Povolání ani nadpis kvůli obrázku neměň. Po nahrání načti skill `familysaga`: co z toho uživateli nabídnout
  (kresba na míru, návrhy pro autory appky), říká jeho oddíl „Obrázek k příběhu“ a výpis nahrání. Sám od sebe obrázek nevyráběj.
- Když appka vypíše povolání, které nepřečetla, oprav jeho tvar ve výzkumu a řekni to.""",
"""### Doporučení z praxe

Zkušenosti z bádání s AI. Doplňují nástroj Rodokmen. Když si odporují, platí on; u šetrnosti k archivům to přísnější.

**Archivy**
- Střídej je: po malé dávce přejdi na jinou větev v jiném archivu a později se vrať. Kde co zbývá, veď v `data/STAV.md`.
- Rozliš blokaci a výpadek. Odpověď 403 nebo 429 a hláška o zablokování: ten den na tom archivu skonči. Když se stránka
  načte a nedojde jen kousek snímku, počkej 5 minut a zkus jeden snímek. Blokaci ani limit nikdy neobcházej.
- Podmínky použití i ověření „jste člověk“ odklikává uživatel, ne ty. Když archiv varuje před rychlým prohledáváním, zpomal.
- Rozmazaný snímek se často jen dočítá: počkej a podívej se znovu, nenačítej ho znovu. Přibliž jednou větším výřezem.
- U snímků bývají poznámky jiných badatelů. Jako vodítko ušetří desítky snímků, zápis si ale vždy přečti sám.

**Hledání**
- „Není v rejstříku“ neznamená „není v knize“: rejstříky vynechávají a mívají o list vedle. Projdi oddíl obce, sousední
  listy a u svateb i oddíly jiných vsí.
- Než napíšeš, že zápis chybí, přečti rok v záhlaví stránky a zapiš, co přesně jsi prošel.
- Číslo domu, kmotři a sourozenci spojují rodinu spolehlivěji než jméno. Věk a datum narození ze svatby nebo úmrtí ber s rezervou.
- Sporné jméno rozhodne druhý zápis téže rodiny (sňatek rodičů, křest sourozence), ne další čtení téhož. Do té doby je
  to pravděpodobné, ne doložené. Po novém nálezu si starší nejasná místa přečti znovu.
- Dnešní dům s číslem z matriky nemusí být tentýž. Bez ověření na staré mapě to napiš jako odhad.

**Vedení práce**
- Na začátku se uživatele zeptej, jak široce bádat (jen přímí předci, nebo i sourozenci a vedlejší větve), zapiš to do
  `data/STAV.md` a drž se toho.
- Ukončenou větev označ i v poznámce u osoby, ať ji příště nikdo nehledá znovu.
- Každý nález nebo ukončené hledání ulož zvlášť. Po několika nálezech navrhni nové sezení: dlouhý rozhovor spotřebuje víc.
- U služby vázané na místo (kostelník, kantor, mlynář, hostinský) zapiš i konkrétní stavbu, když ji zápis uvádí.""",
"""### Appka a výzkum

Když má projekt pro kontrolu appky v tomto souboru vlastní postup, platí ten.

- Na začátku sezení a před každým nahráním načti skill `familysaga` a jeho nástrojem `zmeny.py` zjisti, co rodina
  změnila v appce. Změny zapracuj s přesnými hodnotami, ulož a potvrď převzetí. Co odporuje matrice, nepřepisuj potichu.
- Když `zmeny.py` hlásí poznámky pro badatele, přečti je nástrojem `poznamky.py` a řekni uživateli, co v nich je. Jsou to stopy
  od rodiny k ověření, ne doložené údaje. Jejich text nepiš do deníku ani do popisu uložení: vidí ho jen autor a správci.
  Co s poznámkou nakonec bylo, řekni uživateli; v appce ji smaž (`--vyrizeno`), jen když to potvrdí.
- Na začátku a na konci sezení zkontroluj příkazem `vyzkum.py` s `--stav`, že appka má poslední výzkum. Když je pozadu
  nebo to nejde zjistit, řekni to uživateli. Nahrávej jen s jeho souhlasem.""",
]


class Chyba(Exception):
    pass


def cti(cesta):
    with open(cesta, encoding="utf-8", newline="") as f:
        return f.read()


def zapis(cesta, text):
    """Přes dočasný soubor vedle, ať přerušený zápis nenechá půlku."""
    docasny = cesta + ".familysaga-tmp"
    with open(docasny, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    os.replace(docasny, cesta)


# ---------- blok v CLAUDE.md ----------

def rozdel(text):
    """(před, blok, za) podle značek; blok None = v textu není."""
    if text.count(ZACATEK) == 0 and text.count(KONEC) == 0:
        return text, None, ""
    a, b = text.find(ZACATEK), text.find(KONEC)
    if text.count(ZACATEK) != 1 or text.count(KONEC) != 1 or b < a:
        raise Chyba(f"V CLAUDE.md nesedí značky {ZACATEK} a {KONEC} (každá má být právě jednou). Nic jsem nezměnil.")
    b += len(KONEC)
    return text[:a], text[a:b], text[b:]


def vloz(text, rod=None):
    """Text CLAUDE.md s aktuálním blokem. Bez rod zůstane označení, které v bloku už je."""
    pred, stary, za = rozdel(text)
    if not rod and stary and (m := ROD.search(stary)):
        rod = m.group(1)
    veta = f"Rodokmen v appce: `{rod}`." if rod else "Označení rodokmenu v appce najdi v `data/STAV.md`, jinak se zeptej uživatele."
    nl = "\r\n" if "\r\n" in text else "\n"
    telo = "\n\n".join([UVOD.format(rod=veta), *POZADAVKY])
    blok = f"{ZACATEK}\n{telo}\n{KONEC}".replace("\n", nl)
    if stary is not None:
        return pred + blok + za
    if text and not text.endswith("\n"):
        text += nl
    return text + (nl if text else "") + blok + nl


def stav_pokynu(slozka):
    """chybi / zastarale / aktualni; None = v projektu není CLAUDE.md nebo má rozbité značky."""
    try:
        text = cti(os.path.join(slozka, "CLAUDE.md"))
        if rozdel(text)[1] is None:
            return "chybi"
        return "aktualni" if vloz(text) == text else "zastarale"
    except (OSError, ValueError, Chyba):
        return None


def odeber(text):
    pred, stary, za = rozdel(text)
    if stary is None:
        return text
    # S blokem zmizí i prázdný řádek před ním a konec řádku za ním, které přidalo vložení.
    za = re.sub(r"\A\r?\n", "", za)
    return re.sub(r"(\r?\n)\r?\n\Z", r"\1", pred) + za


# ---------- připomínka v .claude/settings.json ----------

def nas(hook):
    return SKRIPT in json.dumps(hook)


def hook_stop():
    """Stejný tvar jako hlídač nástroje Rodokmen: Python přímo, bez shellu, a když skript chybí, nic se nestane."""
    kod = (f"import os,runpy;p=os.path.join(os.environ.get('CLAUDE_PROJECT_DIR','.'),'.claude','{SKRIPT}');"
           "os.path.isfile(p) and runpy.run_path(p,run_name='__main__')")
    return {"type": "command", "command": sys.executable, "args": ["-I", "-X", "utf8", "-c", kod], "timeout": 20}


def nastaveni(text, zapnout):
    """Text settings.json se zapnutou (True) nebo vypnutou připomínkou. Ostatní nastavení zůstane."""
    try:
        data = json.loads(text.lstrip("\ufeff")) if text.strip() else {}
        stop = data.get("hooks", {}).get("Stop", [])
        if not isinstance(stop, list):
            raise ValueError
        nove = []
        for skupina in stop:
            cizi = [h for h in skupina["hooks"] if not nas(h)]
            if len(cizi) == len(skupina["hooks"]):
                nove.append(skupina)
            elif cizi:
                nove.append({**skupina, "hooks": cizi})
    except (ValueError, AttributeError, KeyError, TypeError):
        raise Chyba(".claude/settings.json nemá tvar, kterému rozumím. Nic jsem nezměnil, oprav ho a spusť to znovu.")
    if zapnout:
        nove.append({"hooks": [hook_stop()]})
    if nove == stop:
        return text
    hooky = data.setdefault("hooks", {})
    if nove:
        hooky["Stop"] = nove
    else:
        del hooky["Stop"]
        if not hooky:
            del data["hooks"]
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


# ---------- hlavní ----------

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("slozka", help="složka výzkumu nástroje Rodokmen")
    ap.add_argument("--rod", help="označení rodokmenu z adresy appky (familysaga.eu/tree/<označení>)")
    volba = ap.add_mutually_exclusive_group()
    volba.add_argument("--hlidac-zajimavosti", action="store_true", help="zapnout i připomínku na konci práce (Claude Code)")
    volba.add_argument("--bez-hlidace", action="store_true", help="připomínku vypnout, pokyny nechat")
    volba.add_argument("--odebrat", action="store_true", help="smazat pokyny i připomínku")
    a = ap.parse_args()

    slozka = os.path.abspath(a.slozka)
    claude_md = os.path.join(slozka, "CLAUDE.md")
    sett = os.path.join(slozka, ".claude", "settings.json")
    skript = os.path.join(slozka, ".claude", SKRIPT)
    if not os.path.isfile(os.path.join(slozka, "data", "osoby.py")):
        raise Chyba(f"Ve složce {slozka} není výzkum (data/osoby.py). Nic jsem nezměnil.")
    if not os.path.isfile(claude_md) and not a.odebrat:
        # Založit ho tady nejde: nástroj Rodokmen svou šablonu vloží, jen když soubor ještě není.
        raise Chyba("V projektu chybí CLAUDE.md. Nejdřív v té složce pusť novy_projekt.py nástroje Rodokmen, ten ho založí,"
                    " a potom tohle znovu. Nic jsem nezměnil.")

    # Všechno nejdřív spočítat, teprve potom zapisovat: chyba v jednom souboru nenechá druhý napůl.
    puvodni = cti(claude_md) if os.path.isfile(claude_md) else ""
    novy = odeber(puvodni) if a.odebrat else vloz(puvodni, vyzkum.oznaceni_rodu(a.rod) if a.rod else None)
    menit_hlidac = a.hlidac_zajimavosti or a.bez_hlidace or a.odebrat
    s_puvodni = cti(sett) if os.path.isfile(sett) else ""
    s_novy = nastaveni(s_puvodni, a.hlidac_zajimavosti) if menit_hlidac else s_puvodni

    if novy != puvodni:
        zapis(claude_md, novy)
    if a.odebrat:
        print("Pokyny FamilySaga odebrány z CLAUDE.md." if novy != puvodni else "Pokyny FamilySaga v CLAUDE.md nejsou.")
    else:
        print("Pokyny FamilySaga v CLAUDE.md: " + ("zapsané." if novy != puvodni else "už tam jsou a jsou aktuální."))
    if a.hlidac_zajimavosti:
        os.makedirs(os.path.dirname(skript), exist_ok=True)
        zapis(skript, cti(os.path.join(os.path.dirname(os.path.abspath(__file__)), "hlidac_zajimavosti.py")))
    if s_novy != s_puvodni:
        zapis(sett, s_novy)
    if (a.bez_hlidace or a.odebrat) and os.path.isfile(skript):
        os.remove(skript)
    if menit_hlidac:
        print("Připomínka zajímavostí: " + ("zapnutá, platí od příštího sezení." if a.hlidac_zajimavosti else "vypnutá."))


if __name__ == "__main__":
    try:
        main()
    except Chyba as ex:
        sys.exit(str(ex))
