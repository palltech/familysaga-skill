#!/usr/bin/env python3
"""Co se změnilo v appce a má to převzít výzkum (opačný směr k vyzkum.py). V appce nic nemění, jen čte.

Použití (ze složky výzkumu):
    python -I -X utf8 <skill>/tools/zmeny.py . --rod novakovi
    python -I -X utf8 <skill>/tools/zmeny.py . --rod novakovi --prevzato 2026-12-09T18:17:00+00:00

Obrázky, které rodina k zápisům, dokladům, zajímavostem a příběhu přidala, i fotky lidí přidané v appce, uloží do vyrezy/ (co tam už je, nepřepíše).

Vypíše změny, které správce v appce udělal nebo přijal od minulého převzetí: úpravy a nové osoby z appky, vrácení,
jiné verze údajů a hodnoty z výzkumu, které správce při střetu nepřijal (appka si nechala svou). U každé změny je,
kam patří ve výzkumu (data/osoby.py, zaznamy.json, prepisy.json), přesná hodnota a jestli ji výzkum už má.
U zajímavosti a příběhu rodu vypíše celý dnešní oddíl do zajimavosti.md, nebo celý soubor pribeh.md. U místa, stavby, knihy,
rodu a popisu rodokmenu celý dnešní záznam (mista.json, stavby.json, svazky.json, LINES v osoby.py, web.json).

Změny se zapracují do výzkumu, výzkum se uloží (commit, když je v gitu) a převzetí se potvrdí: --prevzato s časem,
který vypsal první běh. Čas se uloží do data/appka.json a příště se vypíše jen to, co přibylo po něm.

Hodnoty přebírat PŘESNĚ (stejný text i pořadí faktů): co se liší, appka při příštím nahrání bere jako novou
změnu z výzkumu, a když ji mezitím někdo v appce upravil, jako střet.

--rod je označení rodokmenu z adresy appky (familysaga.eu/tree/<označení>). Adresa appky a klíč jako u nahrávání:
FAMILYSAGA_URL a FAMILYSAGA_KLIC, jinak soubor ~/.familysaga.json. Číst změny smí jen správce rodokmenu.
"""
import argparse
import datetime
import json
import os
import re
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
          "sourozenci": "sib", "zapisy": "r", "fotky": "fotky", "vzpominky": "vzpominky", "kekule": "číslo v P", "vztah": "k"}
POLE_SIDE = dict(POLE_P, vazby="vazby", poznamka="t", kekule="(v P pod tímto číslem)")
POLE_ZAPISU = {"original": "prepisy.json[klíč].orig", "preklad": "prepisy.json[klíč].cs",
               **{p: f"zaznamy.json, {p}" for p in ("nazev", "popis", "druh", "datum", "shrnuti", "svazek", "snimek", "odkaz")},
               "obrazek": "zaznamy.json, soubor (jméno souboru ve vyrezy/)"}
# Rodinný doklad je v dokumenty.json. Údaje zvlášť drží jen záznam s klíčem nazev (jinak se název a podtitul dělí z popis).
POLE_DOKLADU = dict({p: f"dokumenty.json, {p}" for p in ("nazev", "datum", "shrnuti", "svazek", "snimek", "odkaz")},
                    popis="dokumenty.json, podtitul", obrazek="dokumenty.json, soubor (jméno souboru ve vyrezy/)", original=POLE_ZAPISU["original"], preklad=POLE_ZAPISU["preklad"],
                    druh="druh D = dokumenty.json, ostatní zaznamy.json")


class Nejde(Exception):
    """Změny se nepodařilo zjistit (text pro uživatele)."""


# ---------- hodnoty appky -> hodnoty výzkumu ----------

def fotky_pro_vyzkum(fotky, cesty=None):
    """Fotky osoby z appky -> pole fotky v data/osoby.py. Přidané v appce jsou ve vyrezy/ (stahni_obrazky)."""
    ven = []
    for f in fotky or []:
        f = {k.lower(): v for k, v in f.items()}
        s = f["soubor"]
        cesta = (cesty or {}).get(s) or (f"vyrezy/{s}" if s.startswith("app-") else f"fotky/{s}")
        ven.append(_bez_prazdnych({"soubor": cesta, "popis": f.get("popis"), "rok": f.get("rok")}))
    return ven


def fotky_v_appce(fotky):
    """Fotky z výzkumu nebo z fotky_pro_vyzkum() k porovnání: jméno v appce, popisek, rok."""
    return [(imp.jmeno_v_baliku(s), p, r) for s, p, r in map(imp.fotka, fotky or [])]


