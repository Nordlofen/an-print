# an-print

Presentationsrepo for byggda resultatblock och layout.

## Kontrakt

`an_print` arbetar mot standardiserade `details`-dictionarys fran
`an_calcs`.

Det klassiska arbetsflodet ar oforandrat:

```python
details = funktion(px)

cb = CalcBlock(details)
cb.ID(visa=True, etikett=True, rader=15)
cb.DR(visa=True, etikett=True, rader=30)
cb.SR(visa=True, etikett=True, rader=6)
```

`CalcBlock` ansvarar for redovisningsblock:

- `MB` - metodbeskrivning
- `ID` - indata
- `DR` - delresultat
- `EKV` - ekvationer
- `SR` - slutresultat

`CalcLayout` ansvarar for att arrangera redan byggda block fran ett eller flera
`CalcBlock`-objekt.

`details["ekvationer"]` kan ha en frivillig `notes`-lista med poster som
`{"rubrik": "Tillämpningsvillkor", "text": "..."}`. Noterna visas under hela
ekvationsblocket i både LaTeX och HTML, utan likhetstecken eller påverkan på
vänsterkolumnens bredd. De visas även med `etikett=False`. Rubrik och text
behandlas som vanlig text och skyddas för korrekt LaTeX- och HTML-rendering.

En datapost kan ange `show_equals=False` för en kontrollrad, exempelvis
`l ≥ 1,2h` följt av `Uppfyllt`, utan ett extra likhetstecken. Tomma
avsnitt ger ingen rubrik eller tom tabell i LaTeX/HTML.

Ange `"grupp": "Undre nod"` på sammanhängande poster i indata, delresultat
eller ekvationer för att visa en linje och en gemensam underrubrik.
Rubriken upprepas om gruppen fortsätter i nästa kolumn.
I grupperade rapporter visas huvudrubrikerna i LaTeX en storlek större
än underrubrikerna, även för slutresultatet.

Med `slutresultat["table"]` kan en funktion visa en kompakt översikt i
`SR()`. Ange `headers`, `rows` och eventuellt `notes` som ren text.
Tabellen har fasta kolumner och visar samma rader i HTML och LaTeX.
Ange eventuellt `highlight` som nollbaserade radindex för framhävning i HTML.
Med `latex_rows` i tabellen används LaTeX i notebooken och vid LaTeX-export.
Ange en lista med betrodda LaTeX-celler per kontroll, utan rubrikrad.
HTML-exporten använder fortfarande tabellens vanliga textrader.
`SR(decimals={})` visar i stället de individuella posterna i `items`.

En numerisk datapost kan ange `"format": "scientific"` och `"decimals": 2`
för tiopotensform med två decimaler i mantissan, exempelvis
`8.20 · 10^4`. Det gäller både LaTeX och HTML; `value` behåller full precision.
`decimals` kan även överstyras per post vid anrop av redovisningsblocket.

## Panel

`Panel` ar ett frivilligt notebooklager ovanpa samma kontrakt. Den ersatter
inte `CalcBlock`, utan skapar `px`, kor berakningen och styr `CalcBlock`.

Exempel:

```python
from an_calcs.geo import allmanna_barighetsekvationen
from an_print import Panel

panel = Panel(allmanna_barighetsekvationen)
panel
```

Rekommenderat for notebooks med flera paneler ar att valja state-fil hogst upp
i notebooken:

```python
from an_print import Panel

Panel.configure_state_file("26022_smalandsvillan.panel_state.json")
```

`Panel` har ett öppningsbart avsnitt **Beräkningsfall**, där fall kan väljas,
skapas, bytas namn på och tas bort. Skriv ett fallnamn i fältet **Namn** och
klicka `Spara` for att skriva aktuella indata och redovisningsval till
state-filen. `Berakna / uppdatera` kor bara berakningen och renderar
redovisningen. For namngivna fall kan `Kopiera Key` anvandas for att kopiera
ett Python-argument som `key="fall_1"` till urklipp.

Sparade varden ateranvands i nya paneler och skrivs till den konfigurerade
state-filen, eller defaultfilen `.an_print_panel_state.json` i aktuell
arbetsmapp, sa de finns kvar efter restart av kernel nar cellen kors igen.

```python
panel = Panel(allmanna_barighetsekvationen)                  # anvand senaste varden
panel = Panel(allmanna_barighetsekvationen, key="fall_1")     # separat state per fall
panel = Panel(allmanna_barighetsekvationen, state_file="annan.json")
```

Nar en panel skapas laddas startvarden i denna ordning:

