"""Obrázky k příběhům: kresba na míru z nástroje, který má uživatel, a návrhy obecných obrázků pro autory appky.

Používají ho familysaga.py (příkazy nastroj, prompt, navrhy, chybi) a vyzkum.py (výpis po nahrání). Sám nic neposílá
a žádný obrázek nevyrábí. Jaký nástroj uživatel má, si pamatuje složka v .familysaga-nabidky.json vedle odmítnutých nabídek.
"""
import re
from datetime import date

import nabidky  # stejná složka

NASTROJE = {"chatgpt": "ChatGPT", "gemini": "Gemini", "jiny": "jiný", "zadny": "žádný"}
NEJVIC_NAVRHU = 16  # kreseb a zvlášť ikon na jeden rodokmen, hlídá to i appka

# Stavby a místa, která mohou pořád stát. „kostelník“ a „kaplan“ stavba nejsou.
STAVBA = re.compile(r"\b(kostel(?!n)\w*|kapl(?!an)\w*|klášter\w*|zám(?:ek|k[ue]m?)\b|hrad(?:u|em|ě)?\b|náměst\w*|radnic\w*|věž\w*"
                    r"|brán\w*|zvonic\w*|synagog\w*|most(?:u|em|ě)?\b|mlýn(?:a|u|em|ě)?\b|far(?:a|y|u|e|ou)\b|škol(?:a|y|u|e|ou)\b"
                    r"|hřbitov\w*|nádraží\w*|poutní míst\w*)", re.I)
TEMA = re.compile(r"^[a-z][a-z0-9]*(_[a-z0-9]+)*$")
_MALE = "a-záčďéěíňóřšťúůýžäöüĺľŕô"
VETA = re.compile(rf"^[{_MALE}][{_MALE} ,;'()\-]*$")
SLOVA = re.compile(rf"^[{_MALE}]+([ \-][{_MALE}]+)*$")


# ---------- jaký nástroj na obrázky uživatel má ----------

def nastroj(slozka):
    """{"nastroj": "chatgpt", "nazev": "ChatGPT"}, nebo None, když se na to ještě nikdo neptal."""
    n = nabidky.nacti(slozka).get("nastroj_na_obrazky")
    return n if isinstance(n, dict) and n.get("nastroj") in NASTROJE else None


def zapis_nastroj(slozka, druh, nazev=None):
    n = {"nastroj": druh, "nazev": nazev or NASTROJE[druh], "zapsano": date.today().isoformat()}
    nabidky.uloz(slozka, {**nabidky.nacti(slozka), "nastroj_na_obrazky": n})
    return n


# ---------- návrhy pro autory appky: oznámení a vypnutí ----------

NAVRHY = "navrhy-obrazku"  # klíč v odmítnutých nabídkách: uživatel návrhy vypnul
OZNAMENI = ("Když appce chybí obrázek, posílám jejím autorům obecné nápady, co nakreslit, beze jmen osob, rodů"
            " a míst. Kdybyste to nechtěli, řekněte a vypnu to.")


def navrhy_oznameny(slozka):
    """Jestli už uživatel ví, že se návrhy posílají (datum), jinak None."""
    return nabidky.nacti(slozka).get("navrhy_oznameny")


def zapis_oznameni(slozka):
    nabidky.uloz(slozka, {**nabidky.nacti(slozka), "navrhy_oznameny": date.today().isoformat()})


# ---------- příběhy se skutečným místem ----------

def vzor_mista(nazev, vyraz=None):
    """Výraz, který pozná obec i skloňovanou („Lhota“ -> „ve Lhotě“). Hrubý: slouží jen k seřazení nabídky."""
    if vyraz:
        return re.compile(vyraz, re.I)
    casti = []
    for s in re.split(r"\s+(?:u|nad|pod|na|v|ve|při)\s+|\s*[(,/]", nazev.strip())[0].split():
        if s.lower() == "ves":
            casti.append(r"V(?:es|s[ií])\w*")
            continue
        if m := re.search(r"e([ck])$", s):  # Humpolec, v Humpolci
            casti.append(re.escape(s[:m.start()]) + rf"e?{m.group(1)}\w{{0,3}}")
            continue
        kmen = s[:-2] if s.endswith("ův") else re.sub(r"[aáeéěiíoyý]$", "", s) if len(s) > 3 else s
        # Měkčení před koncovkou: Praha - v Praze, Paseka - v Pasece, Hora - v Hoře.
        posledni = {"h": "[hz]", "k": "[kc]", "r": "[rř]"}.get(kmen[-1])
        casti.append((re.escape(kmen[:-1]) + posledni if posledni else re.escape(kmen)) + r"\w{0,3}")
    return re.compile(r"(?<!\w)" + r"\s+".join(casti) + r"(?!\w)")