def hodnota_pro_vyzkum(pole, json_text, cesty=None):
    """JSON hodnota z appky -> hodnota, jak se píše ve výzkumu. cesty = kde výzkum obrázky má (cesty_obrazku)."""
    if json_text is None:
        return None
    h = json.loads(json_text)
    if pole == "stav":
        return STAVY.get(h, h)
    if pole == "pohlavi":
        return POHLAVI.get(h, h)
    if pole == "fotky":
        return fotky_pro_vyzkum(h, cesty)
    if pole == "vazby":
        return vazby_pro_vyzkum(h)
    if pole == "vzpominky":
        return vzpominky_pro_vyzkum(h)
    return h


def vzpominky_pro_vyzkum(vzpominky):
    """Vzpomínky z appky -> pole vzpominky v data/osoby.py: [{text, kdo, kdy}]."""
    return [_bez_prazdnych(dict(zip(("text", "kdo", "kdy"), imp.vzpominka({k.lower(): x for k, x in v.items()})))) for v in vzpominky or []]


def vazby_pro_vyzkum(vazby):
    """Příbuzenství z appky -> pole vazby v SIDE: [(druh, id osoby)]."""
    return [(v["druh"], v["osoba"]) for v in ({k.lower(): x for k, x in v.items()} for v in vazby or [])]


def osoba_pro_vyzkum(cela, cesty=None):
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
    if o.get("fotky"):
        vysledek["fotky"] = fotky_pro_vyzkum(o["fotky"], cesty)
    if o.get("vzpominky"):
        vysledek["vzpominky"] = vzpominky_pro_vyzkum(o["vzpominky"])
    if o.get("vazby"):
        vysledek["vazby"] = vazby_pro_vyzkum(o["vazby"])
    return o, vysledek


def zapis_pro_vyzkum(klic, cely, predci):
    """Celý zápis z appky (JSON všech polí) -> (soubor výzkumu, záznam do něj, přepis do prepisy.json)."""
    z = json.loads(cely)
    prepis = {k: v for k, v in (("orig", z.get("original")), ("cs", z.get("preklad"))) if v}
    spolecne = {"datum": z.get("datum"), "shrnuti": z.get("shrnuti"), "svazek": z.get("svazek"), "snimek": z.get("snimek"),
                "odkaz": z.get("odkaz"), "soubor": z.get("obrazek")}
    if z.get("druh") == "D":
        d = {"img": klic, "popis": ", ".join(x for x in (z.get("nazev"), z.get("popis")) if x), "osoby": predci,
             "nazev": z.get("nazev"), "podtitul": z.get("popis"), **spolecne}
        soubor = "dokumenty.json"
    else:
        d = {"klic": klic, "druh": z.get("druh") or "J", "nazev": z.get("nazev"), "popis": z.get("popis"), **spolecne}
        soubor = "zaznamy.json"
    return soubor, {k: v for k, v in d.items() if v not in (None, "")}, prepis


def kde_ve_vyzkumu(cil, klic, osoby, doklady=(), nazvy=()):
    if cil in ZAZNAMY:
        nazev = (nazvy or {}).get((cil, klic), klic)
        return {"rodokmen": "popis rodokmenu (data/web.json, popis)", "linie": f"rod „{nazev}“ (data/osoby.py, LINES[{klic}])",
                "misto": f"místo „{nazev}“ (data/mista.json)", "stavba": f"stavba „{nazev}“ (data/stavby.json)"
                }.get(cil, f"matriční kniha „{klic}“ (data/svazky.json)")
    if cil == "pribeh":
        return "příběh rodu (data/pribeh.md)"
    if cil == "zajimavost":
        return f"zajímavost „{nazvy.get(klic, klic) if nazvy else klic}“ (data/zajimavosti.md)"
    if cil == "zapis" and klic in doklady:
        return f"doklad „{klic}“ (data/dokumenty.json, přepis a překlad v prepisy.json)"
    if cil == "zapis":
        return f"zápis „{klic}“ (data/zaznamy.json, přepis a překlad v prepisy.json)"
    o = osoby.get(klic)
    if o is None and "-sib-" in klic:
        # Sourozenec zapsaný ve výzkumu jen textem (sib): appka z něj při nahrání udělala osobu.
        u = osoby.get(klic.split("-sib-")[0])
        return (f"osoba {klic} (ve výzkumu jen jménem v sib" + (f" u {u['jmeno']}, P[{u['kekule']}]" if u and u.get("kekule") is not None else "")
                + f": založit v SIDE s id=\"{klic}\" a vazby, řádek ze sib smazat)")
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
    pozadavek = urllib.request.Request(adresa, headers={"Authorization": f"Bearer {klic}", "User-Agent": "familysaga"})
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


