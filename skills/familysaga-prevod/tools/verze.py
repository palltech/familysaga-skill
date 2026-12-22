#!/usr/bin/env python3
"""Je venku novější verze tohoto skillu? Porovná soubor VERZE s vydanou verzí na GitHubu.

    python -I -X utf8 <skill>/tools/verze.py

Ptá se nejvýš jednou za 24 hodin, posílá jen obyčejný dotaz na veřejný soubor. Bez sítě nebo při chybě řekne, že to
nejde zjistit, a práci nezastaví (kód je vždy 0). Stejnou kontrolu dělá samo familysaga.py popis a zmeny.py na začátku
sezení; ozvou se, jen když novější verze je. Skill sám sebe nikdy nemění, aktualizuje ho uživatel.
"""
import json, os, re, sys, time, urllib.request

for _s in (sys.stdout, sys.stderr):
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8", errors="replace")

SKILL = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = "https://github.com/palltech/familysaga-prevod"
URL = "https://raw.githubusercontent.com/palltech/familysaga-prevod/main/.claude-plugin/plugin.json"
PAMET = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), ".cache"), "familysaga_verze.json")
DEN = 24 * 3600


def cislo(v):
    """„1.10.0“ -> (1, 10, 0), nesrozumitelná verze -> None."""
    m = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", str(v or "").strip())
    return tuple(map(int, m.groups())) if m else None


def moje():
    try:
        with open(os.path.join(SKILL, "VERZE"), encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return None


def vydana():
    """Verze na GitHubu, nebo None (nejde zjistit). Neúspěch si hodinu pamatuje, ať bez sítě nezdržuje pokaždé."""
    try:
        with open(PAMET, encoding="utf-8") as f:
            p = json.load(f)
        if 0 <= time.time() - p["cas"] < (DEN if cislo(p["verze"]) else 3600):
            return p["verze"] if cislo(p["verze"]) else None
    except (OSError, ValueError, KeyError, TypeError):
        pass
    try:
        with urllib.request.urlopen(urllib.request.Request(URL, headers={"User-Agent": "familysaga-prevod"}), timeout=5) as r:
            v = json.loads(r.read().decode("utf-8")).get("version")
    except Exception:
        v = None
    try:
        os.makedirs(os.path.dirname(PAMET), exist_ok=True)
        with open(PAMET, "w", encoding="utf-8") as f:
            json.dump({"cas": time.time(), "verze": v}, f)
    except OSError:
        pass
    return v if cislo(v) else None


def zprava(mam, nova, slozka=SKILL):
    """Text pro AI, když je venku novější verze, jinak None."""
    if not cislo(mam) or not cislo(nova) or cislo(nova) <= cislo(mam):
        return None
    if "plugins" in os.path.normpath(slozka).split(os.sep):
        jak = ("v terminálu postupně `claude plugin marketplace update familysaga-prevod` a"
               " `claude plugin update familysaga-prevod@familysaga-prevod`, potom Claude Code znovu spustit."
               " Když příkaz claude nejde, totéž je v Claude Code pod /plugin")
    else:
        jak = f"se souhlasem uživatele nahraď složku {slozka} složkou skills/familysaga-prevod z {REPO}"
    return (f"NOVÁ VERZE SKILLU: vyšla {nova}, tady je {mam}. Řekni to uživateli jednou větou a nabídni aktualizaci: {jak}."
            " Bez jeho souhlasu nic neaktualizuj, dnes jde pracovat i se starou.")


def ohlas():
    """Pro ostatní nástroje: vypíše zprávu, jen když je co. Nikdy nespadne."""
    try:
        if z := zprava(moje(), vydana()):
            print(z)
    except Exception:
        pass


if __name__ == "__main__":
    mam, nova = moje(), vydana()
    print(zprava(mam, nova) or (f"Skill {mam} je aktuální." if cislo(nova) else f"Skill {mam}; jestli je venku novější, nejde zjistit."))
