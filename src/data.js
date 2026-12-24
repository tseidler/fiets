// Speelbare karakters — elk met een Tour de France-trui en eigen profiel
// (zie physics.js): mass = gewicht (kg), ftp = basiswattage (W) dat je
// volhoudt zonder stamina te verliezen, sprint = maximaal vermogen (W),
// stamina = voorraad boven het basiswattage (kJ), cda = luchtweerstand (m²),
// jump = sprongkracht-factor. Lichte renners klimmen makkelijker (meer W/kg),
// zware renners hebben meer vermogen op het vlakke en in de sprint.
export const CHARACTERS = [
  {
    id: 'jef',
    team: 'blauw',
    style: 'allround',
    name: 'Jef',
    title: 'The Captain',
    jersey: 'rainbow',
    desc: 'Reigning world champion and at the front of the peloton for years. Solid at everything — the rainbow jersey fits him like a glove.',
    mass: 72, ftp: 300, sprint: 850, stamina: 18, cda: 0.3, jump: 1.0,
    skin: 0xe0ac69,
    helmet: 0xffffff,
    stats: { Power: 3, Climbing: 3, Sprint: 3, Jump: 3 },
    previewBike: 'jaune',
  },
  {
    id: 'pien',
    team: 'rood',
    style: 'klimmer',
    name: 'Pien',
    title: 'The Mountain Goat',
    jersey: 'polka',
    desc: 'Dances on the pedals and flies over every obstacle. Queen of the mountains in the polka-dot jersey.',
    mass: 54, ftp: 250, sprint: 650, stamina: 15, cda: 0.25, jump: 1.18,
    skin: 0xc68642,
    helmet: 0xffffff,
    stats: { Power: 2, Climbing: 5, Sprint: 2, Jump: 5 },
    previewBike: 'blanc',
  },
  {
    id: 'bram',
    team: 'oranje',
    style: 'sprinter',
    name: 'Bram',
    title: 'The Sprinter',
    jersey: 'green',
    desc: 'Explosive as a TGV. In the green jersey he rides everyone off his wheel.',
    mass: 84, ftp: 330, sprint: 1000, stamina: 22, cda: 0.32, jump: 0.92,
    skin: 0x8d5524,
    helmet: 0x27b04b,
    stats: { Power: 5, Climbing: 2, Sprint: 5, Jump: 2 },
    previewBike: 'forest',
  },
];

// Ploegen: vier ploegen van drie. De drie speelbare renners zijn kopman van
// hun ploeg (in hun klassementstrui); de vierde ploeg rijdt voor sprintster
// Yara. Knechten rijden voor hun kopman (botBrain.js): wachten als hij
// achterop raakt, de vlucht terughalen, de sprint aantrekken. Elke renner
// heeft een eigen tenue (veldrit, titelscherm); in een wegrit draagt de hele
// ploeg het tenue van één van haar renners, per koers geloot (peloton.js),
// zodat alle ontwerpen aan bod komen.
export const TEAMS = {
  blauw: { leader: 'jef' },
  rood: { leader: 'pien' },
  oranje: { leader: 'bram' },
  zwart: { leader: 'yara' },
};

// Computer-renners in het peloton (naast de twee renners die je niet koos).
// Zelfde profielvelden als CHARACTERS; style stuurt hun koersgedrag
// (peloton.js): klimmer valt bergop aan, sprinter wacht op de finale,
// rouleur rijdt graag op kop.
export const BOTS = [
  { id: 'lotte', name: 'Lotte', jersey: 'rood', team: 'rood', number: 21, style: 'klimmer', mass: 56, ftp: 255, sprint: 680, stamina: 15, cda: 0.25, jump: 1.1, skin: 0xf1c27d, helmet: 0xd62828 },
  { id: 'mo', name: 'Mo', jersey: 'blauw', team: 'blauw', number: 34, style: 'rouleur', mass: 75, ftp: 310, sprint: 840, stamina: 20, cda: 0.3, jump: 1.0, skin: 0x8d5524, helmet: 0xffffff },
  { id: 'sven', name: 'Sven', jersey: 'oranje', team: 'oranje', number: 47, style: 'sprinter', mass: 82, ftp: 320, sprint: 980, stamina: 21, cda: 0.32, jump: 0.95, skin: 0xe0ac69, helmet: 0xf77f00 },
  { id: 'fleur', name: 'Fleur', jersey: 'turkoois', team: 'zwart', number: 62, style: 'klimmer', mass: 62, ftp: 275, sprint: 760, stamina: 17, cda: 0.27, jump: 1.08, skin: 0xc68642, helmet: 0x14b8c4 },
  { id: 'kees', name: 'Kees', jersey: 'zwart', team: 'zwart', number: 75, style: 'rouleur', mass: 78, ftp: 325, sprint: 820, stamina: 22, cda: 0.31, jump: 0.95, skin: 0xffdbac, helmet: 0x23252c },
  { id: 'noor', name: 'Noor', jersey: 'paars', team: 'rood', number: 83, style: 'klimmer', mass: 58, ftp: 262, sprint: 700, stamina: 16, cda: 0.26, jump: 1.1, skin: 0xe0ac69, helmet: 0x7b2cbf },
  { id: 'daan', name: 'Daan', jersey: 'roze', team: 'oranje', number: 96, style: 'allround', mass: 71, ftp: 298, sprint: 860, stamina: 19, cda: 0.3, jump: 1.0, skin: 0xffdbac, helmet: 0xe83e8c },
  { id: 'yara', name: 'Yara', jersey: 'lime', team: 'zwart', number: 108, style: 'sprinter', mass: 68, ftp: 285, sprint: 930, stamina: 19, cda: 0.29, jump: 1.0, skin: 0x8d5524, helmet: 0x8ac926 },
  { id: 'tibo', name: 'Tibo', jersey: 'marine', team: 'blauw', number: 119, style: 'rouleur', mass: 76, ftp: 315, sprint: 830, stamina: 21, cda: 0.3, jump: 0.97, skin: 0xc68642, helmet: 0xf2f2f2 },
];