def stahni_obrazky(url, klic, projekt, obrazky):
    """Obrázky přidané v appce do vyrezy/. Vrací (uložené, nestažené); co už ve složce je, nechá být."""
    ulozene, nestazene = [], []
    for jmeno in dict.fromkeys(o.get("soubor") or "" for o in obrazky):
        # Jméno souboru přišlo ze sítě: jen přesně to, co appka přiděluje, nikdy cesta.
        if not re.fullmatch(r"app-[0-9a-f]+\.(jpg|png|webp)", jmeno):
            nestazene.append(jmeno)
            continue
        cil = os.path.join(projekt, "vyrezy", jmeno)
        if os.path.exists(cil):
            continue
        adresa = next(o["url"] for o in obrazky if o.get("soubor") == jmeno)
        pozadavek = urllib.request.Request(f"{url}/{adresa}", headers={"Authorization": f"Bearer {klic}", "User-Agent": "familysaga"})
        try:
            with urllib.request.urlopen(pozadavek, timeout=120) as odpoved:
                data = odpoved.read()
        except (urllib.error.URLError, OSError) as ex:
            nestazene.append(f"{jmeno} ({ex})")
            continue
        os.makedirs(os.path.dirname(cil), exist_ok=True)
        with open(cil, "wb") as f:
            f.write(data)
        ulozene.append(jmeno)
    return ulozene, nestazene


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


def zapisy_vyzkumu(stav, projekt=None):
    """Údaje zápisů a dokladů pod názvy, jaké má appka (tak, jak je vyzkum.py nahraje)."""
    stav = {"zaznamy": None, "dokumenty": None, "prepisy": None, "zvyrazneni": None, **stav}
    vysledek = {k: dict(original=p.get("orig"), preklad=p.get("cs")) for k, p in (stav["prepisy"] or {}).items()}
    vysledek |= {k: dict(z, nazev=z.get("nazev") or k, druh=z.get("druh", "J")) for k, z in imp.zapisy(stav).items()}
    for k, d in imp.dokumenty(stav).items():
        if "nazev" in d:
            vysledek[k] = dict(d, druh="D", nazev=d["nazev"] or k, popis=d.get("podtitul"))
        else:
            nazev, zbytek = imp.nazev_dokladu(d.get("popis", "") or k)
            vysledek[k] = dict(druh="D", nazev=nazev, popis=zbytek, shrnuti=d["preklad"], original=d["original"], preklad=None,
                               soubor=d.get("soubor"))
    # Obrázek je soubor ve vyrezy/: jmenovaný (soubor), jinak <klíč>.jpg. Bez složky výzkumu se bere jen jméno.
    for k, z in vysledek.items():
        jmeno = z.get("soubor") or f"{k}.jpg"
        z["obrazek"] = jmeno if projekt is None or os.path.exists(os.path.join(projekt, "vyrezy", jmeno)) else None
    return vysledek


def odkazy_osob(stav, osoby):
    """id osoby -> zápisy a doklady v pořadí, v jakém je vyzkum.py nahraje."""
    doklady = {}
    for klic, d in imp.dokumenty({"dokumenty": None, "prepisy": None, **stav}).items():
        for k in d.get("osoby") or []:
            doklady.setdefault(k, []).append(klic)
    return {i: imp.odkazy(o, doklady) for i, o in osoby.items()}


def uz_ve_vyzkumu(z, osoby, zapisy, odkazy, svazky):
    """Má výzkum to, co v appce po změně platí? True/False, None = nejde porovnat."""
    pole, plati = z["pole"], platna(z)
    if z["cil"] == "osoba":
        o = osoby.get(z["klicCile"])
        if pole == "*":
            return (o is None) == (plati is None)
        if o is None:
            return False
        if pole == "fotky":
            return fotky_v_appce(o.get("fotky")) == fotky_v_appce(hodnota_pro_vyzkum(pole, plati))
        if pole == "vzpominky":
            return vzpominky_pro_vyzkum(o.get("vzpominky")) == hodnota_pro_vyzkum(pole, plati)
        if pole not in ("jmeno", "roky", "stav", "pohlavi", "fakta", "sourozenci", "poznamka", "kekule", "vztah", "vazby", "zapisy"):
            return None
        ma = odkazy.get(z["klicCile"]) if pole == "zapisy" else o.get(pole)
    elif pole == "*":
        # Záznam v prepisy.json bez zápisu nestačí: druh má jen skutečný zápis nebo doklad.
        return ("druh" in (zapisy.get(z["klicCile"]) or {})) == (plati is not None)
    elif pole in POLE_ZAPISU:
        ma = (zapisy.get(z["klicCile"]) or {}).get(pole)
        h = hodnota_pro_vyzkum(pole, plati)
        if pole == "svazek" and h and h not in svazky:
            return False  # odkaz na knihu, kterou výzkum nemá v svazky.json
        if pole == "snimek":
            return str(ma or "") == str(h or "")
    else:
        return None
    return (ma or None) == (hodnota_pro_vyzkum(pole, plati) or None)