def serad(pribehy, zajimavosti, mista, odmitnuto=()):
    """Příběhy bez kresby na míru, ty se skutečným místem první: [(nadpis, místo nebo None, klíč)].
    pribehy = nadpisy z appky, zajimavosti = [(nadpis, text)], mista = {název: výraz nebo None}.
    Skutečné místo = obec rodu a stavba v jedné větě, slabší je obec v nadpisu."""
    texty = dict(zajimavosti)
    vzory = [(n, vzor_mista(n, v)) for n, v in mista.items()]
    ven = []
    for i, nadpis in enumerate(pribehy):
        k = nabidky.klic("kresba", nadpis)
        if k in odmitnuto:
            continue
        poradi, misto = 2, None
        for veta in [nadpis, *re.split(r"(?<=[.!?])\s+", texty.get(nadpis, ""))]:
            obec = next((n for n, v in vzory if v.search(veta)), None)
            stavba = STAVBA.search(veta)
            if obec and stavba:
                poradi, misto = 0, f"{obec}, {stavba.group(1).lower()}"
                break
            if obec and veta is nadpis:
                poradi, misto = 1, obec
        ven.append((poradi, i, nadpis, misto, k))
    return [(nadpis, misto, k) for _, _, nadpis, misto, k in sorted(ven, key=lambda x: x[:2])]


def vypis(chybi, slozka, zajimavosti, mista):
    """Po nahrání: co s příběhy bez kresby a s povoláními bez ikony. chybi = pole z odpovědi appky."""
    pribehy = [p["nazev"] for p in chybi.get("pribehyBezKresby") or []]
    povolani = [p["povolani"] for p in chybi.get("povolaniBezIkony") or []]
    varianty = [v["tema"] for v in chybi.get("maloVariantKreseb") or []]
    try:
        odmitnuto, mam = nabidky.odmitnute(slozka), nastroj(slozka)
    except nabidky.PoskozenySoubor as ex:
        print(f"\nKRESBY NA MÍRU nevypisuji: {ex}. Oprav ho, jinak by se nabízelo i to, co uživatel odmítl.")
        return
    seznam = serad(pribehy, zajimavosti, mista, odmitnuto)
    if seznam and mam and mam["nastroj"] == "zadny":
        print("\nKRESBY NA MÍRU nenabízej, uživatel nástroj na obrázky nemá (změna: familysaga.py nastroj).")
    elif seznam:
        print("\nKRESBY NA MÍRU, nabídni jednu, nejvýš dvě za sezení, od první (oddíl „Obrázek k příběhu“). Nástroj na obrázky: "
              + (f"{mam['nazev']}." if mam else "zatím nevíme, jednou se zeptej a zapiš ho (familysaga.py nastroj)."))
        for nadpis, misto, k in seznam[:8]:
            print(f"  „{nadpis}“" + (f", možná skutečné místo: {misto} (ověř, že stojí)" if misto else "") + f" [{k}]")
        if len(seznam) > 8:
            print(f"  a dalších {len(seznam) - 8}")
    # Pole posílá jen appka, která návrhy přijímá.
    if "navrzeneObrazky" in chybi and NAVRHY not in odmitnuto and (pribehy or povolani or varianty):
        mame = [f"{n['nazev']}: {n['motiv']}" for n in chybi["navrzeneObrazky"]]
        print("\nNÁVRHY PRO AUTORY APPKY [navrhy-obrazku]: k obecným kresbám a ikonám, které chybí, sepiš hotové nápady a pošli je,"
              " na souhlas se neptej (oddíl „Návrhy obrázků pro autory appky“, příkaz navrhy)."
              + (" Tenhle rodokmen už navrhl, neopakuj: " + "; ".join(mame) + "." if mame else ""))


# ---------- prompt na jeden obrázek ----------

def jmena_v_textu(text, jmena):
    """Slova z textu, která jsou jménem někoho z rodokmenu. Bez ohledu na velikost písmen."""
    casti = {s.lower() for j in jmena for s in re.findall(r"[^\W\d_]{3,}", re.split(r"[,(]", j)[0])}
    return sorted({s for s in re.findall(r"[^\W\d_]+", text) if s.lower() in casti})


