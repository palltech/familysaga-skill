# Převod do FamilySaga

Nástroj (skill) pro AI, se kterým dostanete rodokmen z tabulek, dokumentů, ručních poznámek, fotek
papírového stromu nebo souboru GEDCOM do rodinného archivu [FamilySaga](https://familysaga.eu).
Funguje v Claude (Claude Code) i v ChatGPT (Codex). Je zdarma, platíte jen svou AI.

Podrobný návod krok za krokem: **[familysaga.eu/mam-rodokmen](https://familysaga.eu/mam-rodokmen)**

## Co umí

- Projde vaše podklady a urovná je do podoby rodokmenu.
- Zeptá se na nejasnosti a upozorní, kde si údaje odporují.
- Ukáže, co nahraje, a pošle to do FamilySaga až po vašem souhlasu.
- Potom nabízí, čím rodokmen vylepšit: povolání předků, místa a erby obcí, rodinné doklady, příběhy.

**Bádali jste s nástrojem Rodokmen?** Nahraje váš výzkum celý: předky, zápisy z matrik s výřezy, přepisy
a překlady i příběhy. Otevřete v AI složku s výzkumem a napište: `Nahraj můj výzkum z nástroje Rodokmen do FamilySaga.`

**Máte rodokmen ve FamilySaga (třeba z jiného programu přes GEDCOM) a chcete pátrat dál?** Otevřete v AI
prázdnou složku a napište: `Naváž na můj rodokmen ve FamilySaga.` Rodokmen se převezme do složky pro bádání
a nové nálezy se pak vracejí do téhož rodokmenu. Nikdo se nezdvojí a co rodina v appce opravila, zůstane.

Nic si nedomýšlí a nehledá v archivech. Na pátrání v matrikách je nástroj
[Rodokmen](https://github.com/sarsonj/rodokmen-skill).

## Co potřebujete

- účet ve FamilySaga (registrace vám založí prázdný rodokmen),
- Claude nebo ChatGPT s možností pracovat se složkou v počítači (Claude Code, Codex),
- Python 3 (AI vám ho pomůže nainstalovat, když chybí).

## Instalace

**Claude Code** - zadejte postupně dva příkazy:

```
/plugin marketplace add palltech/familysaga-prevod
```
```
/plugin install familysaga-prevod@familysaga-prevod
```

**Codex (ChatGPT) nebo jiná AI** - otevřete složku s podklady a napište:

```
Pomoz mi přidat do tohoto projektu nástroj Převod do FamilySaga z https://github.com/palltech/familysaga-prevod. Zkopíruj z repozitáře celou složku skills/familysaga-prevod včetně podsložek do .agents/skills/familysaga-prevod v tomto projektu. Nic nepřepisuj. Ověř, že tam je soubor SKILL.md a složka tools. Kromě stažení nic nespouštěj. Napiš mi česky, jestli se to podařilo.
```

## Použití

1. Dejte všechny podklady do jedné složky a otevřete ji v AI.
2. Ve FamilySaga v Nastavení rodokmenu, oddíl **Nahrávání z výzkumu**, vytvořte klíč a uložte ho podle
   pokynů do počítače. Klíč nikdy nepište do rozhovoru s AI.
3. Napište AI: `Chci převést svůj rodokmen do FamilySaga. Použij nástroj Převod do FamilySaga. Podklady jsou v této složce.`

## Soukromí

- Podklady zůstávají ve vašem počítači. Do FamilySaga jde jen to, co AI ukáže a vy potvrdíte.
- O žijících osobách appka ukládá jen jméno, rok narození a povolání.
- Podklady čte vaše AI (Claude nebo ChatGPT) podle podmínek svého provozovatele.

## Nástroj je nový

Zkoušeli jsme ho na vzorových podkladech, skutečné rodinné podklady bývají pestřejší. Když něco nejde nebo
dopadne divně, napište nám do [Issues](https://github.com/palltech/familysaga-prevod/issues). Neposílejte tam
osobní údaje žijících lidí.

## Licence

MIT, viz [LICENSE](LICENSE). Nástroj smíte volně používat, upravovat i šířit dál.