def misto_obsazene(z, osoby):
    """Nová osoba z appky na místě ve stromu, kde má výzkum někoho jiného: vrátí toho druhého."""
    if z["cil"] != "osoba" or z["pole"] != "*" or not platna(z) or z["klicCile"] in osoby:
        return None
    n = json.loads(platna(z)).get("kekule")
    return next((o for o in osoby.values() if n is not None and o.get("kekule") == n), None)


# ---------- zajímavosti a příběh rodu: porovnává se celý dnešní text, ne jednotlivé údaje ----------

TEXTY = ("zajimavost", "pribeh")
# Místa, stavby, knihy, rody a popis: také celý dnešní záznam. cil -> seznam v odpovědi appky, údaj s klíčem.
ZAZNAMY = {"misto": ("mista", "klic"), "stavba": ("stavby", "klic"), "svazek": ("svazky", "id"), "linie": ("linie", "kekule"),
           "rodokmen": (None, None)}
CELE = TEXTY + tuple(ZAZNAMY)


def _bez_prazdnych(d):
    return {k: v for k, v in d.items() if v not in (None, "")}


def _text(t):
    return " ".join(str(t or "").split())


def zaznam_pro_vyzkum(cil, z):
    """Záznam z appky -> (označení ve výzkumu, hodnota tak, jak se tam píše)."""
    if cil == "misto":
        return z["nazev"], _bez_prazdnych({"lat": z["lat"], "lon": z["lon"], "re": z.get("vzor")})
    if cil == "stavba":
        return z["nazev"], _bez_prazdnych({"druh": z["druh"], "lat": z.get("lat"), "lon": z.get("lon"), "re": z.get("vzor"), "popis": z.get("popis")})
    if cil == "svazek":
        return z["id"], _bez_prazdnych({"archiv": z.get("archiv"), "svazek": z.get("nazev"), "popis": z.get("popis"), "url": z.get("url")})
    return z["kekule"], (z["nazev"], z.get("popis") or "")


def dnesni_zaznam(cil, klic, appka):
    seznam, id_ = ZAZNAMY[cil]
    return next((z for z in appka.get(seznam) or [] if str(z[id_]) == klic), None)


def zaznamy_vyzkumu(cil, stav):
    """Tytéž záznamy ve výzkumu ve tvaru zaznam_pro_vyzkum (texty bez zalomení, údaje navíc se vynechají)."""
    if cil == "linie":
        return {int(k): (_text(v[0]), _text(v[1]) if len(v) > 1 else "") for k, v in (stav.get("LINES") or {}).items()}
    udaje = {"misto": ("lat", "lon", "re"), "stavba": ("druh", "lat", "lon", "re", "popis"), "svazek": ("archiv", "svazek", "popis", "url")}[cil]
    ven = {}
    for k, v in (stav.get({"misto": "mista", "stavba": "stavby", "svazek": "svazky"}[cil]) or {}).items():
        if cil == "misto" and not ("lat" in v and "lon" in v):
            continue  # bez polohy se nenahrává
        v = dict(v, druh=v.get("druh") or "jine") if cil == "stavba" else v
        ven[k] = _rovnat(_bez_prazdnych({u: v.get(u) for u in udaje}))
    return ven


def _rovnat(d):
    return {k: _text(v) if isinstance(v, str) and k != "re" else v for k, v in d.items()}


def zaznam_ve_vyzkumu(cil, klic, zmeny, stav, appka):
    """Má výzkum místo, stavbu, knihu, rod nebo popis tak, jak dnes platí v appce?"""
    if cil == "rodokmen":
        return _text((stav.get("web") or {}).get("popis")) == _text((appka.get("popis") or {}).get("text"))
    ve_vyzkumu, dnes = zaznamy_vyzkumu(cil, stav), dnesni_zaznam(cil, klic, appka)
    if cil in ("misto", "stavba") and any(n in ve_vyzkumu for n in stare_nazvy(cil, klic, zmeny, appka)):
        return False
    if dnes is None:
        return cil in ("misto", "stavba") or (int(klic) if cil == "linie" else klic) not in ve_vyzkumu
    kde, hodnota = zaznam_pro_vyzkum(cil, dnes)
    hodnota = tuple(map(_text, hodnota)) if cil == "linie" else _rovnat(hodnota)
    return ve_vyzkumu.get(kde) == hodnota


