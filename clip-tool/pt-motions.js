let motionChoices = null, motionChoice = "", motionDraft = null, motionFetch = 0, motionFocus = "";
const clipSounds = new TemplateSoundPlayer();
const motionNodes = new Map(), motionFonts = new Map();
let motionPlacementLive = null, motionPlacementSaving = null;
let motionWordChoice = "", motionWordLive = null, motionWordSaving = false;
const motionWordAxes = [["x","X offset",-100,100],["y","Y offset",-100,100],["scale","Scale",10,300]];

function currentMotionPlacement(item) {
  const draft=Adjustment.override("motion",item.id);if(draft)return {...item.placement,...draft};
  return motionPlacementLive?.data === D && motionPlacementLive.item === item ? motionPlacementLive.placement : item.placement;
}

async function browseMotions() {
  const request = ++motionFetch;
  const choices = await api("/api/motions");
  if (request !== motionFetch) return;
  tileCache.clear();
  motionChoices = choices;
  if (!choices.some(m => m.id === motionChoice)) motionChoice = choices[0]?.id || "";
  if (D && CUR && featureIsOpen("motions")) drawFeature("motions");
}
function motionCard() {
  const applied = D.motions?.[CUR] || [];
  const tiles=(motionChoices||[]).map((m,i)=>`<button type="button" class="template-tile" data-tile="${i}" aria-pressed="${m.id===motionChoice}" onclick="chooseTile(this)"><span class="tile-stage" aria-hidden="true"></span><span>${esc(m.name)}</span></button>`).join("");
  const ready = motionChoice && D.words.length;
  const capacity = motionChoices?.find(x=>x.id===motionChoice)?.wordLimit;
  return `<div class="pt-motions"><h4>My Templates</h4><div class="template-grid" role="group" aria-label="Motion templates">${tiles}</div>
    <div class="row"><button onclick="browseMotions()">Refresh My Templates</button></div>
    ${motionChoices && !motionChoices.length ? '<p class="mu">Save a template in Creation to see it here.</p>' : ""}
    <p class="mu">${D.words.length ? `From the playhead, use up to ${capacity || 4} spoken word${capacity === 1 ? "" : "s"}.` : "Generate word timings in Transcript to place an animation."}</p>
    <div class="row"><button ${ready?"":"disabled"} onclick="useMotion(true)">Preview</button>
    <button class="go" ${ready?"":"disabled"} onclick="useMotion(false)">Add at playhead</button></div>
    ${SEL && ready ? '<button onclick="useMotion(false,true)">Use selected words instead</button>' : ""}
    ${applied.map(placementCard).join("")}</div>`;
}
function placementCard(m,i) {
  const selected = m.id === motionFocus;
  const fields = selected && m.fields.length ? `<form onsubmit="event.preventDefault();saveMotionText(${i},this)">
    ${m.fields.map((f,j)=>`<label>Text${m.fields.length>1 ? " "+(j+1) : ""}<textarea data-field="${esc(f.key)}" rows="2">${esc(f.text)}</textarea></label>`).join("")}
    <div class="row"><button type="submit">Save text</button><button type="button" onclick="resetMotionText(${i})" ${Object.keys(m.overrides || {}).length?"":"disabled"}>Use transcript text</button></div></form>` : "";
  const status = m.error || (m.span ? mt(m.ranges[0][0])+" · "+(m.span[1]-m.span[0]).toFixed(2)+" s" : "Outside current cut");
  return `<div class="placement ${selected?"chosen":""}"><b>${esc(m.name)}</b> · ${esc(status)}
    ${fields || `<div class="mu">${esc(m.fields.map(f=>f.text).filter(Boolean).join(" "))}</div>`}
    ${selected && m.anchor ? motionPlacementForm(m,i) : ""}
    ${selected && m.wordControls?.length ? motionWordEditor(m,i) : ""}
    <div class="row">${m.anchor ? `<button onclick="focusMotion(${i},true)">${selected?"Zoom to layer":"Edit animation"}</button>` : ""}
    <button onclick="moveMotion(${i})">Move to playhead</button><button onclick="removeMotion(${i})">Remove</button></div></div>`;
}
function motionPlacementForm(item, i) {
  const placement = currentMotionPlacement(item);
  const fields = [["x","X",0,100],["y","Y",0,100],["scale","Scale",10,300]];
  return `<div id="motion-placement" data-index="${i}">
    <div class="scrs">${fields.map(([key,label,min,max]) => {
      const value = +(placement[key]*100).toFixed(2);
      return `<div class="scr" data-placement-key="${key}" data-v="${value}" data-min="${min}" data-max="${max}"
        data-decimals="2" data-live="previewOverallMotion" data-save="saveOverallMotion"
        title="Drag to adjust or click to type"><span>${label}</span><b>${value}%</b></div>`;
    }).join("")}</div>
    <div class="row"><button type="button" onclick="saveMotionDefault(${i})"
      title="Copy position and size to animations using this template. Keep timing." data-bulk>Apply to all</button></div></div>`;
}
function readMotionPlacement(panel) {
  return {...D.motions[CUR][+panel.dataset.index].placement,...Object.fromEntries([...panel.querySelectorAll("[data-placement-key]")]
    .map(field => [field.dataset.placementKey, +field.dataset.v / 100]))};
}
function previewOverallMotion() {
  if (motionPlacementSaving) return;
  const panel = this.closest("#motion-placement");
  const item = D.motions[CUR][+panel.dataset.index];
  motionPlacementLive = {data:D,item,placement:readMotionPlacement(panel)};
  paintMotions();
}
function saveOverallMotion() {
  const panel = this.closest("#motion-placement");
  return saveMotionPlacement(D.motions[CUR][+panel.dataset.index],readMotionPlacement(panel));
}
function saveMotionDefault(i) {
  const item = D.motions[CUR][i];
  return saveMotionPlacement(item,currentMotionPlacement(item),true);
}
async function saveMotionPlacement(item, placement, makeDefault = false) {
  if (motionPlacementSaving) return;
  const action = makeDefault ? "motionplacementdefault" : "motionplacement";
  const panel = $("#motion-placement");
  if (panel) panel.inert = true;
  motionPlacementSaving = decide(action,{id:item.id,placement});
  try {
    await motionPlacementSaving;
    say(makeDefault ? "Position and size applied to matching animations" : "Animation placement saved");
  } catch (error) {
    say(error.message);
  } finally {
    motionPlacementSaving = null;
    motionPlacementLive = null;
    if (panel) panel.inert = false;
    if (featureIsOpen("motions")) drawFeature("motions");
    paintMotions();
  }
}
function motionWordEditor(item, i) {
  const words = item.wordControls, word = words.find(word => word.key === motionWordChoice) || words[0];
  return `<div class="motion-word-editor">
    <label>Word placement <select onchange="pickMotionWord(${i},this.value)">
      ${words.map((entry,j) => `<option value="${entry.key}" ${entry === word ? "selected" : ""}>${j+1}. ${esc(entry.text)}</option>`).join("")}
    </select></label>
    <div id="motion-word-controls">${motionWordControls(item,word,i)}</div></div>`;
}
function motionWordControls(item, word, i) {
  return `<div class="scrs">${motionWordAxes.map(([axis,label,min,max]) =>
    `<div class="scr" data-axis="${axis}" data-word-index="${i}" data-word-key="${word.key}"
      data-v="${word.placement[axis]}" data-min="${min}" data-max="${max}" data-live="previewMotionWord" data-save="submitMotionWord"
      title="Drag to adjust or click to type"><span>${label}</span><b>${word.placement[axis]}%</b></div>`).join("")}</div>
    <div class="row">
      <label>Color <input type="color" value="${/^#[0-9a-f]{6}$/i.test(word.color) ? word.color : "#ffffff"}"
        oninput="previewWordColor(${i},'${word.key}',this.value)" onchange="saveMotionWord(${i},'${word.key}',{color:this.value})"></label>
      <label>Blend <select onchange="saveMotionWord(${i},'${word.key}',{blend:this.value})">
        <option value="normal" ${word.blend === "normal" ? "selected" : ""}>Normal</option>
        <option value="difference" ${word.blend === "difference" ? "selected" : ""}>Difference</option>
      </select></label>
    </div>
    <button type="button" onclick="saveMotionWord(${i},'${word.key}',null)" ${item.wordPlacements?.[word.key] ? "" : "disabled"}>Reset word adjustments</button>`;
}
function pickMotionWord(i,key) {
  const item = D.motions[CUR][i];
  const word = item.wordControls.find(word => word.key === key);
  if (!word) return;
  motionWordChoice = key;
  $("#motion-word-controls").innerHTML = motionWordControls(item,word,i);
  const piece = Number(key.split(".")[0]), time = brollPreviewTime(flow(CUR),V().currentTime);
  const layers = item.layers.filter(layer => layer.clipWordPiece === piece);
  if (!layers.some(layer => time >= layer.t0 && time < layer.t1) && layers.length) {
    const {t0,t1} = layers[0];
    const at = t0 + (t1-t0)*.65;
    const fragment = motionFragments(flow(CUR),at,t1)[0];
    if (fragment) { V().pause(); PLAY = null; V().currentTime = fragment[0]; paintMotions(); }
  }
}
function previewMotionWord() {
  const item = D.motions[CUR][+this.dataset.wordIndex];
  const key = this.dataset.wordKey;
  const placement = Object.fromEntries([...$("#motion-word-controls").querySelectorAll("[data-axis]")]
    .map(control => [control.dataset.axis,+control.dataset.v]));
  motionWordLive = {item,key,placement};
  paintMotions();
}
function submitMotionWord() {
  const draft = motionWordLive;
  const i = +this.dataset.wordIndex;
  if (draft && draft.item === D.motions[CUR][i] && draft.key === this.dataset.wordKey) {
    saveMotionWord(i,draft.key,draft.placement);
  }
}
function previewWordColor(i, key, color) {
  motionWordLive = {item:D.motions[CUR][i],key,placement:{color}};
  paintMotions();
}
async function saveMotionWord(i,key,placement) {
  if (motionWordSaving) return;
  motionWordChoice = key;
  const controls = $(".motion-word-editor");
  if (controls) controls.inert = true;
  motionWordSaving = true;
  try {
    await decide("motionwordplacement",{id:D.motions[CUR][i].id,key,placement});
  } catch (error) {
    say(error.message);
  } finally {
    motionWordSaving = false;
    motionWordLive = null;
    if (controls) controls.inert = false;
    if (featureIsOpen("motions")) drawFeature("motions");
    paintMotions();
  }
}
function previewWordLayer(item, layer) {
  if (motionWordLive?.item !== item) return layer;
  const [piece,index] = motionWordLive.key.split(".").map(Number);
  if (layer.clipWordPiece !== piece) return layer;
  const words = layer.words || MOCORE.words(layer.text);
  if (!words[index]) return layer;
  const wordStyles = [...(layer.wordStyles || [])];
  wordStyles[index] = {...wordStyles[index],...motionWordLive.placement};
  return {...layer,wordStyles};
}
function focusMotion(i, zoom, source, stay=false) {
  const m = D.motions[CUR][i];
  if (m.id !== motionFocus) {
    motionPlacementLive = null;
    motionWordLive = null;
    motionWordChoice = "";
  }
  motionFocus = m.id;Adjustment.pick("motion",m.id);
  Styles.setTarget("motion/"+m.id);
  if (zoom && m.ranges.length) {
    const [a,b] = m.ranges.find(([s,e])=>s<=source && source<e) || m.ranges[0];
    const pad = Math.max(.5,(b-a)*.5);
    VIEW = [Math.max(0,a-pad),Math.min(D.p.duration,b+pad)];
  }
  dTab("motions"); drawStrip();
  if (m.ranges.length) {
    const video = V(); video.pause(); PLAY = null;
    if(!stay)video.currentTime = source ?? m.ranges[0][0];
    paintMotions();
  }
}
function saveMotionText(i,form) {
  const m = D.motions[CUR][i], changes = {};
  for (const el of form.querySelectorAll("[data-field]")) {
    const f = m.fields.find(f=>f.key===el.dataset.field);
    if (el.value !== f.text) changes[f.key] = el.value;
  }
  if (Object.keys(changes).length) return decide("motiontext",{id:m.id,changes});
}
function resetMotionText(i) {
  const m = D.motions[CUR][i];
  return decide("motiontext",{id:m.id,changes:Object.fromEntries(Object.keys(m.overrides || {}).map(k=>[k,null]))});
}
function removeMotion(i) { motionDraft=null; return decide("motionremove", {id:D.motions[CUR][i].id}); }
function moveMotion(i, playhead=V().currentTime) {
  motionDraft=null;
  return decide("motionmove",{id:D.motions[CUR][i].id,playhead});
}
async function useMotion(preview, selected=false) {
  if (!motionChoice || (selected && !SEL)) return;
  const data=D, clip=CUR, template=motionChoice, request={clip,template};
  if (selected) Object.assign(request,{first:Math.min(SEL.a,SEL.b),last:Math.max(SEL.a,SEL.b)});
  else request.playhead=V().currentTime;
  if (!preview && !selected && Number.isFinite(PLAY?.returnAt) && motionDraft?.clip===clip) {
    request.playhead=PLAY.returnAt;
    V().pause(); PLAY=null; V().currentTime=request.playhead;
  }
  const serial=++motionFetch;
  motionDraft=null;
  if (!preview) {
    const updated = await decide("motionadd",request);
    const added = updated.motions?.[clip]?.at(-1);
    if (CUR===clip && added) { motionFocus=added.id;Adjustment.pick("motion",added.id); drawFeature("motions"); drawStrip(); }
    return;
  }
  const result=await api("/api/motionpreview",request);
  if (serial!==motionFetch || D!==data || CUR!==clip || !featureIsOpen("motions") || motionChoice!==template) return;
  motionDraft={...result,clip};
  playRanges(result.item.ranges);
  PLAY.returnAt=request.playhead;
  paintMotions();
}
function motionFragments(segments, start, end) {
  let offset = 0;
  const ranges = [];
  for (const seg of segments) {
    const past = offset+seg.e-seg.s, x=Math.max(start,offset), y=Math.min(end,past);
    if (y>x) ranges.push([seg.s+x-offset,seg.s+y-offset,x,y]);
    offset=past;
  }
  return ranges;
}
let motionDrag = null, savingMotionTiming = false;
function drawMotionStrip(a,b) {
  const lane=$("#motionstrip"), items=D.motions?.[CUR] || [], segments=flow(CUR);
  if (items.length) lane.hidden=false;
  lane.innerHTML=items.flatMap((m,i)=>{
    if ((!m.layers.length && !m.sounds?.length) || !m.span) return [];
    const dragging=motionDrag?.id===m.id, [start,end]=dragging ? motionDrag.span : m.span;
    const fragments = dragging ? motionFragments(segments,start,end) : m.blocks;
    return fragments.filter(([s,e])=>s<b && e>a).map(([s,e,t,past])=>{
      const left=(Math.max(a,s)-a)/(b-a)*100, width=(Math.min(b,e)-Math.max(a,s))/(b-a)*100;
      const narrow=width*lane.clientWidth/100<20, active=m.id===motionFocus;
      const grip=side=>`<u data-edge="${side}" title="Drag animation ${side}"></u>`;
      return `<button data-transform-ref="${esc(Adjustment.ref('motion',m.id))}" data-i="${i}" data-time="${t}" data-source="${s}" data-narrow="${narrow}" aria-label="${esc(m.name)}" style="left:${left}%;width:${width}%;z-index:${active?1:0}" title="${esc(m.name)} · ${narrow?"Click to zoom and trim":"Drag to move. Drag either edge to trim."}">${esc(m.name)}${!narrow && s>=a && Math.abs(t-start)<.001 ? grip("start") : ""}${!narrow && e<=b && Math.abs(past-end)<.001 ? grip("end") : ""}</button>`;
    });
  }).join("");
  lane.hidden=lane.previousElementSibling.hidden=!lane.childElementCount;
  lane.onpointerdown=beginMotionDrag;
  lane.onclick=ev=>{
    if (ev.detail!==0) return;
    const button=ev.target.closest("button"); if(button) focusMotion(+button.dataset.i,false,undefined,true);
  };
}
function beginMotionDrag(ev) {
  const lane=ev.currentTarget, bar=ev.target.closest("button[data-i]");
  if (!bar || ev.button!==0 || savingMotionTiming || motionDrag) return;
  ev.preventDefault(); ev.stopPropagation();
  const idx=+bar.dataset.i, m=D.motions[CUR][idx], c=CUR, segments=flow(c);
  const [a,b]=VIEW || [0,D.p.duration], box=lane.getBoundingClientRect(), near=+bar.dataset.time;
  const pos=e=>editedAt(segments,a+(e.clientX-box.left)*(b-a)/box.width,near,true);
  const initial=pos(ev), x=ev.clientX, [start,end]=m.span, len=end-start, min=Math.min(.1,len);
  const total=segments.reduce((s,v)=>s+v.e-v.s,0), edge=ev.target.dataset.edge || "move";
  const drag=motionDrag={id:m.id,span:[start,end]}, pid=ev.pointerId;
  let moved=false;
  lane.setPointerCapture(pid);
  lane.onpointermove=e=>{
    if(e.pointerId!==pid || (!moved && Math.abs(e.clientX-x)<3)) return;
    moved=true; const delta=pos(e)-initial;
    if(edge==="start") drag.span=[clamp(start+delta,0,end-min),end];
    else if(edge==="end") drag.span=[start,clamp(end+delta,start+min,total)];
    else {const t=clamp(start+delta,0,Math.max(0,total-len));drag.span=[t,t+len];}
    drawMotionStrip(a,b);
    lane.title=(drag.span[1]-drag.span[0]).toFixed(2)+" s";
  };
  const finish=async e=>{
    if(e.pointerId!==pid) return;
    lane.onpointerup=lane.onpointermove=lane.onpointercancel=lane.onlostpointercapture=null;
    if(lane.hasPointerCapture(pid)) lane.releasePointerCapture(pid);
    motionDrag=null; lane.title="";
    if(CUR!==c) return;
    drawMotionStrip(a,b);
    if(e.type!=="pointerup") return;
    if(!moved) return focusMotion(idx,false,undefined,true);
    motionFocus=m.id; savingMotionTiming=true;
    try { await decide("motiontiming",{clip:c,id:m.id,t:drag.span[0],dur:drag.span[1]-drag.span[0],edge}); }
    catch(err){say(err.message);}
    finally{savingMotionTiming=false;}
  };
  lane.onpointerup=lane.onpointercancel=lane.onlostpointercapture=finish;
}
function clipMotionFonts(files) {
  for (const name of files.filter(Boolean)) {
    if (motionFonts.has(name)) continue;
    const url = 'url("/api/motionfont?font=' + encodeURIComponent(name) + '")';
    motionFonts.set(name, Promise.all(["f:" + name, name.replace(/\.\w+$/, "")].map(async family => {
      const face = await new FontFace(family,url).load();
      document.fonts.add(face);
    })).then(paintMotions).catch(() => {}));
  }
}
function motionWordPasses(layer) {
  const isolated = (layer.wordStyles || []).flatMap((style,i) =>
    style && ((style.blend && style.blend !== (layer.blend || "normal")) || (layer.grad && style.color)) ? [i] : []);
  return isolated.length ? ["base", ...isolated] : [null];
}

