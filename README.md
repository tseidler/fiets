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
| *(vanzelf)* | De renner trapt automatisch door tot zijn topsnelheid; bergop gaat het trager |
| **J** (vasthouden) | Remmen |
| **Spatie** | Springen over obstakels |
| **V** | Wissel camerastandpunt (veraf / dichtbij / zijkant / zijkant dichtbij) |
| **P** | Pauze |
| **Q** | Beeldkwaliteit hoog / laag |
| **Esc** | Terug naar menu |
| **← →** / **Enter** | Kiezen en bevestigen in de menu's |

## Spel

- Kies 1 van de 3 renners: **Jef** (gele trui, allrounder), **Pien** (bolletjestrui, springt het hoogst), **Bram** (groene trui, sprint het hardst).
- Kies 1 van de 10 fietsen: 5 racefietsen (sneller) en 5 mountainbikes (springen hoger en rijden beter over kasseien).
- Het parcours is oneindig. Ontwijk strobalen, boomstammen, hekken en pionnen door te springen; kasseienstroken (pavé) remmen je af — vooral op een racefiets.
- Je hebt 3 levens. Drie keer vallen ("Chute!") betekent einde rit. Je afstand is je score; het record wordt lokaal bewaard.

## Aanpassen

- Renners en fietsen (kleuren, stats, welk model): `src/data.js`
- Fietsmodellen: vijf GLB's in `public/models/bikes/` (klassieke racer, aero-racer, tijdritfiets, hardtail en full-suspension MTB). Ze worden gegenereerd door `tools/bikes/build_bikes.py` (Blender 4.2+): `blender -b -P tools/bikes/build_bikes.py`. Aandrijving zit rechts van de renner, remschijven links. Het kader wordt in het spel getint in de kleur van de gekozen fiets; de lak per model staat in `src/bikeModels.js`.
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
- Fysica (zwaartekracht, sprong, uitrollen): `src/game.js`
