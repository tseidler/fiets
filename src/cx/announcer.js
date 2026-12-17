// Speaker bij de veldrit via de spraaksynthese van de browser (gratis, werkt
// offline, kan namen en afstanden live uitspreken; klinkt wel als een
// computerstem). Voorkeur: een Vlaamse stem, anders Nederlands.
// Prioriteit: een belangrijke zin (finish, val, laatste ronde) onderbreekt
// een minder belangrijke; tussen gewone zinnen zit altijd wat stilte.

const GAP = 3.5; // s minimaal tussen twee gewone zinnen

export class Announcer {
  constructor() {
    this.synth = typeof window !== 'undefined' ? window.speechSynthesis : null;
    this.voice = null;
    this.quietT = 0;
    this.curPrio = -1;
    this.on = localStorage.getItem('fiets.speaker') !== 'uit';
    if (!this.synth) return;
    const pick = () => {
      const vs = this.synth.getVoices();
      this.voice = vs.find((v) => /nl[-_]BE/i.test(v.lang)) || vs.find((v) => /^nl/i.test(v.lang)) || null;
    };
    pick();
    this.synth.addEventListener?.('voiceschanged', pick);
  }

  toggle() {
    this.on = !this.on;
    localStorage.setItem('fiets.speaker', this.on ? 'aan' : 'uit');
    if (!this.on) this.synth?.cancel();
    return this.on;
  }

  update(dt) {
    this.quietT = Math.max(0, this.quietT - dt);
  }

  // prio: 0 = opvulling, 1 = gewoon, 2 = belangrijk (onderbreekt).
  say(text, prio = 1) {
    if (!this.on || !this.synth || !this.voice) return false;
    const busy = this.synth.speaking || this.synth.pending;
    if (busy && prio <= this.curPrio) return false;
    if (!busy && prio < 2 && this.quietT > 0) return false;
    if (busy) this.synth.cancel();
    const u = new SpeechSynthesisUtterance(text);
    u.voice = this.voice;
    u.lang = this.voice.lang;
    u.rate = prio >= 2 ? 1.12 : 1.05;
    u.pitch = 1.05;
    u.volume = 1;
    u.onend = () => { this.curPrio = -1; };
    this.curPrio = prio;
    this.synth.speak(u);
    this.quietT = GAP + text.length * 0.06;
    return true;
  }

  stop() {
    this.synth?.cancel();
  }
}

// Mobiel (iOS): spraak mag pas na een tik; een lege zin binnen die tik
// "ontgrendelt" hem voor later.
export function unlockSpeech() {
  try {
    const s = window.speechSynthesis;
    if (s) s.speak(new SpeechSynthesisUtterance(''));
  } catch { /* geen spraak */ }
}