function paintMotions() {
  const overlay = document.getElementById("motion-overlay");
  if (!overlay) return;
  const show = D && CUR && detailAllowed("motions") && !SourceRuler.inspecting() && !$("#C").classList.contains("setup");
  const draft = show && motionDraft?.clip === CUR && featureIsOpen("motions") ? motionDraft : null;
  const items = show ? [...(D.motions?.[CUR] || []), ...(draft ? [draft.item] : [])] : [];
  const active = new Set(), grip = $("#motion-placement-grip");
  grip.hidden = true;
  const video = V();
  const cueTime = show ? brollPreviewTime(flow(CUR),video.currentTime) : -1;
  clipSounds.sync(items.flatMap(item => item.layers), cueTime,
    show && !HIST && !PLANV && !PANEL && !video.paused && !video.muted && !video.seeking, "t0", "t1", 1, video.playbackRate);
  if (items.length) {
    const v = V(), stage = overlay.parentElement;
    const [vw,vh] = ScreenEdit.output();
    const scale = Math.min(stage.clientWidth/vw, stage.clientHeight/vh);
    const W = vw*scale, H = vh*scale;
    Object.assign(overlay.style,{width:W+"px",height:H+"px",left:(stage.clientWidth-W)/2+"px",top:(stage.clientHeight-H)/2+"px"});
    const t = cueTime;
    let order = 0;
    for (const item of items) for (const L of item.layers) {
      if (L.type === "sound" || t < L.t0 || t >= L.t1) continue;
      const layer = previewWordLayer(item,L), placement = currentMotionPlacement(item);
      const definitions = item === draft?.item ? draft.defs : D.motion_defs;
      const def = definitions?.[L.anim];
      if (item !== draft?.item && item.id === motionFocus && featureIsOpen("motions") && v.paused) {
        grip.hidden = false;
        grip.style.left = clamp(placement.x*W,13,Math.max(13,W-13))+"px";
        grip.style.top = clamp(placement.y*H,13,Math.max(13,H-13))+"px";
      }
      let nodes = motionNodes.get(L);
      if (!nodes) { nodes = new Map(); motionNodes.set(L,nodes); }
      motionWordPasses(layer).forEach(pass => {
        let e = nodes.get(pass);
        if (!e) {
          const frame = document.createElement("div"); frame.className = "pt-frame";
          e = document.createElement("div"); e.className = "pt-layer";
          frame.appendChild(e); overlay.appendChild(frame); nodes.set(pass,e);
        }
        e.dataset.motionId=item.id||"";active.add(e);
        const frame = e.parentElement;
        placeClipMotion(frame,item.anchor,placement,W,H);
        if (def?.sceneFonts && e._sceneFonts !== def.sceneFonts) { clipMotionFonts(def.sceneFonts); e._sceneFonts = def.sceneFonts; }
        const painted = pass === null ? layer : {...layer,wordPass:pass};
        drawTemplateMotion(painted,e,t,H,{W,kt:t-L.t0,tot:L.t1-L.t0,sel:false,playing:!v.paused},def,clipMotionFonts,say);
        STICK.place(L,e,L.stickChain || [],t-L.t0,W,H,id=>definitions?.[id],clipMotionFonts);
        frame.style.filter=graphicLook("motion/"+item.id,Styles.recipe("motion/"+item.id));
        const blend = layer.wordStyles?.[pass]?.blend || L.blend;
        frame.style.mixBlendMode = ({difference:"difference",add:"plus-lighter",screen:"screen",lighten:"lighten",multiply:"multiply",darken:"darken"})[blend] || "normal";
        frame.style.zIndex = String(++order);
      });
    }
  }
  for (const [layer,nodes] of motionNodes) {
    for (const [pass,e] of nodes) if (!active.has(e)) {
      for (const key of ["_tl","_kf","_out"]) e[key]?.kill();
      e._motionBox?._asset?.pause?.(); e.parentElement.remove(); nodes.delete(pass);
    }
    if (!nodes.size) motionNodes.delete(layer);
  }
}