def stare_nazvy(cil, klic, zmeny, appka):
    """Názvy, které místo nebo stavba měly dřív a dnes je v appce nemá nikdo: ve výzkumu nesmí zůstat, vrátily by se."""
    dnesni = {z["nazev"] for z in appka.get(ZAZNAMY[cil][0]) or []}
    return [n for n in nazvy_zaznamu(cil, klic, zmeny) if n not in dnesni]


def vypis_zaznam(cil, klic, zmeny, appka):
    """Dnešní záznam celý, ať se dá vložit do výzkumu beze změny."""
    if cil == "rodokmen":
        popis = (appka.get("popis") or {}).get("text")
        print(f"  v appce platí: {json.dumps(popis, ensure_ascii=False)}" if popis else "  v appce je prázdný: z data/web.json popis odebrat")
        return
    dnes = dnesni_zaznam(cil, klic, appka)
    stare = stare_nazvy(cil, klic, zmeny, appka) if cil in ("misto", "stavba") else []
    if dnes is None:
        print("  v appce už není: z výzkumu odebrat" + (f" ({', '.join(f'„{n}“' for n in stare)})" if stare else "") + ", jestli tam je")
        return
    if stare:
        print(f"  přejmenované, dřív {', '.join(f'„{n}“' for n in stare)}: ten záznam nahradit, ne přidat další")
    kde, hodnota = zaznam_pro_vyzkum(cil, dnes)
    print("  celý záznam, jak platí v appce (vložit přesně): "
          + (f"{kde}: {hodnota!r}," if cil == "linie" else json.dumps({kde: hodnota}, ensure_ascii=False)))


def cesty_obrazku(stav):
    """Jméno obrázku v appce -> cesta, pod jakou ho výzkum už používá."""
    hodnoty = [z[3] for z in imp.zajimavosti(stav.get("zajimavosti"))]
    if p := imp.pribeh(stav.get("pribeh")):
        hodnoty += [h for _, h in p["obrazky"]]
    hodnoty += [imp.fotka(f)[0] for _, fotky in imp.lide_s_fotkami(stav).values() for f in fotky]
    return {imp.jmeno_v_baliku(h): h for h in hodnoty if imp.hodnota_obrazku(h)[0] == "soubor"}


def obrazek_pro_vyzkum(h, cesty):
    """Hodnota obrázku z appky -> co se píše za *Obrázek:*. Přidaný v appce je ve vyrezy/ (stahni_obrazky)."""
    if not h or h == "zadny" or "." not in h:
        return "žádný" if h == "zadny" else h
    return cesty.get(h) or (f"vyrezy/{h}" if h.startswith("app-") else f"obrazky/{h}")


def obrazek_v_appce(h):
    """Hodnota z výzkumu -> hodnota, pod jakou ji má appka."""
    druh, hodnota = imp.hodnota_obrazku(h)
    return imp.jmeno_v_baliku(hodnota) if druh == "soubor" else hodnota


def oddil_zajimavosti(z, cesty=None):
    """Zajímavost z appky -> celý oddíl do data/zajimavosti.md."""
    obrazek = obrazek_pro_vyzkum(z.get("obrazek"), cesty or {})
    return (f"## {z['nazev']}\n\n{z['text']}\n" + (f"\n*Obrázek:* {obrazek}\n" if obrazek else "")
            + (f"\n*Podklady:* {z['podklady']}\n" if z.get("podklady") else ""))


def soubor_pribehu(p, cesty=None):
    """Příběh rodu z appky -> celý soubor data/pribeh.md."""
    r = imp.rozloz_pribeh(p["text"])
    hodnoty = [obrazek_pro_vyzkum(h, cesty or {}) for _, h in r["obrazky"]]
    uvodni = hodnoty[0] if r["banner"] else None
    text = imp.sloz_pribeh(r["radky"], [None] + hodnoty[1:] if r["banner"] else hodnoty)
    return (f"---\ntitle: {p['nazev']}\n" + (f"lead: {p['uvod']}\n" if p.get("uvod") else "")
            + (f"obrazek: {uvodni}\n" if uvodni else "") + f"---\n\n{text}\n")


def _zajimavosti(text):
    return [(n, t, p, obrazek_v_appce(o)) for n, t, p, o in imp.zajimavosti(text)]


def _pribeh(text):
    p = imp.pribeh(text)
    return p and (p["nazev"], p["uvod"], imp.sloz_pribeh(p["radky"], [obrazek_v_appce(h) for _, h in p["obrazky"]]))


def nazvy_zajimavosti(klic, zmeny):
    return nazvy_zaznamu("zajimavost", klic, zmeny)


