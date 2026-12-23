#!/usr/bin/env python3
"""Připomínka pro AI při bádání (hook Stop v Claude Code): přibyl deník výzkumu, ale žádný podnět na zajímavost.

Do projektu výzkumu ho zkopíruje a zapojí nastav_projekt.py --hlidac-zajimavosti (tam jako
.claude/familysaga_hlidac.py). Porovnává soubory s posledním commitem: když v data/research_log.md přibyly řádky
a data/podnety.md i data/zajimavosti.md jsou beze změny, jednou za sezení AI připomene, ať nabídne kandidáty. Nic nezapisuje do výzkumu,
nic neposílá a při jakékoli chybě mlčí. Bez gitu nedělá nic.
"""
import hashlib, json, os, subprocess, sys, tempfile

PRIPOMINKA = ("Od posledního uložení přibyl deník výzkumu (data/research_log.md), ale žádný podnět pro FamilySaga (data/podnety.md)."
              " Projdi, co se v tomhle sezení našlo, a nabídni uživateli podněty na zajímavosti"
              " (každý jednou větou, zapisuje se jen to, co schválí). Když nic zajímavého nebylo, řekni to a skonči.")


def pribylo(projekt, soubor):
    """Kolik řádků v souboru přibylo a ubylo od posledního commitu; None = nejde zjistit."""
    def git(*args):
        return subprocess.run(["git", "-C", projekt, *args], capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=8)
    r = git("diff", "--numstat", "HEAD", "--", soubor)
    if r.returncode != 0:
        return None
    if r.stdout.strip():
        plus, minus = r.stdout.split()[:2]
        return (int(plus), int(minus)) if plus.isdigit() and minus.isdigit() else None
    novy = git("ls-files", "--others", "--exclude-standard", "--", soubor)
    return (1, 0) if novy.returncode == 0 and novy.stdout.strip() else (0, 0)


def main():
    vstup = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    sezeni = str(vstup.get("session_id") or "")
    if vstup.get("stop_hook_active") or not sezeni:
        return
    projekt = os.environ.get("CLAUDE_PROJECT_DIR") or vstup.get("cwd") or "."
    denik = pribylo(projekt, "data/research_log.md")
    if not denik or not denik[0] or any(pribylo(projekt, f"data/{s}.md") != (0, 0) for s in ("podnety", "zajimavosti")):
        return
    # Značka „v tomhle sezení už připomenuto“. Vznikne dřív než připomínka: když ji nejde zapsat, radši mlčet.
    otisk = hashlib.sha256((os.path.abspath(projekt) + "\n" + sezeni).encode("utf-8")).hexdigest()[:24]
    try:
        with open(os.path.join(tempfile.gettempdir(), f"familysaga-hlidac-{otisk}"), "x"):
            pass
    except OSError:
        return
    sys.stdout.buffer.write(json.dumps({"decision": "block", "reason": PRIPOMINKA}, ensure_ascii=False).encode("utf-8"))


if __name__ == "__main__":
    try:
        main()
    except Exception:  # připomínka nikdy nesmí rozbít práci
        pass
