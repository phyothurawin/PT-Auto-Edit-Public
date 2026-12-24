// Shared Clip and Batch transport. PLAY describes a run through source-time ranges.
// Only runs started in Selected Parts participate in the repeat queue.
const TimelinePlayback = (() => {
  const repeatModes = ["off", "all", "one"];
  const scope=typeof location!=="undefined" && new URLSearchParams(location.search).has("batchItem")?"Batch":"Clip";
  const modeKey="pt"+scope+"PlaybackMode";
  const autoKey="pt"+scope+"AutoPlay", repeatKey="pt"+scope+"Repeat";
  const followKey="pt"+scope+"FollowPlayhead";
  let auto = false, repeat = "off", followHead=false;
  try {
    followHead = localStorage.getItem(followKey)==="on";
    auto = (localStorage.getItem(autoKey) ?? localStorage.getItem("ptTimelineAutoPlay")) === "on";
    const saved = localStorage.getItem(repeatKey) ?? localStorage.getItem("ptTimelineRepeat");
    if (repeatModes.includes(saved)) repeat = saved;
  } catch {}

  function setFollowHead(enabled){
    followHead=enabled;
    try{localStorage.setItem(followKey,enabled?"on":"off");}catch{}
  }
  function lastMode(){
    try{return localStorage.getItem(modeKey)==="whole"?"whole":"sel";}catch{return "sel";}
  }
  function setMode(mode){
    MODE=mode;
    try{localStorage.setItem(modeKey,mode);}catch{}
  }
  function controls() {
    const a = $("#timeline-autoplay"), loop = $("#timeline-loop");
    a.setAttribute("aria-pressed", String(auto));
    a.setAttribute("aria-label", "Auto Play " + (auto ? "on" : "off"));
    a.setAttribute("aria-description",auto ? "Play on Next or Previous and keep playing after a seek" : "Moving the playhead pauses playback");
    loop.dataset.repeat = repeat;
    loop.disabled = MODE === "whole";
    loop.setAttribute("aria-label", "Loop " + repeat);
    loop.setAttribute("aria-description",loop.disabled ? "Loop is available in Selected Parts" :
      "Loop " + repeat + " · Click for Loop " + repeatModes[(repeatModes.indexOf(repeat) + 1) % repeatModes.length]);
    $("#timeline-selected").setAttribute("aria-pressed", String(MODE === "sel"));
    $("#timeline-whole").setAttribute("aria-pressed", String(MODE === "whole"));
  }
  function toggleAuto() {
    auto = !auto;
    try { localStorage.setItem(autoKey, auto ? "on" : "off"); } catch {}
    controls();
  }
  function cycleLoop() {
    if (MODE === "whole") return;
    repeat = repeatModes[(repeatModes.indexOf(repeat) + 1) % repeatModes.length];
    try { localStorage.setItem(repeatKey, repeat); } catch {}
    controls();
  }
  const resumeOnSeek = () => auto && !V().paused && !V().ended;
  const rangesFor = c => flow(c).filter(x => x.e > x.s).map(x => [x.s,x.e]);
  function runVideo() {
    V().play().catch(error => {
      if (error.name === "AbortError") return;
      PLAY = null;
      say(error.name === "NotAllowedError" ? "Press Play to continue playback." : error.message);
    });
  }
  function selected(time = V().currentTime, seek = false) {
    SourceRuler.leave();
    ++parkVersion; ++frameNavigation;
    setMode("sel");
    controls();
    const R = rangesFor(CUR);
    if (!R.length) { PLAY = null; V().pause(); return; }
    let k = R.findIndex(([start,end]) => start <= time && time < end);
    if (k < 0 && seek) {
      // Source times may be out of order in a manually assembled clip.
      for (let i = 0; i < R.length; i++)
        if (R[i][0] >= time && (k < 0 || R[i][0] < R[k][0])) k = i;
      if (k < 0) { V().currentTime = time; finishSelected(); return; }
    }
    if (k < 0) k = 0;
    PLAY = {R,k,selected:true};
    V().currentTime = time >= R[k][0] && time < R[k][1] ? time : R[k][0];
    runVideo();
  }
  function whole() {
    SourceRuler.leave();
    ++parkVersion; ++frameNavigation;
    setMode("whole"); PLAY = null; controls(); runVideo();
  }
  function resumeAt(time) {
    // Invalidate any pending frame-accurate park or frame-step result.
    ++parkVersion; ++frameNavigation;
    time = Math.max(0, Math.min(D.p.duration, time));
    if (MODE === "sel") { selected(time, true); return; }
    SourceRuler.leave(); PLAY = null; V().currentTime = time;
    if (time < D.p.duration) runVideo(); else V().pause();
  }
  // Explicit navigation may start from pause. Ordinary scrubbing only resumes an active run.
  function startClip(mode) {
    const first = rangesFor(CUR)[0];
    if (!first) { PLAY=null; V().pause(); return; }
    if (mode === "whole") {
      SourceRuler.leave();
      V().currentTime = Math.max(0, first[0]);
      whole();
    } else selected(-1);
  }
  function navigate(c) {
    selectClip(c);
    if (auto && CUR === c) startClip(MODE);
  }
  function nextClip() {
    const ordered = names().map(c => {
      const parts = rangesFor(c);
      return {c, first:parts.reduce((t,r) => Math.min(t,r[0]), Infinity)};
    }).sort((a,b) => a.first - b.first);
    const start = ordered.findIndex(row => row.c === CUR);
    for (let n = 1; n <= ordered.length; n++) {
      const row = ordered[(start+n) % ordered.length];
      if (inc(row.c) && Number.isFinite(row.first)) return row.c;
    }
    return null;
  }
  function finishSelected() {
    PLAY = null;
    V().pause();
    if (MODE !== "sel" || repeat === "off") return;
    if (repeat === "all") {
      if (D.p.batch && typeof parent.batchLoopTarget === "function") {
        const target = parent.batchLoopTarget(OUT);
        if (!target) return;
        if (target !== OUT) { parent.batchLoopTo(OUT,target); return; }
      } else {
        const next = nextClip();
        if (next === null) return;
        if (next !== CUR) selectClip(next,true);
      }
    }
    selected(-1);
  }
  function advance(ended = false) {
    const run = PLAY, v = V();
    if (!run || (ended ? !v.ended : v.paused || v.seeking || v.currentTime < run.R[run.k][1])) return;
    if (run.k + 1 < run.R.length) {
      const start = run.R[++run.k][0];
      v.currentTime = Math.max(0,start);
      if (ended) runVideo();
    } else if (run.selected) {
      finishSelected();
    } else {
      PLAY = null; v.pause();
      if (Number.isFinite(run.returnAt)) v.currentTime = run.returnAt;
    }
  }
  function batchScrub(lane) {
    let drag = null, consumed = false;
    lane.addEventListener("pointerdown", e => {
      if (!e.isPrimary || e.button !== 0 || e.target.closest("u")) return;
      e.preventDefault();
      drag = {id:e.pointerId,resume:resumeOnSeek()};
      consumed = false;
      Adjustment.pick("main");
      lane.setPointerCapture(e.pointerId);
      parkAt(timelineTime(e.clientX));
    });
    lane.addEventListener("pointermove", e => {
      if (drag?.id === e.pointerId) parkAt(timelineTime(e.clientX));
    });
    function finish(e) {
      if (drag?.id !== e.pointerId) return;
      const resume = drag.resume;
      drag = null;
      if (e.type === "pointerup") {
        consumed = true;
        if (resume) resumeAt(timelineTime(e.clientX));
        else parkTimelineAt(e.clientX);
      }
      if (lane.hasPointerCapture(e.pointerId)) lane.releasePointerCapture(e.pointerId);
    }
    for (const event of ["pointerup","pointercancel","lostpointercapture"]) lane.addEventListener(event,finish);
    lane.addEventListener("click", e => {
      if (consumed && e.detail) { consumed = false; e.stopImmediatePropagation(); }
    },true);
  }
  return {navigate,startClip,stepMode:()=>auto?MODE:null,followsHead:()=>followHead,setFollowHead,lastMode,controls,toggleAuto,cycleLoop,resumeOnSeek,selected,whole,resumeAt,advance,batchScrub};
})();