def nazvy_zaznamu(cil, klic, zmeny):
    """Všechny názvy, které záznam podle změn měl nebo má: pod některým z nich ho má výzkum."""
    nazvy = []
    for z in zmeny:
        if (z["cil"], z["klicCile"]) == (cil, klic) and z["pole"] in ("*", "nazev"):
            for h in (z.get("puvodni"), z.get("nova")):
                h = json.loads(h) if h else None
                nazvy.append(h.get("nazev") if isinstance(h, dict) else h)
    return list(dict.fromkeys(n for n in nazvy if n))


def text_ve_vyzkumu(cil, klic, zmeny, stav, appka):
    """Má výzkum zajímavost, příběh nebo jiný celý záznam tak, jak dnes platí v appce? appka = její odpověď."""
    if cil in ZAZNAMY:
        return zaznam_ve_vyzkumu(cil, klic, zmeny, stav, appka)
    if cil == "pribeh":
        p = appka.get("pribeh")
        return _pribeh(stav.get("pribeh")) == (_pribeh(soubor_pribehu(p)) if p else None)
    ve_vyzkumu = _zajimavosti(stav.get("zajimavosti"))
    dnes = {z["klic"]: z for z in appka.get("zajimavosti") or []}
    # Starý název nesmí ve výzkumu zůstat, jinak by se při nahrání vrátil jako další zajímavost.
    stare = set(nazvy_zajimavosti(klic, zmeny)) - {z["nazev"] for z in dnes.values()}
    if any(n in stare for n, *_ in ve_vyzkumu):
        return False
    return klic not in dnes or _zajimavosti(oddil_zajimavosti(dnes[klic]))[0] in ve_vyzkumu


def chybi_ve_vyzkumu(zmeny, stav, projekt=None, appka=None):
    """Změny, které výzkum ještě nemá: u každého údaje rozhoduje jen ta poslední. Vrací (změny, obsazená místa).
    appka = celá odpověď appky, texty, místa, knihy a rody se porovnávají s dnešním stavem v ní."""
    texty = [z for z in zmeny if z["cil"] in CELE]
    maji = {(c, k): text_ve_vyzkumu(c, k, texty, stav, appka or {}) for c, k in {(z["cil"], z["klicCile"]) for z in texty}}
    chybi_texty = [z for z in {(z["cil"], z["klicCile"], z["pole"]): z for z in texty}.values() if not maji[z["cil"], z["klicCile"]]]
    zmeny = [z for z in zmeny if z["cil"] not in CELE]
    osoby, zapisy, svazky = imp.osoby(stav), zapisy_vyzkumu(stav, projekt), stav.get("svazky") or {}
    odkazy = odkazy_osob(stav, osoby)
    posledni = {(z["cil"], z["klicCile"], z["pole"]): z for z in zmeny}
    # Osoba nebo zápis, který v appce už není a ve výzkumu taky ne: starší úpravy jeho údajů nic neznamenají.
    zna = {("osoba", k) for k in osoby} | {("zapis", k) for k, z in zapisy.items() if "druh" in z}
    pryc = {(c, k) for (c, k, p), z in posledni.items() if p == "*" and platna(z) is None and (c, k) not in zna}
    zbyva = [z for (c, k, _), z in posledni.items() if (c, k) not in pryc and not uz_ve_vyzkumu(z, osoby, zapisy, odkazy, svazky)]
    return zbyva + chybi_texty, [(z, o) for z in zbyva if (o := misto_obsazene(z, osoby))]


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
        return {"osoba": "nová osoba přidaná v appce", "zajimavost": "nová zajímavost napsaná v appce",
                "pribeh": "příběh rodu napsaný v appce", "misto": "nové místo přidané v appce", "stavba": "nová stavba přidaná v appce",
                "svazek": "nová matriční kniha přidaná v appce", "linie": "popis rodu napsaný v appce"}.get(z["cil"], "nový zápis nebo doklad přidaný v appce")
    if z["pole"] == "*" and z.get("nova") is None:
        return "odebráno v appce"
    if z["cil"] in ZAZNAMY:
        udaj = {"nazev": "název", "url": "odkaz", "vzor": "výraz pro hledání"}.get(z["pole"], z["pole"])
        return f"úprava v appce: {udaj}"
    if z["cil"] in TEXTY:
        udaj = {"nazev": "název", "podklady": "podklady", "obrazek": "obrázek", "uvod": "úvodní věta"}.get(z["pole"], "text")
        return f"úprava v appce: {udaj}"
    return "úprava v appce"


def vypis_knihu(kniha):
    d = {k: v for k, v in (("archiv", kniha.get("archiv")), ("svazek", kniha.get("nazev")), ("popis", kniha.get("popis")),
                           ("url", kniha.get("url"))) if v}
    if not kniha["id"].startswith("app-"):
        return  # knihu z výzkumu výzkum má, její úpravy se vypisují zvlášť
    print(f"    kniha založená v appce, do svazky.json pod stejným klíčem: {json.dumps({kniha['id']: d}, ensure_ascii=False)}")