function beginMotionPlacementDrag(event) {
  if (event.button !== 0 || motionPlacementSaving) return;
  const grip = event.currentTarget, item = D.motions?.[CUR]?.find(m=>m.id===motionFocus);
  if (!item) return;
  event.preventDefault();
  const data = D, clip = CUR, pid = event.pointerId, box = grip.parentElement.getBoundingClientRect();
  const initial = currentMotionPlacement(item), x0 = event.clientX, y0 = event.clientY;
  const panel = $("#motion-placement");
  let placement = initial;
  grip.setPointerCapture(pid);
  grip.onpointermove = e => {
    if (e.pointerId !== pid || data !== D || clip !== CUR || item.id !== motionFocus) return;
    const position = (start, delta, size) => Math.round(clamp(start + delta/size,0,1)*10000)/10000;
    placement = {...initial,x:position(initial.x,e.clientX-x0,box.width),y:position(initial.y,e.clientY-y0,box.height)};
    motionPlacementLive = {data,item,placement};
    if (panel) for (const key of ["x","y"]) {
      scrSet(panel.querySelector(`[data-placement-key="${key}"]`), placement[key]*100);
    }
    paintMotions();
  };
  const finish = e => {
    if (e.pointerId !== pid) return;
    grip.onpointermove = grip.onpointerup = grip.onpointercancel = grip.onlostpointercapture = null;
    if (grip.hasPointerCapture(pid)) grip.releasePointerCapture(pid);
    if (D !== data || CUR !== clip || motionFocus !== item.id) return;
    if (e.type === "pointerup" && (placement.x !== initial.x || placement.y !== initial.y)) {
      saveMotionPlacement(item,placement);
    } else {
      motionPlacementLive = {data,item,placement:initial};
      if (featureIsOpen("motions")) drawFeature("motions");
      paintMotions();
    }
  };
  grip.onpointerup = grip.onpointercancel = grip.onlostpointercapture = finish;
}

