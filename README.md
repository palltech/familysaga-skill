# Nástroj FamilySaga pro AI

Nástroj (skill) pro AI, se kterým dostanete rodokmen z tabulek, dokumentů, ručních poznámek, fotek
papírového stromu nebo souboru GEDCOM do rodinného archivu [FamilySaga](https://familysaga.eu).
Funguje v Claude (Claude Code) i v ChatGPT (Codex). Je zdarma, platíte jen svou AI.

Podrobný návod krok za krokem: **[familysaga.eu/cs/zalozit-rodokmen](https://familysaga.eu/cs/zalozit-rodokmen)**

## Co umí

- Projde vaše podklady a urovná je do podoby rodokmenu.
- Zeptá se na nejasnosti a upozorní, kde si údaje odporují.
- Ukáže, co nahraje, a pošle to do FamilySaga až po vašem souhlasu.
- Potom nabízí, čím rodokmen vylepšit: povolání předků, místa a erby obcí, rodinné doklady,
  fotky lidí, vzpomínky rodiny, příbuzné ve stromu a příběhy.

**Bádali jste s nástrojem Rodokmen?** Nahraje váš výzkum celý: předky, zápisy z matrik s výřezy, přepisy
a překlady i příběhy. Otevřete v AI složku s výzkumem a napište: `Nahraj můj výzkum z nástroje Rodokmen do FamilySaga.`

**Máte rodokmen ve FamilySaga (třeba z jiného programu přes GEDCOM) a chcete pátrat dál?** Otevřete v AI
prázdnou složku a napište: `Naváž na můj rodokmen ve FamilySaga.` Rodokmen se převezme do složky pro bádání
a nové nálezy se pak vracejí do téhož rodokmenu. Nikdo se nezdvojí a co rodina v appce opravila, zůstane.
Stačí i základní strom, který jste si v appce založili sami.

**Bádáte dál a rodina mezitím appku doplňuje?** Nástroj stáhne změny z appky zpátky do výzkumu, takže se nic
neztratí ani nepřepíše. Napište: `Stáhni změny z FamilySaga do výzkumu.`

**Nechala vám rodina v appce poznámky pro badatele?** Na začátku bádání je AI přečte a řekne vám, co v nich je. Bere je jako
stopu k ověření, ne jako doložený údaj. Vyřízenou poznámku v appce smaže, až to potvrdíte, a původní text předtím uloží k výzkumu.

**Chcete z bádání i zajímavosti pro rodinu?** S vaším souhlasem přidá do složky s výzkumem krátké pokyny
(do souboru `CLAUDE.md`). AI vám pak při bádání nabízí podněty a ty, které schválíte, si nástroj převezme a udělá z nich
zajímavosti. U známých událostí, řemesel, staveb a dobových zvyků k nim dohledá souvislosti na internetu a uvede zdroje. Stejně umí
doplnit i zajímavosti, které už máte. Každý text vám nejdřív ukáže.
Napište: `Nastav můj výzkum pro FamilySaga.`

**Chcete k příběhu vlastní obrázek?** Nástroj připraví zadání pro ChatGPT, Gemini nebo jiný nástroj na obrázky, ve stylu kreseb
appky a bez jmen osob. Když se příběh stal na skutečném místě, chce po něm, ať vypadá jako tehdy. Hotový obrázek převede a přidá k příběhu.

Nic si nedomýšlí a předky v archivech nehledá. Na pátrání v matrikách je nástroj
[Rodokmen](https://github.com/sarsonj/rodokmen-skill).

## Co potřebujete

- účet ve FamilySaga (registrace vám založí prázdný rodokmen),
- Claude nebo ChatGPT s možností pracovat se složkou v počítači (Claude Code, Codex),
- Python 3 (AI vám ho pomůže nainstalovat, když chybí).

## Instalace

**Claude Code** - zadejte postupně dva příkazy:

```
/plugin marketplace add palltech/familysaga-skill
```
```
/plugin install familysaga@familysaga
```

**Codex (ChatGPT) nebo jiná AI** - otevřete složku s podklady a napište:

```
Pomoz mi přidat do tohoto projektu nástroj FamilySaga z https://github.com/palltech/familysaga-skill. Zkopíruj z repozitáře celou složku skills/familysaga včetně podsložek do .agents/skills/familysaga v tomto projektu. Nic nepřepisuj. Ověř, že tam je soubor SKILL.md a složka tools. Kromě stažení nic nespouštěj. Napiš mi česky, jestli se to podařilo.
```

## Aktualizace

Když vyjde novější verze, nástroj to na začátku práce sám ohlásí a poradí, co udělat. Sám se nikdy nemění.
Verze 1.0.0 to ještě neuměla, tu aktualizujte ručně.

**Claude Code** - v terminálu zadejte postupně dva příkazy a Claude Code znovu spusťte:

```
claude plugin marketplace update familysaga
```
```
claude plugin update familysaga@familysaga
```

**Codex nebo jiná AI** - napište: `Nahraď složku .agents/skills/familysaga novou verzí z https://github.com/palltech/familysaga-skill, složka skills/familysaga.`

## Použití

1. Dejte všechny podklady do jedné složky a otevřete ji v AI.
2. Ve FamilySaga otevřete Nastavení, záložku **Data**, a v oddílu **Nahrávání z výzkumu** klepněte na
   **Propojit s AI**. Větu s krátkým kódem, kterou uvidíte, pošlete své AI a ta se propojí sama. Kód platí
   10 minut a jen jednou. Samotný přístupový klíč do rozhovoru s AI nikdy nepište.
3. Napište AI: `Chci převést svůj rodokmen do FamilySaga. Použij nástroj FamilySaga. Podklady jsou v této složce.`

## Soukromí

- Podklady zůstávají ve vašem počítači. Do rodokmenu ve FamilySaga jde jen to, co AI ukáže a vy potvrdíte.
- Poznámky pro badatele z appky přečte i vaše AI. Text vyřízených uloží k výzkumu do souboru `poznamky-rodiny.md`, do FamilySaga se nenahrává.
  Smazat v appce umí nástroj jedině takovou poznámku, a to jen po vašem potvrzení.
- Když appce chybí obrázek k povolání nebo příběhu, AI pošle autorům FamilySaga obecný nápad, co nakreslit
  („lidé s prázdnými pytli čekají před sýpkou“), beze jmen osob, rodů a míst. Předem vám to řekne, a když nechcete, stačí
  říct a vypne to.
- O žijících osobách appka ukládá jen jméno, rok narození, povolání a případně fotky. Ty vidí jen lidé, které
  do rodokmenu pozvete.
- Podklady čte vaše AI (Claude nebo ChatGPT) podle podmínek svého provozovatele.

## Nástroj je nový

Zkoušeli jsme ho na vzorových podkladech, skutečné rodinné podklady bývají pestřejší. Když něco nejde nebo
dopadne divně, napište nám do [Issues](https://github.com/palltech/familysaga-skill/issues). Neposílejte tam
osobní údaje žijících lidí.

## Licence

MIT, viz [LICENSE](LICENSE). Nástroj smíte volně používat, upravovat i šířit dál.