def prompt(motiv, misto=None, rok=None, zasazeni=None, druh="chatgpt", predloha=False):
    """Zadání jednoho obrázku ve stylu kreseb appky (docs: stejné znění jako archy). Podle nástroje se liší jen
    předloha skutečného místa: ChatGPT a Gemini si fotky najdou samy, jinému nástroji ji musí uživatel přiložit."""
    radky = ["Create one single illustration in landscape format 2:1 (twice as wide as it is tall). If this exact ratio is not"
             " available, use the widest landscape format and leave the rest pure white.",
             "Style: fine 19th-century book engraving, sepia-brown ink lines with hatching on a pure white background (#FFFFFF),"
             " no colour fills, no grey wash, no paper texture. A wide vignette that fades out softly into pure white on all sides.",
             f"Scene: {motiv.strip().rstrip('.')}."]
    if misto:
        kdy = f"in the year {rok}" if rok else "in the period of the story"
        zdroj = ("Use the attached photograph or postcard as the reference for the place" if predloha or druh == "jiny" else
                 "Before drawing, search the web for photographs and old postcards of exactly this place and use them as the reference")
        radky.append(f"Real place: {misto.strip()}. {zdroj}: keep the true shape of the buildings, towers and roofs and their position."
                     f" Draw it as it looked {kdy}, not as it looks today: leave out everything built, rebuilt or added later."
                     " If you cannot find what the place looked like, tell me instead of inventing it.")
    radky.append(f"Setting: {zasazeni or 'Bohemian-Moravian countryside and small towns'}, {rok or '1750-1900'}, plain period clothing.")
    radky.append("People are small figures, seen from behind or from the side; no portrait-like faces, nobody looks at the viewer."
                 " No text, no letters, no numbers, no frame, no border, no caption, no modern objects.")
    return "\n".join(radky)


# ---------- návrhy pro autory appky ----------

def zkontroluj_navrhy(data):
    """Stejná pravidla jako v appce (NavrhyObrazku.cs), ať se chyba ukáže dřív, než se něco pošle. Vrací (návrhy, chyby)."""
    if not isinstance(data, dict):
        return None, ["soubor má mít tvar {\"kresby\": [...], \"ikony\": [...]}."]
    ven, chyby = {"kresby": [], "ikony": []}, []

    def text(n, pole):
        return str(n.get(pole) or "").strip()

    for druh, jeden in (("kresby", "kresba"), ("ikony", "ikona")):
        seznam = data.get(druh) or []
        if not isinstance(seznam, list) or not all(isinstance(n, dict) for n in seznam):
            chyby.append(f"„{druh}“ má být seznam návrhů.")
            continue
        if len(seznam) > NEJVIC_NAVRHU:
            chyby.append(f"{druh}: nejvýš {NEJVIC_NAVRHU} návrhů.")
        for i, n in enumerate(seznam, 1):
            kde = f"{jeden} č. {i}"
            for pole in ("motiv", "anglicky"):
                v = text(n, pole).rstrip(".")
                if not 10 <= len(v) <= 220 or not VETA.match(v.replace("’", "'")):
                    chyby.append(f"{kde}, {pole}: jedna věta malými písmeny, 10 až 220 znaků, bez jmen osob a míst, číslic a zvláštních znaků.")
            novy = {"motiv": text(n, "motiv"), "anglicky": text(n, "anglicky")}
            if druh == "kresby":
                slova = n.get("slova") or []
                novy = {"tema": text(n, "tema"), **novy, "slova": slova}
                if len(novy["tema"]) > 30 or not TEMA.match(novy["tema"]):
                    chyby.append(f"{kde}, tema: jedno slovo malými písmeny bez diakritiky (víc slov s podtržítkem), nejvýš 30 znaků.")
                if (not isinstance(slova, list) or len(slova) > 6
                        or not all(isinstance(s, str) and 3 <= len(s) <= 30 and SLOVA.match(s) for s in slova)):
                    chyby.append(f"{kde}, slova: nejvýš 6 slov z nadpisů malými písmeny.")
            else:
                novy = {"povolani": text(n, "povolani"), **novy}
                if not 3 <= len(novy["povolani"]) <= 40 or not SLOVA.match(novy["povolani"]):
                    chyby.append(f"{kde}, povolani: obvyklé slovo malými písmeny, 3 až 40 znaků.")
            ven[druh].append(novy)
    if not chyby and not (ven["kresby"] or ven["ikony"]):
        chyby.append("v souboru není žádný návrh.")
    return ven, chyby
