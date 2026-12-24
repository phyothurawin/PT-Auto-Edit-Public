// Keep the solo player mounted while the rest of the inspector redraws.
const LocalMusic = (() => {
  let committing=null;
  const drafts = new Map();
  const styles = {focus:"Soft keys", pulse:"Tech pulse", ambient:"Ambient"};
  const clipKey = (clip=CUR) => JSON.stringify([OUT,clip]);
  const length = () => Math.round(flow(CUR).reduce((n,s) => n+s.e-s.s, 0)*24000);
  const label = track => track && styles[track.split("-")[1]];
  const player = () => document.getElementById("local-music-player");
  const pause = () => player()?.pause();

  function current() {
    const key = clipKey();
    if (!drafts.has(key)) drafts.set(key,{style:dec(CUR).local_music?.split("-")[1] || "focus"});
    return drafts.get(key);
  }
  function choose(style) {
    current().style = style;
    sync();
  }
  async function prepare(draft, track) {
    const out=OUT, clip=CUR, frames=length(), key=clipKey();
    draft.pending=true;
    draft.error="";
    draft.attempt=JSON.stringify([track,frames]);
    sync();
    try {
      const res = await fetch("/api/local-music",{method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({out,clip,style:draft.style,track})});
      const data = await res.json();
      if (!res.ok || data.error) throw new Error(data.error || "Music generation failed.");
      Object.assign(draft,{track:data.track,frames:data.frames,forLength:frames});
    } catch (err) {
      draft.error=err.message;
    } finally {
      draft.pending=false;
      if (key===clipKey()) sync();
    }
  }
  function generate() {
    const d=current();
    if (!d.pending) prepare(d,null);
  }
  function sync() {
    if (!D || !CUR || !D.p.resolved[CUR] || HIST || PANEL || PLANV || !featureIsOpen("music")) {
      pause();
      return;
    }
    const d=current(), frames=length(), track=d.track || dec(CUR).local_music;
    const ready=!!track && d.track===track && d.forLength===frames;
    if (track && !ready && frames>0 && !d.pending && !d.error && d.attempt!==JSON.stringify([track,frames])) {
      prepare(d,track);
      return;
    }
    const lab=document.getElementById("local-music-lab");
    lab.setAttribute("aria-busy",String(!!d.pending));
    for (const button of lab.querySelectorAll("[data-music-style]")) {
      const on=button.dataset.musicStyle===d.style;
      button.classList.toggle("on",on);
      button.setAttribute("aria-pressed",String(on));
      button.disabled=!!d.pending;
    }
    const gen=document.getElementById("music-generate");
    gen.disabled=!!d.pending || frames<=0;
    gen.textContent=d.pending?"Generating…":track?"Generate another":"Generate locally";
    document.getElementById("local-music-progress").hidden=!d.pending;
    document.getElementById("local-music-state").textContent=d.error ||
      (d.pending?"Rendering on this computer…":ready?`${label(track)} · ${(d.frames/24000).toFixed(1)} s · ${dec(CUR).local_music===track && !dec(CUR).music_off ? "Added to this clip" : "Preview only. Add to include in export."}`:
        frames>0?"":"Keep a segment to generate music.");
    document.getElementById("local-music-try").hidden=!ready || !!d.pending;
    const audio=player();
    if (!ready || d.pending) { pause(); return; }
    const url="/api/local-music-audio?"+new URLSearchParams({out:OUT,track,frames:d.frames});
    if (audio.getAttribute("src")!==url) { pause(); audio.src=url; }
  }
  function pendingPreview(clip) {
    const draft=drafts.get(clipKey(clip));
    return draft?.track && !draft.pending && (dec(clip).local_music!==draft.track || dec(clip).music_off);
  }
  async function apply(all,clip=CUR) {
    const d=drafts.get(clipKey(clip));
    if (committing || !d?.track || d.pending) return;
    pause();
    committing=decide("localmusic",{clip,track:d.track,all});
    try { await committing; } finally { committing=null; }
  }
  return {sync,choose,generate,apply,label,pause,pendingPreview,settled:()=>committing};
})();