def vypis_text(cil, klic, zmeny, appka, cesty):
    """Dnešní zajímavost nebo příběh celý, ať se dá vložit do výzkumu beze změny."""
    if cil == "pribeh":
        if p := appka.get("pribeh"):
            print("  celý soubor data/pribeh.md, jak platí v appce (vložit přesně):\n")
            print(soubor_pribehu(p, cesty))
        else:
            print("  v appce už není: smazat data/pribeh.md")
        return
    dnes = next((z for z in appka.get("zajimavosti") or [] if z["klic"] == klic), None)
    stare = [n for n in nazvy_zajimavosti(klic, zmeny) if not dnes or n != dnes["nazev"]]
    if not dnes:
        print(f"  v appce už není: z data/zajimavosti.md odebrat oddíl {' / '.join(f'„{n}“' for n in stare)}, jestli tam je")
        return
    if stare:
        print(f"  přejmenovaná, dřív {', '.join(f'„{n}“' for n in stare)}: ten oddíl nahradit, ne přidat další")
    print("  celý oddíl do data/zajimavosti.md, jak platí v appce (vložit přesně):\n")
    print(oddil_zajimavosti(dnes, cesty))


def vypis_zmenu(z, osoby, vyrizeno, doklady=(), knihy=None, predci=(), cesty=None):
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
    if cil in CELE:
        return
    if pole == "*" and cil == "osoba" and z.get("nova"):
        o, d = osoba_pro_vyzkum(z["nova"], cesty)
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
    if pole == "*" and z.get("nova"):
        soubor, d, prepis = zapis_pro_vyzkum(klic_cile, z["nova"], list(predci))
        print(f"    do {soubor}:")
        print("    " + json.dumps(d, ensure_ascii=False))
        if prepis:
            print(f"    do prepisy.json: {json.dumps({klic_cile: prepis}, ensure_ascii=False)}")
        if d.get("soubor"):
            print(f"    obrázek: vyrezy/{d['soubor']}")
        if kniha := (knihy or {}).get(d.get("svazek")):
            vypis_knihu(kniha)
        return
    if pole == "*":
        print(f"    bylo: {z.get('puvodni')}")
        print(f"    je:   {z.get('nova')}")
        return
    if cil == "osoba":
        kam = (POLE_SIDE if side else POLE_P).get(pole, pole)
    else:
        kam = (POLE_DOKLADU if klic_cile in doklady else POLE_ZAPISU).get(pole, pole)
    print(f"    {pole} ({kam}) v appce platí: {hodnota_pro_vyzkum(pole, platna(z), cesty)!r}")
    kniha = (knihy or {}).get(hodnota_pro_vyzkum(pole, platna(z))) if pole == "svazek" else None
    if kniha:
        vypis_knihu(kniha)
    if z.get("davkaId"):
        print(f"    výzkum navrhoval:     {hodnota_pro_vyzkum(pole, z.get('nova'), cesty)!r}")
    elif z["stav"] == JINA_VERZE:
        print(f"    jiná verze:           {hodnota_pro_vyzkum(pole, z.get('nova'), cesty)!r}")
        print("    (stačí zmínit v poznámce, údaj se nemění)")
    else:
        print(f"    předtím:              {hodnota_pro_vyzkum(pole, z.get('puvodni'), cesty)!r}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("projekt", nargs="?", default=".", help="složka výzkumu (obsahuje data/osoby.py)")
    ap.add_argument("--rod", required=True, help="označení rodokmenu z adresy appky (familysaga.eu/tree/<označení>)")
    ap.add_argument("--url", help="adresa appky (jinak FAMILYSAGA_URL, ~/.familysaga.json, https://familysaga.eu)")
    ap.add_argument("--vse", action="store_true", help="všechny změny, ne jen od minulého převzetí")
    ap.add_argument("--prevzato", metavar="CAS", help="potvrdit převzetí změn do tohoto času (vypíše ho běh bez parametru)")
    ap.add_argument("--json", action="store_true", help="vypsat odpověď appky tak, jak přišla")
    a = ap.parse_args()

    projekt = os.path.abspath(a.projekt)
    if not os.path.isfile(os.path.join(projekt, "data", "osoby.py")):
        sys.exit(f"Ve složce {projekt} není výzkum (data/osoby.py). Rodokmen z appky do prázdné složky převezme navaz.py.")
    rod = imp.oznaceni_rodu(a.rod)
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
        sys.exit("Chybí klíč. V appce: Nastavení, záložka Data, Nahrávání z výzkumu, Propojit s AI. Appka ukáže kód,"
                 " ten předejte příkazem „familysaga.py propoj <kód>“ a klíč se uloží sám.")
    if not a.json:
        import verze
        verze.ohlas()  # zmeny.py se pouští na začátku sezení, tady se to uživatel dozví včas
        import poznamky
        if ceka := poznamky.zprava(url, klic, rod):
            print(ceka)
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
    ulozene, nestazene = stahni_obrazky(url, klic, projekt, odpoved.get("obrazky") or [])
    zbyva, obsazene = chybi_ve_vyzkumu(zmeny, stav, projekt, odpoved)
    chybi = {z["id"] for z in zbyva}
    prikaz = os.environ.get("FAMILYSAGA_PRIKAZ_ZMENY") or f'"{os.path.abspath(__file__)}"'
    print(f"Appka {url}, rod '{rod}': {len(zmeny)} změn {od_text}, výzkum z nich ještě nemá {len(zbyva)}.")
    if zbyva:
        print("Zapracuj je do výzkumu s přesnými hodnotami, výzkum ulož a potvrď převzetí:")
    else:
        print("Výzkum už má všechno. Stačí potvrdit převzetí:")
    print(f'  python -I -X utf8 {prikaz} "{projekt}" --rod {rod} --prevzato {odpoved["posledni"]}'
          + (f" --url {url}" if a.url else ""))
    if ulozene:
        print(f"Obrázky z appky uložené do vyrezy/ (patří do výzkumu, i do commitu): {', '.join(ulozene)}")
    if nestazene:
        print(f"POZOR: tyhle obrázky se nepodařilo stáhnout, zkus to znovu: {', '.join(nestazene)}")
    for z, o in obsazene:
        print(f"POZOR: {json.loads(platna(z)).get('jmeno')} ({z['klicCile']}) je v appce na místě č. {o['kekule']}, kde má"
              f" výzkum osobu {o['jmeno']}. Když je to tentýž člověk, doplň mu ve výzkumu id=\"{z['klicCile']}\"."
              " Když ne, ať rozhodne uživatel.")

    doklady = {d.get("img") for d in stav.get("dokumenty") or []}
    doklady |= {z["klicCile"] for z in zmeny if z["cil"] == "zapis" and z["pole"] == "*" and json.loads(z.get("nova") or "{}").get("druh") == "D"}
    knihy = {s["id"]: s for s in odpoved.get("svazky") or []}
    # O kom nový zápis je: přímí předci, kterým ho appka připojila (dokumenty.json, osoby). Ostatním patří do dok nebo r.
    platne = {(z["klicCile"]): z for z in zmeny if z["cil"] == "osoba" and z["pole"] == "zapisy"}
    kde_je = {}
    for kdo, z in platne.items():
        for k in json.loads(platna(z) or "[]") or []:
            if (cislo := (osoby.get(kdo) or {}).get("kekule")) is not None:
                kde_je.setdefault(k, []).append(cislo)
    cesty = cesty_obrazku(stav)
    nazvy = {z["klicCile"]: (nazvy_zajimavosti(z["klicCile"], zmeny) or [z["klicCile"]])[-1] for z in zmeny if z["cil"] == "zajimavost"}
    nazvy |= {z["klic"]: z["nazev"] for z in odpoved.get("zajimavosti") or []}
    for cil, (seznam, id_) in ZAZNAMY.items():
        for z in (z for z in zmeny if z["cil"] == cil and seznam):
            nazvy[cil, z["klicCile"]] = (nazvy_zaznamu(cil, z["klicCile"], zmeny) or [z["klicCile"]])[-1]
        nazvy |= {(cil, str(z[id_])): z.get("nazev") for z in (odpoved.get(seznam) or [] if seznam else [])}
    podle_cile = {}
    for z in zmeny:
        podle_cile.setdefault((z["cil"], z["klicCile"]), []).append(z)
    for (cil, klic_cile), seznam in podle_cile.items():
        print()
        print("== " + kde_ve_vyzkumu(cil, klic_cile, osoby, doklady, nazvy))
        for z in seznam:
            vypis_zmenu(z, osoby, z["id"] not in chybi, doklady, knihy, sorted(kde_je.get(klic_cile, [])), cesty)
        if cil in TEXTY and any(z["id"] in chybi for z in seznam):
            vypis_text(cil, klic_cile, zmeny, odpoved, cesty)
        if cil in ZAZNAMY and any(z["id"] in chybi for z in seznam):
            vypis_zaznam(cil, klic_cile, zmeny, odpoved)


if __name__ == "__main__":
    main()
