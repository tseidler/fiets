// Speelbare karakters — elk met een Tour de France-trui en eigen profiel
// (zie physics.js): mass = gewicht (kg), ftp = basiswattage (W) dat je
// volhoudt zonder stamina te verliezen, sprint = maximaal vermogen (W),
// stamina = voorraad boven het basiswattage (kJ), cda = luchtweerstand (m²),
// jump = sprongkracht-factor. Lichte renners klimmen makkelijker (meer W/kg),
// zware renners hebben meer vermogen op het vlakke en in de sprint.
export const CHARACTERS = [
  {
    id: 'jef',
    name: 'Jef',
    title: 'De Kapitein',
    jersey: 'yellow',
    desc: 'Rijdt al jaren vooraan in het peloton. Solide in alles — de gele trui zit hem gegoten.',
    mass: 72, ftp: 300, sprint: 850, stamina: 18, cda: 0.3, jump: 1.0,
    skin: 0xe0ac69,
    helmet: 0xffd600,
    stats: { Vermogen: 3, Klimmen: 3, Sprint: 3, Sprong: 3 },
    previewBike: 'jaune',
  },
  {
    id: 'pien',
    name: 'Pien',
    title: 'De Klimgeit',
    jersey: 'polka',
    desc: 'Danst op de pedalen en vliegt over elk obstakel. Bergkoningin in de bolletjestrui.',
    mass: 54, ftp: 250, sprint: 650, stamina: 15, cda: 0.25, jump: 1.18,
    skin: 0xc68642,
    helmet: 0xffffff,
    stats: { Vermogen: 2, Klimmen: 5, Sprint: 2, Sprong: 5 },
    previewBike: 'blanc',
  },
  {
    id: 'bram',
    name: 'Bram',
    title: 'De Sprinter',
    jersey: 'green',
    desc: 'Explosief als een TGV. In de groene trui trapt hij iedereen uit het wiel.',
    mass: 84, ftp: 330, sprint: 1000, stamina: 22, cda: 0.32, jump: 0.92,
    skin: 0x8d5524,
    helmet: 0x27b04b,
    stats: { Vermogen: 5, Klimmen: 2, Sprint: 5, Sprong: 2 },
    previewBike: 'forest',
  },
];

// Fietsmodellen (public/models/bikes/<id>.glb, gebouwd met
// tools/bikes/build_bikes.py); elke variant hieronder tint er één in zijn kleur.
export const BIKE_MODELS = {
  cinelli: 'Klassieke racer',
  giant: 'Aero-racer',
  tt: 'Tijdritfiets',
  hardtail: 'Hardtail MTB',
  fullsus: 'Full-suspension MTB',
};

// 10 fietsen: 5 racefietsen + 5 mountainbikes.
// mass = gewicht (kg), aero = luchtweerstandsfactor (×cda van de renner),
// crr = rolweerstand, jump = sprongkracht-factor, paveGrip = snelheidsbehoud
// op kasseien (0..1), model = sleutel in BIKE_MODELS.
export const BIKES = [
  {
    id: 'rosso', name: 'Rosso Corsa', type: 'race', model: 'cinelli', color: 0xd62828,
    mass: 7.4, aero: 0.97, crr: 0.0042, jump: 0.95, paveGrip: 0.45,
    stats: { Licht: 4, Aero: 4, Kasseien: 2, Sprong: 2 },
  },
  {
    id: 'noir', name: 'Carbone Noir', type: 'race', model: 'tt', color: 0x23252c,
    mass: 8.6, aero: 0.86, crr: 0.004, jump: 0.92, paveGrip: 0.42,
    stats: { Licht: 2, Aero: 5, Kasseien: 1, Sprong: 1 },
  },
  {
    id: 'bleu', name: 'Équipe Bleu', type: 'race', model: 'giant', color: 0x1e50c8,
    mass: 7.6, aero: 0.92, crr: 0.004, jump: 0.95, paveGrip: 0.45,
    stats: { Licht: 3, Aero: 4, Kasseien: 2, Sprong: 2 },
  },
  {
    id: 'blanc', name: 'Blanc Classique', type: 'race', model: 'cinelli', color: 0xeceff4,
    mass: 6.8, aero: 1.0, crr: 0.0042, jump: 1.0, paveGrip: 0.5,
    stats: { Licht: 5, Aero: 3, Kasseien: 2, Sprong: 2 },
  },
  {
    id: 'jaune', name: 'Maillot Machine', type: 'race', model: 'giant', color: 0xffd600,
    mass: 7.2, aero: 0.94, crr: 0.004, jump: 0.95, paveGrip: 0.45,
    stats: { Licht: 4, Aero: 4, Kasseien: 2, Sprong: 2 },
  },
  {
    id: 'forest', name: 'Forest Fury', type: 'mtb', model: 'hardtail', color: 0x2e7d32,
    mass: 11.8, aero: 1.12, crr: 0.0065, jump: 1.3, paveGrip: 0.85,
    stats: { Licht: 2, Aero: 2, Kasseien: 4, Sprong: 4 },
  },
  {
    id: 'oranje', name: 'Oranje Boven', type: 'mtb', model: 'fullsus', color: 0xf77f00,
    mass: 13.2, aero: 1.14, crr: 0.007, jump: 1.24, paveGrip: 0.85,
    stats: { Licht: 1, Aero: 2, Kasseien: 4, Sprong: 4 },
  },
  {
    id: 'peak', name: 'Purple Peak', type: 'mtb', model: 'fullsus', color: 0x7b2cbf,
    mass: 13.6, aero: 1.16, crr: 0.0072, jump: 1.36, paveGrip: 0.88,
    stats: { Licht: 1, Aero: 1, Kasseien: 5, Sprong: 5 },
  },
  {
    id: 'ice', name: 'Alpine Ice', type: 'mtb', model: 'hardtail', color: 0x00b4d8,
    mass: 10.9, aero: 1.08, crr: 0.006, jump: 1.18, paveGrip: 0.82,
    stats: { Licht: 3, Aero: 2, Kasseien: 4, Sprong: 3 },
  },
  {
    id: 'rosa', name: 'Rosa Gravel', type: 'mtb', model: 'hardtail', color: 0xf72585,
    mass: 11.4, aero: 1.1, crr: 0.0062, jump: 1.28, paveGrip: 0.85,
    stats: { Licht: 2, Aero: 2, Kasseien: 4, Sprong: 4 },
  },
];

export const bikeById = (id) => BIKES.find((b) => b.id === id) ?? BIKES[0];
