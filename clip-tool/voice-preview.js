// The video is the transport clock. Audition the same local voice filters used at export.
const VoicePreview = (() => {
  const audio = new Audio();
  let graph, signature = "", request, timer, baked = 1, main = 1, gain = 1, ranges = [];
  let ready = false, playing = false, pendingPlay = false, blocked = false, buffering = false;
  let nativeLevel = -1, alignOnStart = true, lastCorrection = -Infinity;
  const message = text => { const el = $("#voice-status"); el.textContent = text; el.removeAttribute("title"); };
  function original(level) {
    const v = V();
    if (level === nativeLevel) return;
    if (level > 1 && !graph) {
      const c = new AudioContext(), g = c.createGain();
      c.createMediaElementSource(v).connect(g);
      g.connect(c.destination);
      graph = {c, g};
      if (c.state === "suspended") c.resume().catch(()=>{});
    }
    nativeLevel = level;
    if (graph) {
      graph.g.gain.value = level;
      if (v.volume !== 1) v.volume = 1;
    } else if (v.volume !== level) {
      v.volume = level;
    }
  }
  function dry() {
    audio.muted = true;
    if (!audio.paused) audio.pause();
    playing = false;
    alignOnStart = true;
    const t = V().currentTime;
    original(!SourceRuler.inspecting() && ranges.some(r => r.s <= t && t < r.e) ? gain : main);
  }
  function clear() {
    signature = "";
    clearTimeout(timer);
    request?.abort();
    ready = false;
    blocked = false;
    pendingPlay = false;
    dry();
    if (audio.hasAttribute("src")) {
      audio.removeAttribute("src");
      audio.load();
    }
    message("");
  }
  function sync() {
    const v = V();
    if (!ready || blocked || !signature || v.paused || v.ended || v.seeking || v.muted ||
        buffering || HIST || PLANV || PANEL || SourceRuler.inspecting()) {
      dry();
      return;
    }
    const near = PLAY?.R[PLAY.k] && ranges[PLAY.k]?.s === PLAY.R[PLAY.k][0]
      ? ranges[PLAY.k].offset : audio.currentTime;
    if (gain > baked) { dry(); return; }
    const at = editedAt(ranges, v.currentTime, near);
    if (at < 0 || at >= audio.duration) { dry(); return; }
    if (audio.playbackRate !== v.playbackRate) audio.playbackRate = v.playbackRate;
    // Finish a seek and start the audio clock before correcting drift again.
    // Repeatedly seeking a paused decoder can otherwise keep it paused forever.
    const now = performance.now(), delta = Math.abs(audio.currentTime - at);
    if (!audio.seeking && (alignOnStart || (playing && now - lastCorrection > 500 && delta > .12))) {
      alignOnStart = false;
      if (delta > .025) {
        audio.muted = true;
        original(gain);
        lastCorrection = now;
        audio.currentTime = at;
      }
    }
    if (audio.seeking || audio.readyState < 2) {
      audio.muted = true;
      original(gain);
      return;
    }
    if (audio.paused && !pendingPlay) {
      const key = signature;
      pendingPlay = true;
      audio.play().catch(err => {
        if (key === signature && err.name !== "AbortError") {
          blocked = true;
          dry();
          message("Voice preview paused · press Play to retry");
        }
      }).finally(()=>{ if (key === signature) pendingPlay = false; });
    }
    if (playing && !audio.paused) {
      audio.volume = Math.min(1, gain / baked);
      original(0);
      audio.muted = false;
    }
  }
  function input() {
    const values = [$("#main-volume").value, $("#vol").value];
    if (values.some(v=>v === "" || !Number.isFinite(Number(v)))) return;
    main = Math.min(500, Math.max(0, Number(values[0]))) / 100;
    gain = values.reduce((a, v)=>a * Math.min(500, Math.max(0, Number(v))) / 100, 1);
    if (gain > baked) dry();
    else if (!playing) original(gain);
    sync();
  }
  function save(el, action) {
    if (!CUR) return;
    if (el.value === "" || !Number.isFinite(el.valueAsNumber)) { refresh(); return; }
    const percent = Math.min(500, Math.max(0, el.valueAsNumber));
    el.value = percent;
    return decide(action, {value:percent / 100}).catch(()=>refresh());
  }
  function refresh() {
    const row = D.p.decisions[CUR] || {};
    $("#main-volume-label").hidden = !!D.p.batch;
    $("#main-volume").value = +(100 * (D.p.main_volume ?? 1)).toFixed(4);
    $("#vol").value = +(100 * (row.vol ?? 1)).toFixed(4);
    main = D.p.main_volume ?? 1;
    gain = main * (row.vol ?? 1);
    let offset = 0;
    ranges = flow(CUR).map(({s,e}) => {
      const range = {s,e,offset};
      offset += e - s;
      return range;
    });
    const needed = gain > 0 && D.p.has_audio !== false && ranges.length && (row.level_speech || gain > 1);
    const key = needed ? JSON.stringify([OUT, CUR, D.p.source, SETSRC, ranges, !!row.level_speech, Math.max(1,gain)]) : "";
    if (key === signature) { sync(); return; }
    clear();
    if (!needed) return;
    signature = key;
    const project = OUT, name = CUR;
    const controller = new AbortController();
    request = controller;
    message(row.level_speech ? "Preparing leveled speech…" : "Preparing boosted audio…");
    timer = setTimeout(async () => {
      try {
        const response = await fetch("/api/voice-preview?" + new URLSearchParams({out:project, clip:name}),
          {signal:controller.signal, cache:"no-store"});
        const data = await response.json();
        if (!response.ok || data.error) throw Error(data.error || "Voice preview unavailable");
        if (controller.signal.aborted) return;
        baked = data.baked_gain;
        audio.muted = true;
        audio.src = "/api/voice-audio?" + new URLSearchParams({out:project, key:data.key});
        audio.load();
      } catch (err) {
        if (!controller.signal.aborted) {
          dry();
          message("Voice preview unavailable · playing original audio");
          $("#voice-status").title = err.message;
        }
      }
    }, 120);
  }
  function install() {
    const v = V();
    audio.preload = "auto";
    const showMute = () => {
      const button = $("#mute");
      button.textContent = v.muted ? "🔇" : "🔊";
      button.setAttribute("aria-pressed", String(v.muted));
    };
    showMute();
    v.addEventListener("volumechange", showMute);
    audio.addEventListener("canplay", ()=>{ if (signature) { ready = true; message(""); sync(); } });
    audio.addEventListener("playing", ()=>{ playing = true; sync(); });
    audio.addEventListener("seeked", sync);
    audio.addEventListener("waiting", ()=>{ playing = false; audio.muted = true; original(gain); });
    audio.addEventListener("error", ()=>{
      if (!signature || !audio.hasAttribute("src")) return;
      ready = false; dry(); message("Voice preview unavailable · playing original audio");
    });
    for (const ev of ["seeked","volumechange","ratechange","pause","ended"]) v.addEventListener(ev,sync);
    for (const ev of ["seeking","waiting","stalled"]) v.addEventListener(ev,()=>{
      if (ev === "stalled" && v.readyState >= 3) return;
      buffering = true;
      dry();
    });
    for (const ev of ["playing","canplay","seeked"]) v.addEventListener(ev,()=>{ buffering = false; sync(); });
    v.addEventListener("play", ()=>{
      blocked = false;
      if (graph?.c.state === "suspended") graph.c.resume().catch(()=>{});
      sync();
    });
    window.addEventListener("pagehide", clear);
  }
  return {install, input, save, refresh, sync, clear};
})();