1. sparade varden for exakt samma funktion och `key`, om `key` anges
2. senaste sparade panel for samma funktion i samma state-fil
3. defaultvarden fran `panel_schema`

Det betyder att ett nytt fall kan borja som kopia av foregaende panel for samma
funktion, men sparas separat nar anvandaren skriver ett nytt fallnamn och
klickar `Spara`.

Vid knapptryck:

```python
panel.px       # senast byggda px-lista
panel.details  # senast beraknade details
panel.cb       # senast skapade CalcBlock
```

For att en funktion ska fungera med `Panel` maste den ha ett
`panel_schema`-attribut. Schemat ligger pa berakningsfunktionen i `an_calcs`
och ska vara ren Python-data utan widgetimporter.

`Panel` stoder falttyperna:

- `float`
- `int`
- `text`
- `bool`
- `choice`
- `table`

Ett skalärt fält kan ha `fixed_if` för att visa ett låst värde när ett
villkor gäller. Exempel: `{"field": "typ", "equals": "VS", "value": 1.0}`.
Fältet ligger kvar synligt och återfår sitt tidigare redigerbara värde när
villkoret upphör. Båda värdena följer med sparade beräkningsfall.
`presentation_if` använder samma villkor och kan ändra `label`, `unit`
och `symbol`, exempelvis från kraft i kN till linjelast i kN/m.
Villkoren stöder samma `equals`, `not_equals`, `in`, `not_in` och `all`
som `visible_if`.

`options_if` använder samma villkorsformat och kan ange en alternativ
`options`-lista för ett valfält. Den gäller även när sparade fall laddas.
Vid modellbyte behålls ett val som fortfarande är tillåtet; annars används
fältets standardvärde eller listans första alternativ.

`panel_schema["preserve_state_fields"]` kan namnge äldre state-fält som ska
bevaras vid sparande trots att de inte längre finns i formuläret. De läggs
inte till i beräkningsindata. Detta används för äldre lastvärden i Bäddmodul.

Om äldre värden behöver räknas om kan beräkningsfunktionen ange
`funktion.panel_migrate_values`. Den tar emot en kopia av fältvärdena
vid inläsning och returnerar uppdaterade värden, inklusive visningsval.
Inläsningen skriver inte om den sparade filen.

Alla paneler använder samma formgivning med etiketter över fälten, anpassningsbara
kolumnbredder och en separat, fullbred yta för beräkningsresultaten. Befintliga
`Panel(funktion, key=...)`-anrop och sparade JSON-fall fungerar som tidigare.
**Beräkningsfall** och **Redovisning** är stängda från början och öppnas via rubriken.

För anpassad gruppering kan schemat ange `sections`. Varje avsnitt kan ha
`title`, `fields` (fältnamn i visningsordning), `columns` (1–3),
`collapsible`, `collapsed` och en kort `summary` eller `summary_fields`.
Underavsnitt anges med en inre `sections`-lista, exempelvis för Del 1 och Del 2
sida vid sida. Med `columns: 1` på det yttre avsnittet staplas underavsnitten
på full bredd, till exempel under en gemensam ihopfällbar Indata-rubrik.
`px` bestämmer alltid ordningen för beräkningsindata, oberoende
av fältens visuella placering. Fält som saknas i avsnitten visas sist;
okända eller upprepade fältnamn avvisas.

```python
funktion.panel_schema["sections"] = [
    {"title": "Geometri", "fields": ["bx", "by"], "columns": 2},
    {"title": "Inställningar", "fields": ["t_skikt"],
     "collapsible": True, "collapsed": True},
]
```

Ett avsnitt kan frivilligt ange `figure` för en stillbild bredvid fälten:

```python
{
    "title": "Geometri", "fields": ["bx", "by"], "columns": 2,
    "figure": {
        "package": "mitt_paket", "resource": "figures/tvarsnitt.png",
        "caption": "Tvärsnitt", "alt": "Tvärsnitt med måtten bx och by",
        "source": "Källhänvisning",
        # "visible_if": {"field": "visa_detalj", "equals": True},
    },
}
```

Resursen läses från det installerade Pythonpaketet och bäddas in i panelen;
ingen extern bildserver behövs. PNG, JPEG och SVG stöds. Figuren visas till
vänster om fälten på bred skärm och ovanför på smal skärm. Bildtext, alternativtext
och källa behandlas som vanlig text. `caption_html` kan ange formaterad
bildtext med exempelvis index, som betrodd HTML från paketschemat.
`max_width` kan begränsa figurens bredd till ett positivt heltal i pixlar,
även när `full_width=True`. `visible_if` fungerar som för fält.
Paneler med figurer får större maximal bredd. Scheman utan `figure` behåller
sin tidigare layout och bredd. Figurer ingår inte i `px`, sparade fall eller
beräkningsresultat.