const tileCache=new Map();
let tileObserver, tileDisposers=[];
function chooseTile(button){
  motionChoice=motionChoices[+button.dataset.tile].id;motionDraft=null;
  drawFeature();paintMotions();
}
function clearTiles(){
  tileObserver?.disconnect();
  for(const dispose of tileDisposers)dispose();
  tileDisposers=[];
}
function mountTiles(){
  tileObserver=new IntersectionObserver(entries=>{
    for(const entry of entries)if(entry.isIntersecting){
      tileObserver.unobserve(entry.target);mountTile(entry.target).catch(err=>{entry.target.title=err.message;});
    }
  });
  for(const button of document.querySelectorAll("[data-tile]"))tileObserver.observe(button);
}
async function mountTile(button){
  const choice=motionChoices[+button.dataset.tile], stage=button.querySelector(".tile-stage");
  if(!tileCache.has(choice.id))tileCache.set(choice.id,api("/api/template-tile?id="+encodeURIComponent(choice.id)).catch(e=>{tileCache.delete(choice.id);throw e;}));
  const {duration,pieces,defs}=await tileCache.get(choice.id);
  if(!button.isConnected)return;
  const W=stage.clientWidth,H=stage.clientHeight;
  const visuals=pieces.filter(p=>p.type!=="sound"&&!p.sound), nodes=visuals.map(()=>stage.appendChild(document.createElement("i")));
  for(const def of Object.values(defs))if(def.sceneFonts)clipMotionFonts(def.sceneFonts);
  let raf=0;
  const draw=(t,playing)=>visuals.forEach((p,i)=>{
    const el=nodes[i],on=t>=p.t0 && t<p.t1;el.hidden=!on;
    if(!on){el._motionBox?._asset?.pause?.();return;}
    drawTemplateMotion(p,el,t,H,{W,kt:t-p.t0,tot:p.t1-p.t0,sel:false,playing},defs[p.anim],clipMotionFonts,say);
    STICK.place(p,el,p.stickChain||[],t-p.t0,W,H,id=>defs[id],clipMotionFonts);
  });
  const hero=Math.min(duration-.01,Math.max(.01,...visuals.map(p=>Math.min(p.t1-.01,p.t0+(p.d||.5)))));
  function stop(){cancelAnimationFrame(raf);raf=0;draw(hero,false);}
  function play(){
    if(raf||matchMedia("(prefers-reduced-motion: reduce)").matches)return;
    const start=performance.now();
    const frame=t=>{if(!button.isConnected)return;draw((t-start)/1000%duration,true);raf=requestAnimationFrame(frame);};
    raf=requestAnimationFrame(frame);
  }
  button.onpointerenter=button.onfocus=play;
  button.onpointerleave=button.onblur=stop;
  stop();if(button.matches(":hover,:focus-visible"))play();
  tileDisposers.push(()=>{cancelAnimationFrame(raf);for(const el of nodes){for(const k of ["_tl","_out","_kf"])el[k]?.kill();el._motionBox?._asset?.pause?.();}});
}