// Fietsmodellen (public/models/bikes/<id>.glb, gebouwd met
// tools/bikes/build_bikes.py); elke variant hieronder tint er één in zijn kleur.
export const BIKE_MODELS = {
  cinelli: 'Classic racer',
  giant: 'Aero racer',
  hardtail: 'Hardtail MTB',
  fullsus: 'Full-suspension MTB',
  cx: 'Cyclocross bike',
};

// 9 fietsen: 4 racefietsen + 2 veldritfietsen + 3 mountainbikes.
// mass = gewicht (kg), aero = luchtweerstandsfactor (×cda van de renner),
// crr = rolweerstand, jump = sprongkracht-factor, paveGrip = hoe goed hij
// over kasseien rolt (0..1; bepaalt de extra rolweerstand, zie physics.js), model = sleutel in BIKE_MODELS.
export const BIKES = [
  {
    id: 'rosso', name: 'Rosso Corsa', type: 'race', model: 'cinelli', color: 0xd62828,
    mass: 7.4, aero: 0.97, crr: 0.0042, jump: 0.95, paveGrip: 0.45,
    stats: { Light: 4, Aero: 4, Cobbles: 2, Jump: 2 },
  },
  {
    id: 'bleu', name: 'Équipe Bleu', type: 'race', model: 'giant', color: 0x1e50c8,
    mass: 7.6, aero: 0.92, crr: 0.004, jump: 0.95, paveGrip: 0.45,
    stats: { Light: 3, Aero: 4, Cobbles: 2, Jump: 2 },
  },
  {
    id: 'blanc', name: 'Blanc Classique', type: 'race', model: 'cinelli', color: 0xeceff4,
    mass: 6.8, aero: 1.0, crr: 0.0042, jump: 1.0, paveGrip: 0.5,
    stats: { Light: 5, Aero: 3, Cobbles: 2, Jump: 2 },
  },
  {
    id: 'jaune', name: 'Maillot Machine', type: 'race', model: 'giant', color: 0xffd600,
    mass: 7.2, aero: 0.94, crr: 0.004, jump: 0.95, paveGrip: 0.45,
    stats: { Light: 4, Aero: 4, Cobbles: 2, Jump: 2 },
  },
  {
    id: 'veldrit', name: 'Mud Missile', type: 'cx', model: 'cx', color: 0xc23b22,
    mass: 8.4, aero: 1.0, crr: 0.0055, jump: 1.12, paveGrip: 0.74,
    stats: { Light: 3, Aero: 3, Cobbles: 3, Jump: 3 },
  },
  {
    id: 'zand', name: 'Sand Hare', type: 'cx', model: 'cx', color: 0xf2efe6,
    mass: 8.2, aero: 1.0, crr: 0.0053, jump: 1.14, paveGrip: 0.72,
    stats: { Light: 4, Aero: 3, Cobbles: 3, Jump: 3 },
  },
  {
    id: 'forest', name: 'Forest Fury', type: 'mtb', model: 'hardtail', color: 0x2e7d32,
    mass: 11.8, aero: 1.12, crr: 0.0065, jump: 1.3, paveGrip: 0.85,
    stats: { Light: 2, Aero: 2, Cobbles: 4, Jump: 4 },
  },
  {
    id: 'oranje', name: 'Oranje Boven', type: 'mtb', model: 'fullsus', color: 0xf77f00,
    mass: 13.2, aero: 1.14, crr: 0.007, jump: 1.24, paveGrip: 0.85,
    stats: { Light: 1, Aero: 2, Cobbles: 4, Jump: 4 },
  },
  {
    id: 'peak', name: 'Purple Peak', type: 'mtb', model: 'fullsus', color: 0x7b2cbf,
    mass: 13.6, aero: 1.16, crr: 0.0072, jump: 1.36, paveGrip: 0.88,
    stats: { Light: 1, Aero: 1, Cobbles: 5, Jump: 5 },
  },
];

export const bikeById = (id) => BIKES.find((b) => b.id === id) ?? BIKES[0];
