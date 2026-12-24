# FIETS! — Tour de Terry

Een 3D-fietsspel in Excitebike-stijl met Tour de France-sfeer. Gebouwd met Three.js.

## Starten

```bash
npm install
npm run dev
```

Open daarna http://localhost:5173 in Chrome.

## Besturing

| Toets | Actie |
|---|---|
| **W** / **I** | Harder trappen (meer watt) |
| **S** / **K** | Zachter trappen; op 0 W vasthouden = remmen |
| **A** / **J** | Naar links sturen |
| **D** / **L** | Naar rechts sturen |
| **Spatie** | Springen over obstakels |
| **F** | Power-up gebruiken |
| **V** | Wissel camerastandpunt (over de schouder / vlak achter / ik: door de ogen van je renner) |
| **P** | Pauze |
| **Q** | Beeldkwaliteit hoog / laag |
| **Esc** | Terug naar menu |
| **← →** / **Enter** | Kiezen en bevestigen in de menu's |

## Op de telefoon

Staand en liggend, altijd met de ik-camera:

| Gebaar | Actie |
|---|---|
| **Slepen ↔** | Sturen (hoe verder, hoe harder; loslaten = rechtdoor) |
| **Slepen ↕** | Harder / zachter trappen |
| **Verder omlaag slepen op 0 W** | Remmen |
| **Tikken** of **schudden** | Springen |
| **Tik op het power-up-vak** | Power-up gebruiken |

Elke vinger kiest na een paar pixels een richting, dus met twee duimen kun je tegelijk sturen en trappen. Op de telefoon tekent het spel een lichtere versie: direct naar het scherm zonder nabewerking (geen AO, bloom of kleurcorrectie), minder pixels, een kleinere schaduwkaart waarin alleen je eigen renner schaduw werpt, kleine onderdelen van tegenstanders alleen van dichtbij, en liggend een begrensde kijkhoek. In de wegrace staat de mist iets dichterbij en wordt decor daarachter niet getekend; in de veldrit zijn er minder rijen publiek en grotere bomentegels. Bij de eerste tik gaat het scherm op volledig (Android) en blijft het aan tijdens het spelen.

**Zonder adresbalk:** op Android vraagt het spel bij een tik om volledig scherm. Een iPhone kent geen volledig scherm voor webpagina's; daar zet je het spel op je beginscherm (Deel → Zet op beginscherm). Dan start het als app, zonder browserbalken. Het titelscherm geeft die tip zelf. Het spel heeft daarvoor een web-app-manifest en eigen iconen (`public/manifest.webmanifest`, `public/icons/`).

Schudden gebruikt de bewegingssensor. Op een iPhone vraagt die eerst toestemming en werkt hij alleen via https (bijvoorbeeld GitHub Pages), niet via `http://<ip>:5173` op je wifi. Tikken werkt altijd. Testen op een computer: `?mobile` achter de url.

## Spel

