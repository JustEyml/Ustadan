// Səs funksiyaları: oxuma (TTS) və danışığı mətnə çevirmə (brauzerin SpeechRecognition-u, az-AZ).
const Voice = (() => {
  let audio = null;

  function pickVoice() {
    const voices = speechSynthesis.getVoices();
    // Azərbaycan səsi adətən yoxdur; türk səsi azərbaycanca mətni ən anlaşıqlı oxuyur.
    for (const lang of ["az", "tr", "ru"]) {
      const v = voices.find(v => v.lang && v.lang.toLowerCase().startsWith(lang));
      if (v) return v;
    }
    return null;
  }

  function stop() {
    stopped = true;
    if (audio) { audio.pause(); audio = null; }
    if (window.speechSynthesis) speechSynthesis.cancel();
  }

  // Türk/rus səsi Azərbaycan hərflərini tanımır: ə, x, q-nu ən yaxın səslərə çeviririk ki, oxunsun.
  function forVoice(text, lang) {
    if (lang.startsWith("az")) return text;
    if (lang.startsWith("tr")) {
      return text.replace(/ə/g, "e").replace(/Ə/g, "E").replace(/x/g, "h").replace(/X/g, "H")
                 .replace(/q/g, "g").replace(/Q/g, "G");
    }
    return text;
  }

  function sentences(text) {
    // Chrome uzun mətni yarıda kəsə bilir: cümlə-cümlə oxuyuruq
    return text.match(/[^.!?]+[.!?]*/g)?.map(s => s.trim()).filter(Boolean) || [text];
  }

  async function browserSpeak(text) {
    if (!window.speechSynthesis) return;
    const v = pickVoice();
    const lang = v ? v.lang.toLowerCase() : "tr-tr";
    for (const part of sentences(text)) {
      if (stopped) return;
      await new Promise(res => {
        const u = new SpeechSynthesisUtterance(forVoice(part, lang));
        if (v) { u.voice = v; u.lang = v.lang; } else { u.lang = "tr-TR"; }
        u.rate = 0.9;
        u.onend = res; u.onerror = res;
        speechSynthesis.speak(u);
      });
    }
  }

  let stopped = false;
  let serverOk = true;  // server səsi işləmirsə hər dəfə gözləməyək

  // Mətni oxuyur, bitəndə Promise qaytarır. Əvvəl serverdəki az-AZ neural səsini (Microsoft) sınayır.
  async function speak(text) {
    stop();
    stopped = false;
    if (serverOk) {
      try {
        const r = await fetch("/api/tts?text=" + encodeURIComponent(text));
        if (r.status === 200) {
          const url = URL.createObjectURL(await r.blob());
          if (stopped) return;
          audio = new Audio(url);
          const played = await new Promise(res => {
            audio.onended = () => res(true); audio.onerror = () => res(false);
            audio.play().catch(() => res(false));
          });
          if (played || stopped) return;
        } else if (r.status === 204) {
          serverOk = false; setTimeout(() => serverOk = true, 60000);
        }
      } catch (e) { /* offline: brauzer səsinə keç */ }
    }
    await browserSpeak(text);
  }

  // Səs fayllarını əvvəlcədən hazırlayır ki, düyməni basanda gözləmə olmasın
  async function prefetch(texts) {
    for (const t of texts) {
      try { const r = await fetch("/api/tts?text=" + encodeURIComponent(t)); if (r.status !== 200) return; } catch (e) { return; }
    }
  }

  const Rec = window.SpeechRecognition || window.webkitSpeechRecognition;

  // Mikrofon düyməsini danışığı mətnə çevirən düyməyə çevirir.
  function attachMic(button, onText, lang = "az-AZ") {
    if (!Rec) { button.title = "Bu brauzer səs tanımanı dəstəkləmir (Chrome istifadə edin)"; button.disabled = true; return; }
    let rec = null;
    button.addEventListener("click", () => {
      if (rec) { rec.stop(); return; }
      rec = new Rec();
      rec.lang = lang; rec.interimResults = false; rec.continuous = true;
      rec.onresult = e => {
        let t = "";
        for (let i = e.resultIndex; i < e.results.length; i++) if (e.results[i].isFinal) t += e.results[i][0].transcript + " ";
        if (t.trim()) onText(t.trim());
      };
      rec.onend = () => { rec = null; button.classList.remove("on"); };
      rec.onerror = () => { rec = null; button.classList.remove("on"); };
      button.classList.add("on");
      rec.start();
    });
  }

  if (window.speechSynthesis) speechSynthesis.onvoiceschanged = () => {};
  return { speak, stop, attachMic, prefetch };
})();

// Azərbaycan sıra şəkilçisi: 1-ci, 3-cü, 6-cı, 9-cu, 10-cu, 40-cı
function ordinal(n) {
  const units = { 1: "ci", 2: "ci", 3: "cü", 4: "cü", 5: "ci", 6: "cı", 7: "ci", 8: "ci", 9: "cu" };
  const tens = { 1: "cu", 2: "ci", 3: "cu", 4: "cı", 5: "ci", 6: "cı", 7: "ci", 8: "ci", 9: "cı" };
  return `${n}-${n % 10 ? units[n % 10] : (tens[Math.floor(n / 10) % 10] || "cü")}`;
}