Fält kan ange `help` med en kort hjälptext som visas under inmatningen. Texten radbryts och behandlas som vanlig text, inte HTML.

Ange `tooltip` på ett vanligt inmatningsfält för en punktunderstruken
etikett med hjälp vid hovring eller tangentbordsfokus. Texten är ren text,
med stöd för radbrytningar. Viktiga villkor bör fortfarande stå i `help`.
En liten principskiss kan läggas ovanför texten med `tooltip_svg`. Använd
endast betrodd SVG från schemat, aldrig HTML eller SVG från användarindata.
För formatering, exempelvis index, kan schemat ange `help_html` som används framför `help`. Behåll gärna `help` som textalternativ för äldre panelversioner.

`help_check={"validator": "paket.modul:kontroll", "fields": ["l", "h"]}`
kan färga hjälptexten röd om en ren kontrollfunktion returnerar False.
Kontrollen får en dictionary med de angivna fältvärdena och körs direkt
vid ändringar och återläsning. Validatorn är betrodd lokal paketkod;
beräkningsfunktionen ansvarar fortfarande för sin egen validering.
Validatorn kan också returnera `(ok, text)` för att uppdatera hjälptexten
med aktuella värden. Texten visas som ren text. Med `continuous_update=True`
på ett flyttals- eller heltalsfält uppdateras värdet redan under inmatning.

Ange `readonly=True` för ett fast värde enligt `default`, eller
`computed={"calculator": "paket.modul:funktion", "fields": ["h", "m"]}`
för ett låst fält som beräknas av betrodd lokal kod. Funktionen tar en
dictionary med fältvärdena och körs även vid återläsning av ett sparat fall.

En figur kan även använda en lokal renderare i stället för en bildresurs:

```python
"figure": {
    "renderer": "mitt_paket.skiss:render",
    "fields": ["bredd", "hojd"],
    "caption": "Måttskiss som följer indata",
}
```

Renderaren anropas med en dictionary av de angivna skalära fältvärdena och
returnerar HTML/SVG. Den laddas endast i panelen och ska hantera ofullständiga
skissmått utan att anropa beräkningsfunktionen. Enhets- och låsningsregler
tillämpas före slutlig uppdatering. Skissen uppdateras även vid fallbyte och
återläsning. Renderaren är betrodd lokal paketkod i schemat; renderingskod
eller figurinnehåll hämtas aldrig från sparade fall. Vanliga värdefel visas
vid skissen utan att blockera beräkning. Figurer sparas inte i state.

Vid tabellindata kan figuren även ange `tables` med tabellfältens namn.
Renderaren får då tabellernas `outputs` i samma format som i `px`.
Figuren uppdateras när en tabellcell ändras eller en rad läggs till eller tas bort.

Avsnitt utan fält kan innehålla enbart en figur och kan fällas ihop som övriga
avsnitt. `figure["full_width"]=True` placerar figuren ovanför innehållet över
hela bredden; detta är också standard när avsnittet saknar fält/underavsnitt.

Ett fält kan ange `span: 2` för större bredd och `display_label` för en kortare
synlig etikett inom en namngiven grupp. Den fullständiga `label` används fortsatt
för tillgänglighetsnamnet. Tabeller kan ange `add_label` för knappen som lägger
till en rad. Den sista tabellraden behålls alltid.

Avsnitt och fält följer `visible_if` även efter fallbyte. Att stänga ett avsnitt
behåller dess värden. Stilen är avgränsad till panelen och följer JupyterLabs
ljusa eller mörka tema. Inga nya notebooktillägg behöver installeras.

Fält med `group` samlas efter de vanliga fälten i ett utfällbart avsnitt.
Gruppens namn blir rubrik. `panel_schema["groups"]` kan ange exempelvis
`{"Beräkningsinställningar": {"collapsed": True}}`. Gruppfälten finns
alltid med i `px`, även när avsnittet är stängt.

Redovisningsdelen i `Panel` ar blockspecifik och motsvarar anropen till
`CalcBlock.MB`, `CalcBlock.ID`, `CalcBlock.DR`, `CalcBlock.EKV` och
`CalcBlock.SR`.

Foreslagen struktur:

- `src/an_print` for block, layout, panel och senare exportfunktioner
- `tests/` for tester
- `notebooks/` for exempel och visuella prototyper
- `docs/` for dokumentation