- Kies 1 van de 3 renners: **Jef** (regenboogtrui van de wereldkampioen met zwarte broek, allrounder, 72 kg / 300 W), **Pien** (bolletjestrui, lichte klimmer, 54 kg / 250 W, springt het hoogst), **Bram** (groene trui, sprinter, 84 kg / 330 W).
- Kies 1 van de 9 fietsen: 4 racefietsen (licht en aero), 2 veldritfietsen (noppenbanden, schijfremmen: de beste keus in de veldrit) en 3 mountainbikes (zwaarder, maar springen hoger en rijden beter over kasseien).
- **Watts en stamina.** Je kiest zelf hoe hard je trapt. Trap je je basiswattage (het witte streepje op de wattmeter), dan blijft je stamina gelijk; trap je meer, dan loopt hij leeg; trap je minder, dan vult hij bij. Is je stamina op, dan zak je terug naar 2/3 van je basiswattage tot hij weer op 30% staat. Lichte renners en fietsen hebben bergop minder watt nodig.
- **Peloton.** Je start met elf andere renners (rollende start: tijdens het aftellen rijdt iedereen al ~32 km/u in formatie, bij ALLEZ gaat de koers los): de twee renners die je niet koos en negen computer-renners (Lotte, Mo, Sven, Fleur, Kees, Noor, Daan, Yara, Tibo). Ze rijden met dezelfde watts- en staminaregels als jij. Achter elke renner ligt een beschutte fuik (driehoek met de punt bij die renner: op 2 m erachter ~1 m naar elke kant, op 6 m ~2 m). Daarin rijd je uit de wind: achter één renner tot 35% minder luchtweerstand, midden in het peloton tot 45%, en je staminadrempel ligt tot ~45% hoger (het streepje op de wattmeter schuift mee), zodat je stamina in het wiel terugkomt. Klimmers vallen aan op de cols, sprinters bewaren hun krachten voor de laatste 300-400 m. Wie lang op kop van een groepje rijdt, lost af (gaat opzij, houdt in en sluit achteraan weer aan); in de laatste 1,5 km trekt de kop het tempo op voor de sprinters. In een **zijwindzone** (melding "CROSSWIND", pijl onder de wattmeter, vegen over de weg en gras dat meebuigt) ligt de beschutting schuin achter je voorganger, aan de kant die de melding noemt: het peloton trekt in een waaier over de weg en wie er niet meer bij past, rijdt 'op de kant' in de wind. In een etappe wint wie als eerste over de streep komt; het klassement staat rechtsboven. **Ploegen:** vier ploegen van drie (`TEAMS` in `src/data.js`); de drie speelbare renners zijn kopman, hun knechten dragen het ploegtenue (stip in de ploegkleur in het klassement, je eigen knechten onderstreept). Welk tenue een ploeg draagt wordt per koers geloot uit de tenues van haar renners (nooit twee ploegen in dezelfde kleurfamilie); in de veldrit rijdt iedereen in zijn eigen tenue. Een knecht valt niet aan, wacht op zijn kopman als die achterop raakt en brengt hem terug, jaagt op kop als de vlucht terug moet en trekt de sprint aan. **Vlucht:** na een paar honderd meter gaan twee knechten uit verschillende ploegen ervandoor (langs de kant naar voren, de voorste wacht op de tweede, daarna om beurten op kop). Het peloton laat ze lopen tot ~8 s; dan houden de ploegen zonder renner vooraan het gat in de hand, en in de laatste 1,9 km jagen ze voluit terwijl de vlucht moe wordt. Soms worden ze vlak voor de streep gegrepen, soms blijven ze weg. Boven het klassement staat wie er weg is en met hoeveel seconden. Renners komen alleen in de sprint uit het zadel (vanaf 90% van hun maximale vermogen), kijken om, drinken, en de winnaar steekt de armen in de lucht; na de streep bol je een paar seconden uit voor de uitslag komt (ook in de veldrit).
- **Veldrit Zonhoven** (eerste kaartje bij de etappes; daarna de etappes Tarragone → Barcelone en Granollers → Les Angles, en als laatste Willekeurig): rondjes op het echte parcours van Zonhoven, nagebouwd uit een verkenningsrit (~2,97 km per ronde, 2 ronden; `?laps=1` voor één ronde). Zandkuil van ~18 m diep, brug, haarspelden op de oostheuvel. Je rijdt tegen elf veldrijders die dezelfde regels volgen (binnenbocht, inhalen, aanzetten voor de klimmetjes). De baan is 6 m breed (start/finish 9 m op asfalt, onder een LED-boog met klok), het staat overal vol publiek, met eet- en drankkramen, opblaasflessen, een materiaalpost en een steigerbrug. Zand en gras geven veel rolweerstand (300 W: ~11 km/u in zand, ~25 km/u op gras). Te snel een bocht in en je glijdt naar buiten, en door het lint lig je. Bij "REMMEN!" onder de snelheidsmeter moet je remmen. Op het rechtste stuk gras staan de **balken** (twee planken van 40 cm, 6 m uit elkaar): je springt eroverheen, wie blijft rijden valt. Je fietst overal: val je op een steile strook stil, dan gaat je voet aan de grond (tijdverlies) en kruip je verder. Rondetijden en records worden lokaal bewaard. **Zonhoven ❄** is dezelfde veldrit in de sneeuw: witte wereld, sneeuwval, lage winterzon, nat asfalt en een gladde baan (minder grip in de bochten, gras en zand zwaarder; een ronde duurt ~13% langer), met eigen records. In de veldrit hoor je het publiek (gesynthetiseerd: geroezemoes, applaus, gejuich, "oooh", toeters), luider in de kuil en bij start/finish en bij spannende momenten (start, de kuil in, inhalen, een val, de laatste ronde, de finish).
- Het titelscherm toont elke keer een ander, willekeurig stuk parcours (dorp, publiek, sfeer) met een groepje renners.
- De weg is meestal 7 m breed; soms wordt hij smal (5,2-5,8 m, zonder middenstreep, vaak op de kasseien) of breed (tot 8 m, vaak in de sprint). De eerste 1,5 km is altijd standaard. In een etappe volgen de speciale zones (publiek, kasseien, sprint, zijwind) elkaar snel op, met voorrang voor soorten die nog niet geweest zijn; het oneindige parcours bouwt rustiger op.
- Het parcours is oneindig. Stuur om strobalen, pionnen, een valpartij of een beer heen, of spring eroverheen; boomstammen en hekken liggen over de hele weg. Kasseienstroken (pavé) geven extra rolweerstand (een racefiets rijdt er op 300 W ~38 i.p.v. ~52 km/u, een MTB merkt het minder) en de berm remt je af. Power-ups hangen links, midden of rechts boven de weg.
- Je hebt 3 levens. Drie keer vallen ("Chute!") betekent einde rit. Je afstand is je score; het record wordt lokaal bewaard.

