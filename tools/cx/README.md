# CX-parcours Zonhoven

`zonhoven_lap.json` is één gemiddelde ronde van het veldritparcours van Zonhoven, afgeleid uit een verkenningsrit (GPX + FIT). Het bestand bevat alleen de vorm. De ruwe rit staat niet in git: er zitten tijden, hartslag en een naam in.

- `points`: per 2 m `s` (afstand vanaf de start), `x`/`y` (meter, oost/noord rond `origin_latlon`), `h` (hoogte uit de GPX), `g` (helling, m/m).
- `features`: `run` (looppassages in de verkenning: steil bergop met 1-5 km/u), `steep_down` / `steep_up` (meer dan 12% / 10% over ~20 m), `bridge` (s waar je over en onder de brug gaat).
- De start ligt op het lange rechte stuk; de renners rijden daar naar het noorden.

Opnieuw afleiden (alleen standaard-Python), met een werkmap `W` die een submap `data/` heeft:

```bash
python3 tools/cx/laps.py rit.gpx W/data/xy.json   # projectie naar meters, herbezoeken
python3 tools/cx/fit.py rit.fit W/data/fit.json   # snelheid en tijd uit de FIT
python3 tools/cx/lap.py W W/lap.svg               # gemiddelde ronde → W/data/lap.json + bovenaanzicht
```

De grenzen van de referentieronde (`LAP_A`/`LAP_B`) en van het circuitdeel (`CIRC_A`/`CIRC_B`) staan bovenin `lap.py` en gelden voor deze ene rit.
