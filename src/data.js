// Speelbare karakters — elk met een Tour de France-trui en eigen profiel
// (zie physics.js): mass = gewicht (kg), ftp = basiswattage (W) dat je
// volhoudt zonder stamina te verliezen, sprint = maximaal vermogen (W),
// stamina = voorraad boven het basiswattage (kJ), cda = luchtweerstand (m²),
// jump = sprongkracht-factor. Lichte renners klimmen makkelijker (meer W/kg),
// zware renners hebben meer vermogen op het vlakke en in de sprint.
export const CHARACTERS = [
  {
    id: 'jef',
    style: 'allround',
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
    style: 'klimmer',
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
    style: 'sprinter',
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

// Computer-renners in het peloton (naast de twee renners die je niet koos).
// Zelfde profielvelden als CHARACTERS; style stuurt hun koersgedrag
// (peloton.js): klimmer valt bergop aan, sprinter wacht op de finale,
// rouleur rijdt graag op kop.
export const BOTS = [
  { id: 'lotte', name: 'Lotte', jersey: 'rood', number: 21, style: 'klimmer', mass: 56, ftp: 255, sprint: 680, stamina: 15, cda: 0.25, jump: 1.1, skin: 0xf1c27d, helmet: 0xd62828 },
  { id: 'mo', name: 'Mo', jersey: 'blauw', number: 34, style: 'rouleur', mass: 75, ftp: 310, sprint: 840, stamina: 20, cda: 0.3, jump: 1.0, skin: 0x8d5524, helmet: 0xffffff },
  { id: 'sven', name: 'Sven', jersey: 'oranje', number: 47, style: 'sprinter', mass: 82, ftp: 320, sprint: 980, stamina: 21, cda: 0.32, jump: 0.95, skin: 0xe0ac69, helmet: 0xf77f00 },
  { id: 'fleur', name: 'Fleur', jersey: 'turkoois', number: 62, style: 'klimmer', mass: 62, ftp: 275, sprint: 760, stamina: 17, cda: 0.27, jump: 1.08, skin: 0xc68642, helmet: 0x14b8c4 },
  { id: 'kees', name: 'Kees', jersey: 'zwart', number: 75, style: 'rouleur', mass: 78, ftp: 325, sprint: 820, stamina: 22, cda: 0.31, jump: 0.95, skin: 0xffdbac, helmet: 0x23252c },
];

// Fietsmodellen (public/models/bikes/<id>.glb, gebouwd met
// tools/bikes/build_bikes.py); elke variant hieronder tint er één in zijn kleur.
export const BIKE_MODELS = {
  cinelli: 'Klassieke racer',
  giant: 'Aero-racer',
  tt: 'Tijdritfiets',
  hardtail: 'Hardtail MTB',
  fullsus: 'Full-suspension MTB',
  cx: 'Veldritfiets',
};

// 12 fietsen: 5 racefietsen + 2 veldritfietsen + 5 mountainbikes.
// mass = gewicht (kg), aero = luchtweerstandsfactor (×cda van de renner),
// crr = rolweerstand, jump = sprongkracht-factor, paveGrip = hoe goed hij
// over kasseien rolt (0..1; bepaalt de extra rolweerstand, zie physics.js), model = sleutel in BIKE_MODELS.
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
    id: 'veldrit', name: 'Modder Missile', type: 'cx', model: 'cx', color: 0xc23b22,
    mass: 8.4, aero: 1.0, crr: 0.0055, jump: 1.12, paveGrip: 0.74,
    stats: { Licht: 3, Aero: 3, Kasseien: 3, Sprong: 3 },
  },
  {
    id: 'zand', name: 'Zandhaas', type: 'cx', model: 'cx', color: 0xf2efe6,
    mass: 8.2, aero: 1.0, crr: 0.0053, jump: 1.14, paveGrip: 0.72,
    stats: { Licht: 4, Aero: 3, Kasseien: 3, Sprong: 3 },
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