## Aanpassen

- Renners en fietsen (kleuren, stats, welk model): `src/data.js`
- Fietsmodellen: vijf GLB's in `public/models/bikes/` (klassieke racer, aero-racer, veldritfiets, hardtail en full-suspension MTB). Ze worden gegenereerd door `tools/bikes/build_bikes.py` (Blender 4.2+): `blender -b -P tools/bikes/build_bikes.py`. Aandrijving zit rechts van de renner, remschijven links. Vork (`Fork`) en stuur, stuurpen en voorrem (`Front`, bij de MTB's ook de veervork) zijn aparte objecten; met het voorwiel draaien ze om de stuuras (custom prop `steer` op het kader) als je stuurt, en de onderarmen van de renner draaien mee. Het kader wordt in het spel getint in de kleur van de gekozen fiets; de lak per model staat in `src/bikeModels.js`.
- Obstakels en moeilijkheid: `src/world.js` (`OB_DEFS` en de spawn-afstanden in `Obstacles.update`)
- Renner: `public/models/rider.glb`, gegenereerd door `tools/bikes/build_rider.py` (`blender -b -P tools/bikes/build_rider.py`). `src/rider.js` zet de lichaamsdelen in de houding van de gekozen fiets (bekken op het zadel, handen op het stuur, voeten op de pedalen).
- Decor langs de weg: vier GLB's in `public/models/decor/`, elk gebouwd door een Blender-script in `tools/decor/` (gedeelde bouwstenen in `tools/decor/lib.py`):
  - `build_spectators2.py` → `spectators.glb` + `spectators_lo.glb`: twintig realistische toeschouwers (vlaggen, duivel, bananenpak, bolletjestrui, kinderen...) met losse armen die in het spel zwaaien; de lichte versie vult de dichte publiekshaag.
  - `build_trees.py` → `vegetation.glb`: realistische bomen met bladkaarten (platanen, populieren, cipressen, sparren, eiken, linde, berk, olijfboom), struiken, lavendel, bloemen en bosrand-impostors voor de heuvels.
  - `build_landscape.py` → `landscape.glb`: bergmassieven (Alpen, kalksteen, Pyreneeën) en beboste heuvels voor de verte.
  - `build_props.py` → `props.glb`: strobalen, boomstam, pionnen, wegafzetting, dranghekken, balises, km-stenen, vangrail, hekken, stenen muren, ronde balen en een vlaggenmast.
  - `build_arches.py` → `arches.glb`: opblaasbogen (rood, geel, bolletjes) en truss-portalen voor Grand Départ en finish; het spel zet de spandoektekst op het anker uit het model.
  - `build_buildings.py` (+ `texlib.py` voor de PBR-texturen) → `buildings.glb`: tien gebouwen (vakwerkhuizen, kerk, mairie, hoekpand met café, stadsmuur, chalet, mas, weerstation).
  - `build_vehicles.py` (+ `texlib_veh.py`) → `vehicles.glb`: campers, retrobus, caravan, stationwagen met fietsen, frietkraam en een tentkamp.

  Opnieuw bouwen: `blender -b -P tools/decor/build_<naam>.py` (voeg `-- --render` toe voor previews). `src/envModels.js` laadt ze; `src/world.js` kiest per plek wat er komt (naaldbomen op de cols, platanen in de allées, het dorp bij publiekszones).
- Grondtexturen (PBR, naadloos): `public/textures/`, gemaakt door `tools/textures/build_textures.py` (`blender -b -P tools/textures/build_textures.py`).
- Beeld: `src/render.js` (lucht, omgevingslicht, nevel, post-processing; toets **Q** wisselt hoog/laag), `src/grass.js` (3D-gras), `src/groundMaterial.js` (grond, berm, kasseien) en `terrain.groundHeight` (heuvels naast de weg).
- Vermogen, snelheid en stamina: `src/physics.js` (arcade-afstelling bovenin; tests: `npm test`). Sprong, sturen en camera: `src/game.js`. De ik-camera (V, derde stand) zit iets achter en boven de ogen van je renner, met romp, hoofd en bovenarmen alleen voor die camera onzichtbaar, zodat je stuur, handen en voorwiel ziet (`FP_*` bovenin `src/game.js`)
- Veldrit: `tools/cx/` (de ronde uit een GPX/FIT, zie de README daar), `src/cx/track.js` (ronde, brug, breedte, ondergrond; tests: `tests/cxTrack.test.js`), `src/cx/cxWorld.js` (terrein, linten, doekhekken, publiek, bos, brug) en `src/cx/cxRider.js` (rijregels per renner: ondergrond, bochten, stilvallen, ronden), `src/cx/cxField.js` (tegenstanders, contact, klassement), `src/cx/cxProps.js` (kraampjes, opblaasfles, LED-boog, tenten, vlaggen) en `src/cx/cxRace.js` (besturing, camera's, HUD, uitslag). De ik-camera is gedeeld: `src/fpCam.js`.
- Peloton: `src/peloton.js` (opstelling, beweging, contact, klassement) en `src/botBrain.js` (koersgedrag: volgen, aanvallen, sprinten, obstakels ontwijken); de computer-renners staan in `BOTS` in `src/data.js`. Debug: `?debug` zet de race op `window.__race`, `?start=5000` begint verderop in het parcours.
- Etappeprofiel: onderaan in beeld staat het hoogteprofiel van de etappe (`src/profileHud.js`): het gereden deel grijs, de rest geel, een lijn met een rode stip waar je rijdt en de andere renners als stip in hun ploegkleur. In de veldrit staat rechtsonder een minimap van de ronde met alle renners (`src/cx/miniMap.js`). Beide niet op de telefoon; het oneindige parcours heeft geen profiel.
- Weer: de ambiance `regen` (`?amb=regen`) geeft regenstrepen rond de camera (`src/rainfall.js`, werkt ook in de veldrit), een nat, spiegelend wegdek met plassen (`roadMaterial` in `src/groundMaterial.js`), opspattend water achter de wielen en remmen die 30% minder pakken. De bui trekt tijdens de rit langzaam weg. Alles wat belicht wordt glanst nat (renners, fietsen, gras; `wet` in `src/cloudShadow.js`). In de veldrit wordt de baan glimmende modder met plassen, met minder grip en eigen records (`SURF_WET` in `src/cx/track.js`).
- Geluid: `src/rideAudio.js` (rijwind die in het wiel zachter wordt, banden, kasseienroffel, freewheel, ketting, schakelklik, regen) en het publiek langs de weg (`src/cx/crowdAudio.js`, ook in de wegrit: muur van fans, cols, finish). Alles gesynthetiseerd, geen geluidsbestanden.
- Renners staan op de grond dankzij een contactschaduw onder elke fiets (`buildRig` in `src/models.js`); helmen dragen een band en strepen in de ploegkleur (`src/rider.js`).
- Lage zon: onder ~26° wordt de zon zwakker en het hemellicht sterker (`lowSun` in `src/environment.js`), in de veldrit volledig en op de weg licht, zodat publiek en borden niet fel boven een donkere baan staan; de veldrit dempt ook de lichtbundels. Publiek: de gedetailleerde toeschouwers (`spectators.glb`) hebben UV's en per deel een kleurtextuur die `tools/decor/build_spectators2.py` per texel uitrekent (scherpe vlaggen, patronen, borstopdruk, naden en zakken, baardstoppels); de vertexkleur is daar alleen nog de ambient occlusion. De lichte modellen (`spectators_lo.glb`) houden kleur per vlakje. Verder vormschaduw en een weefselstructuur dichtbij (`DETAIL.spectators` in `src/envModels.js`), in de veldrit de gedetailleerde modellen op de voorste rij.
- Licht: `src/environment.js` (Atmosphere) laat het licht tijdens de rit verlopen volgens `src/dayCycle.js` (begin- en eindstand per ambiance; ochtend begint met lage zon vooruit, avond eindigt in de zonsondergang). `src/cloudShadow.js` geeft drijvende wolkenschaduwen op elk belicht materiaal, `src/glowLights.js` twee puntlichten bij de dichtstbijzijnde fakkels/kramen (niet op de telefoon, begrensd zodat niemand overbelicht raakt), en `src/render.js` lichtbundels + lensflits als de zon in beeld staat (alleen beeldkwaliteit HOOG). Debug: `?tod=0.8` zet het licht vast op die voortgang (0..1), `?res=0.85` zet de resolutieschaal vast (frametijd meten).
