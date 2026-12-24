// Timing is always measured from the first retained frame of the assembled Short.
const Covers = (() => {
  const iconSlots=["icon","icon2","icon3"],artSlots=[...iconSlots,"image"];
  let loadedKey="",loaded=null,pendingKey="",pending=null;
  const configured=c=>!!(dec(c).cover?.enabled??D.p.cover_default?.enabled);
  const second=c=>!!(dec(c).cover?.at_one_second??D.p.cover_default?.at_one_second);
  const enabled=c=>!!(D && c && D.p.mode==="vertical" && (D.p.batch || D.saved_covers?.[c]) && (configured(c) || second(c)));
  const selection=()=>JSON.stringify([OUT,CUR]);
  let previewClip=null;
  const key=()=>JSON.stringify([OUT,CUR,D?.cover_revision]);
  const plan=()=>loaded && loadedKey===key()?loaded:null;
  function activate(){
    previewClip=selection();
  }
  function mount(){
    const box=$("#cover-options"),open=featureIsOpen("cover"),id=selection();
    if(!open){
      if(box.hasChildNodes())box.replaceChildren();
      box.dataset.key="";
      if(!CUR || !enabled(CUR)){paint();return;}
      previewClip=id;
    }
    if(!CUR)return;
    const current=key();
    function display(){
      if(featureIsOpen("cover") && box.dataset.key!==current){
        box.innerHTML=controls();box.dataset.key=current;
      }
    }
    if(plan()){display();return Promise.resolve(true);}
    if(pendingKey===current)return pending;
    if(open){box.textContent="Loading cover…";box.dataset.key="";}
    pendingKey=current;
    pending=api("/api/cover-plan?"+new URLSearchParams({out:OUT,clip:CUR})).then(data=>{
      if(current!==key() || (!featureIsOpen("cover") && previewClip!==id))return false;
      loaded=data;loadedKey=current;display();paintOpening();paintCaptions();return true;
    }).catch(error=>{
      if(current===key() && featureIsOpen("cover")){
        box.textContent=error.message+" ";
        const retry=document.createElement("button");retry.textContent="Retry";retry.onclick=mount;box.append(retry);
      }
      return false;
    }).finally(()=>{if(pendingKey===current)pendingKey="";});
    return pending;
  }
  let isOpening=false;
  function opening(t){
    const p=plan();
    if(!p || !enabled(CUR) || t<0)return false;
    if(p.cfg.enabled && t<p.end)return true;
    const fps=D.p.fps||30, index=Math.floor(fps+1e-7);
    return p.cfg.at_one_second && p.pick_end>1 && Math.floor(t*fps+1e-7)===index;
  }
  function clipTime() {
    if(!CUR || !D)return -1;
    return brollPreviewTime(flow(CUR),V().currentTime);
  }
  function paint() {
    const ink=$("#cover-ink"),fade=$("#cover-fade");
    if(!ink || !fade)return false;
    const p=plan(), enabled=p && Covers.enabled(CUR) && !$("#C").classList.contains("setup");
    if(!enabled && !isOpening && ink.hidden && fade.hidden)return false;
    const wasOpening=isOpening;
    const t=enabled ? clipTime() : -1;
    isOpening=enabled && opening(t);
    const shading=enabled && p.cfg.enabled && !isOpening && t>=0 && p.cfg.darkness>0 && p.cfg.reach>0 && p.cfg.keep_fade;
    ink.hidden=!isOpening;fade.hidden=!shading;
    if(!isOpening && !wasOpening && !shading)return false;
    const st=ink.parentElement;
    const [ow,oh]=D?.screen_output || [1080,1920];
    const scale=Math.min(st.clientWidth/ow,st.clientHeight/oh);
    const w=ow*scale,h=oh*scale,x=(st.clientWidth-w)/2,y=(st.clientHeight-h)/2;
    if(!isOpening && !shading)return false;
    function place(el,left,top,width,height){
      Object.assign(el.style,{left:(x+left*w)+"px",top:(y+top*h)+"px",width:(width*w)+"px",height:(height*h)+"px"});
    }
    if(isOpening){
      place(ink,0,0,1,1);
      const u=thumb(CUR);
      if(ink.dataset.url!==u){ink.dataset.url=u;ink.src=u;}
    }
    if(shading){
      const strength=p.cfg.darkness/100,reach=p.cfg.reach;
      const gradient='linear-gradient(to bottom,'+[0,.25,.5,.75,1].map(k=>'rgba(0,0,0,'+(strength*(1-k*k*(3-2*k)))+') '+k*reach+'%').join(',')+')';
      place(fade,0,0,1,1);
      if(p.scope==="camera"){
        const src=V().currentTime;
        const cameras=(dec(CUR).source_views||[]).filter(v=>v.kind==="camera" && !v.hidden && v.start<=src && src<v.end);
        fade.style.background="none";
        while(fade.children.length>cameras.length)fade.lastElementChild.remove();
        for(const [i,v] of cameras.entries()){
          const rect=fade.children[i] || fade.appendChild(document.createElement("i"));
          const cw=v.crop.w*D.p.width,ch=v.crop.h*D.p.height, k=Math.min(ow/cw,oh/ch)*v.scale;
          const bw=cw*k/ow*(v.stretchX??1),bh=ch*k/oh*(v.stretchY??1);
          Object.assign(rect.style,{position:"absolute",left:(v.x-bw/2)*100+"%",top:(v.y-bh/2)*100+"%",
            width:bw*100+"%",height:bh*100+"%",background:gradient});
        }
      }else{
        if(fade.childElementCount)fade.replaceChildren();
        fade.style.background=gradient;
      }
    }
    return isOpening;
  }

  const set=value=>decide("cover",{clip:CUR,out:OUT,value});
  let timingWrite=Promise.resolve();
  function timing(value,all=false){
    const clip=CUR,out=OUT;
    const write=timingWrite.catch(()=>{}).then(()=>decide("coversecond",{clip,out,value,all}));
    timingWrite=write.catch(()=>{});
    write.then(result=>{
      if(!all || out!==OUT || !result?.cover_timing)return;
      const {clips,locked,missing,short}=result.cover_timing;
      const notes=[`One-second cover ${value?"on":"off"} for ${clips} ${clips===1?"Short":"Shorts"}.`];
      if(locked)notes.push(`${locked} locked.`);
      if(short)notes.push(`${short} too short.`);
      if(missing)notes.push(`${missing} need covers. Use Preview Covers → Generate Cover.`);
      say(notes.join(" "));
    },error=>{if(out===OUT)say(error.message);});
    return write;
  }
  function thumb(c) {
    // The server validates the source, cuts, grades and media against its export cache key.
    return "/api/cover-thumb?"+new URLSearchParams({out:OUT,clip:c,v:String(D.cover_revision)});
  }
  const captures=new Map();
  function capture(original=false){
    const id=selection();
    if(captures.has(id) || !plan())return captures.get(id);
    if(!plan().pick_end)return say("Add kept footage to this Short first.");
    const job=saveFrame(original).finally(()=>captures.delete(id));
    captures.set(id,job);
    return job;
  }
  async function saveFrame(original){
    const video=V(),project=OUT,clip=CUR,cfg=plan().cfg;
    if(video.readyState<1 || !Number.isFinite(video.currentTime))return say("Load the recording in the timeline first.");
    video.pause();
    const source=video.currentTime,near=clipTime(),request={out:project,clip,source,near:Math.max(0,near),id:crypto.randomUUID()};
    const current=()=>project===OUT && clip===CUR && video===V() && video.paused && Math.abs(source-video.currentTime)<.0001;
    const box=$("#cover-options"),meter=box.querySelector("progress");
    const status=box.querySelector("[data-capture-status]");
    const buttons=[...box.querySelectorAll("[data-capture],[data-original],.cover-adjust")];
    function progress(text){if(status)status.textContent=text;}
    buttons.forEach(b=>b.disabled=true);meter.hidden=false;
    try{
      await CoverPreviewFrame.waitForPicture(video);
      if(!current())return;
      let value;
      if(!original){
        progress("Capturing preview…");
        if(!SourceRuler.inspecting()){layFrame();tick();layBlur();}
        try{
          let blob;
          try { blob=await CoverPreviewFrame.picture(current); }
          catch(error){
            if(error.name==="SecurityError" || error.name==="EncodingError")
              throw new CoverPreviewFrame.OriginalRequired("The browser could not read this picture.");
            throw error;
          }
          if(!blob)return;
          const query=new URLSearchParams({out:project,clip,source});
          const result=await fetch("/api/cover-preview-frame?"+query,{method:"POST",body:blob});
          const data=await result.json();
          if(!result.ok || data.error)throw Error(data.error || "Could not save the preview picture.");
          value={...data,frame:Math.max(0,near)};
        }catch(error){
          if(!(error instanceof CoverPreviewFrame.OriginalRequired))throw error;
          progress("Rendering this effect from the original…");
        }
      }
      if(!value && current()){
        if(original)progress("Loading original frame…");
        await window.prepareToolSwitch();
        if(!current())return;
        if(original && near>=0 && !dec(clip).link_covers?.length){
          value={snapshot:null,capture:null,source_time:null,manual_frame:true,frame:near};
        }else{
          value={...await api("/api/cover-capture",request),frame:Math.max(0,near),manual_frame:true};
        }
      }
      if(value){
        progress("Saving cover…");
        // Patch only the exposure. The server merges existing artwork and timing,
        // pins the new picture and records one undoable manual edit.
        const frame={...value,snapshot:null,manual_frame:true};
        if(cfg.auto_icons && !cfg.manual_icons)for(const slot of iconSlots)frame[slot]=cfg[slot];
        const edit={out:project,clip,manual:true,value:frame};
        if(project===OUT)await decide("cover",edit);
        else await api("/api/decide",{action:"cover",...edit});
        if(project===OUT && clip===CUR && featureIsOpen("cover")){
          await mount();
          if(project===OUT && clip===CUR && activePanel==="cover")restoreVideoPanel();
        }
      }
    }catch(error){if(project===OUT && clip===CUR)say(error.message);}
    finally{buttons.forEach(b=>b.disabled=false);meter.hidden=true;progress("");}
  }
  function controls(){
    const p=plan();if(!p)return "";
    const active=(enabled(CUR) || D.saved_covers?.[CUR]) && p.end>0;
    return `<section class="tsec short-cover"><div class="cover-header">
      <div class="cover-tile">
      ${active?`<img src="${esc(thumb(CUR))}" alt="Current cover" decoding="async" onload="this.closest('.cover-header').querySelector('[data-preview-status]').hidden=true" onerror="this.closest('.cover-header').querySelector('[data-preview-status]').textContent='Preview unavailable. Open Adjust cover to check the frame.'">`:'<span>Aa</span>'}</div>
      <div><h4>Shorts cover</h4><label><input type="checkbox" ${p.cfg.enabled?"checked":""} onchange="Covers.set({enabled:this.checked})"> Show on first 3 frames</label>
      <div class="row"><label><input type="checkbox" data-second-cover ${p.cfg.at_one_second?"checked":""} onchange="Covers.timing(this.checked)"> Add cover frame at 1 second</label>
      <button type="button" title="Copy only this timing setting. Each unlocked Short uses its own cover." onclick="Covers.timing(this.parentElement.querySelector('input').checked,true)" data-bulk>Apply timing to all</button></div>
      ${active?'<small role="status" data-preview-status>Preparing preview…</small>':!D.p.batch && !D.saved_covers?.[CUR]?'<small>No cover yet. Capture a frame or use Preview Covers.</small>':""}
      <div class="cover-actions"><button type="button" class="go cover-adjust" onclick="Covers.expand()">Adjust cover</button>
      <button type="button" data-capture onclick="Covers.capture()" title="Save this frame directly to the cover. Undo to restore the previous one.">Capture current frame</button>
      <details class="cover-capture-menu"><summary aria-label="More capture options" title="More capture options">⋯</summary>
      <button type="button" data-original onclick="this.closest('details').open=false;Covers.capture(true)">Capture from original</button></details></div>
      <div class="cover-actions">
      <button type="button" aria-label="Back five timeline frames" title="Back 5 frames" onclick="stepSourceFrame(-5)">&laquo;</button>
      <button type="button" aria-label="Previous timeline frame" title="Previous frame (Left arrow)" onclick="stepSourceFrame(-1)">&lsaquo;</button>
      <button type="button" aria-label="Next timeline frame" title="Next frame (Right arrow)" onclick="stepSourceFrame(1)">&rsaquo;</button>
      <button type="button" aria-label="Forward five timeline frames" title="Forward 5 frames" onclick="stepSourceFrame(5)">&raquo;</button>
      </div><progress hidden aria-label="Capturing timeline frame"></progress><small role="status" data-capture-status></small>
      </div></div>
      <div class="row"><button onclick="Covers.applyAll()" data-bulk title="Copy cover styling, position and size while keeping each frame and timing">Apply to all</button><button data-cover-preview onclick="Covers.gallery()">Preview Covers</button></div></section>`;
  }

  function resizeStudio(dlg){
    const handle=dlg.querySelector("[data-cover-resize]"),key="ptCoverStudioSize";
    function size(w,h){
      if(!Number.isFinite(w)||!Number.isFinite(h))return;
      dlg.style.width="clamp(min(480px,96vw),"+Math.round(w)+"px,96vw)";
      dlg.style.height="clamp(min(350px,94dvh),"+Math.round(h)+"px,94dvh)";
    }
    function remember(){
      try{localStorage.setItem(key,JSON.stringify([dlg.offsetWidth,dlg.offsetHeight]));}catch{}
    }
    function reset(){
      dlg.style.removeProperty("width");dlg.style.removeProperty("height");
      try{localStorage.removeItem(key);}catch{}
    }
    try{const saved=JSON.parse(localStorage.getItem(key));if(Array.isArray(saved))size(...saved);}catch{}
    let drag=null;
    handle.onpointerdown=e=>{
      if(!e.isPrimary || e.button!==0)return;
      e.preventDefault();handle.setPointerCapture(e.pointerId);
      drag={x:e.clientX,y:e.clientY,w:dlg.offsetWidth,h:dlg.offsetHeight};
    };
    handle.onpointermove=e=>{
      if(!drag)return;
      // A centered dialog grows outwards on both sides of its center.
      size(drag.w+2*(e.clientX-drag.x),drag.h+2*(e.clientY-drag.y));
    };
    handle.onlostpointercapture=()=>{if(drag){drag=null;remember();}};
    handle.ondblclick=reset;
    handle.onkeydown=e=>{
      if(e.key==="Home"){e.preventDefault();e.stopPropagation();reset();return;}
      const delta={ArrowLeft:[-24,0],ArrowRight:[24,0],ArrowUp:[0,-24],ArrowDown:[0,24]}[e.key];
      if(!delta)return;
      e.preventDefault();e.stopPropagation();size(dlg.offsetWidth+delta[0],dlg.offsetHeight+delta[1]);remember();
    };
  }

  function expand(initial={},review=null){
    const sourcePlan=review?.plan??plan();
    if(!sourcePlan?.pick_end)return say("Add kept footage to this Short first.");
    if(document.querySelector(".cover-studio"))return;
    const hostProject=OUT,clip=review?.clip??CUR,project=review?.project??OUT;
    const originalTitle=review?.title??rawTitle(clip);
    async function save(action,body){
      if(project===OUT)return decide(action,{out:project,clip,...body});
      await api("/api/decide",{action,out:project,clip,...body});
      if(OUT===hostProject)await window.refreshBatchWords();
    }
    const draft={...JSON.parse(JSON.stringify(sourcePlan.cfg)),...initial};
    if(initial.capture)draft.snapshot=null;
    const fps=review?.fps||D.p.fps||30, last=Math.ceil(sourcePlan.pick_end*fps-1e-7)-1;
    const frameCache=new Map(),limits=new Map();
    let readyLayers=review?.layers,importing=false;
    let dragArtwork=false,activeIcon="icon",activeLine="line1";

    let selected="speaker", shapes={}, images={}, scene=null, generation=0, pending=false, saving=false, sheetKey="";
    const dlg=document.createElement("dialog");dlg.className="cover-studio";
    dlg.setAttribute("aria-label","Shorts cover editor");dlg.tabIndex=-1;
    dlg.innerHTML=`<header><h3>${review?esc(originalTitle):"Shorts cover"}</h3><span>${review && !sourcePlan.cfg.enabled?"Cover PNG":"First 3 frames"}</span><button type="button" data-help aria-label="Cover adjustment help" aria-expanded="false">?</button><button data-cancel aria-label="Close without saving">×</button></header>
      <div class="cover-help" data-help-panel hidden>
      <p>Choose a word under Headline emphasis. Select a layer to adjust its position, scale or appearance. Shift- or Ctrl-click to select more layers.</p>
      <p>Title lines keep their spacing automatically. To layer words on this cover, turn on Allow manual title overlap and drag a line. Turn it off to restore spacing. Use Overall adjustment to move the lettering and icons together. Add Icon or + fills the next free slot. Add Image places a separate layer that stays put when the group moves. Select an icon or image to replace or remove it. Use Dark fade to improve contrast. Drag the lower-right corner to resize the editor. Double-click it to restore its original size. Click ${review?"Save":"Okay"} to keep your changes.</p>
      <p>Use the arrows under the picture to move one or five frames. The left and right arrow keys move one frame. Capture current frame uses the paused preview without its title or captions. Camera and screen become one picture. Use ⋯ → Capture from original for a source-quality cover or separate camera adjustments when available. The arrows load neighboring source frames.</p></div>
      <main><div class="cover-workspace" data-render-controls><canvas width="540" height="960" aria-label="Cover preview. Drag a layer to move it."></canvas>
      <div class="cover-step"><button data-step="-5" aria-label="Back five frames" title="Back 5 frames">&laquo;</button><button data-step="-1" aria-label="Previous cover frame" title="Back 1 frame">&lsaquo;</button><output></output><button data-step="1" aria-label="Next cover frame" title="Forward 1 frame">&rsaquo;</button><button data-step="5" aria-label="Forward five frames" title="Forward 5 frames">&raquo;</button></div></div>
      <aside><section class="cover-icon-panel" data-render-controls aria-label="Icons and image">
      <input type="file" data-icon-file accept=".png,.webp,.jpg,.jpeg" hidden><div class="cover-actions"><button type="button" class="cover-add-icon" data-add>Add Icon</button><button type="button" data-add-image>Add Image</button><button type="button" data-replace>Replace</button><button type="button" data-remove aria-label="Remove selected artwork" title="Remove selected artwork"><svg aria-hidden="true" viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M3 6h18M9 6V3h6v3M6 7l1 14h10l1-14M10 9v9m4-9v9"/></svg></button></div>
      <div class="cover-icon-slots"><div class="cover-parts" data-parts></div><button type="button" data-add-next aria-label="Add another icon" title="Add another icon">+</button></div>
      <div data-icon-controls><div class="cover-fields" data-icon-scale></div><details><summary>Layer adjustments</summary><div class="cover-fields" data-icon-fields></div></details></div>
      <details data-icon-source><summary>Icon source</summary><button type="button" data-inherit>Use title icon</button></details></section>
      <details open data-headline><summary>Headline emphasis</summary><label>Cover text<input type="text" data-cover-text placeholder="Use clip title"></label><button type="button" data-link-title title="Keep this cover wording in sync with the clip title">Use clip title</button><div class="cover-words"></div><div data-render-controls><button type="button" data-match>Match line widths</button><label><input type="checkbox" data-overlap> Allow manual title overlap</label><label><input data-grad-toggle type="checkbox"> Gradient fill</label><div class="cover-fields" data-grad></div><button type="button" data-default-color>Make default color</button><button type="button" data-cover-paint data-bulk title="Copy headline colors and shadows only">Apply colors to all</button><small data-default-result role="status"></small></div></details>
      <div class="cover-inspector" data-render-controls>
      <section data-text-section><strong data-line-label>Text line</strong><div class="cover-fields" data-line-scale></div>
      <details><summary>Text line adjustments</summary><div class="cover-fields" data-fields></div></details></section>
      <details open class="cover-group"><summary>Overall adjustment</summary>
      <div class="cover-fields" data-artwork-fields></div><div class="cover-actions">
      <button type="button" data-apply-placement data-bulk title="Copy title and icon placement">Copy placement to all</button></div>
      <details><summary>More placement options</summary><div class="cover-actions"><button type="button" data-drag-art aria-pressed="false">Drag group</button>
      <button type="button" data-default-placement>Make default placement</button></div></details>
      <small data-placement-result role="status"></small></details><small data-selection></small>
      <details data-speaker-section><summary>Speaker adjustments</summary><div class="cover-fields" data-speaker-fields></div></details>
      <details><summary>Dark fade</summary><div class="cover-fields" data-fade></div>
      <button type="button" data-default-darkness title="Use this darkness for new covers in Clip Tool and Batch Edit">Set default darkness</button>
      <small data-darkness-result role="status"></small>
      <label><input data-keep type="checkbox"> Keep fade during playback</label></details></div></aside></main>
      <footer><span role="status"></span><button type="button" data-undo disabled>Undo</button><button type="button" data-redo disabled>Redo</button><button data-retry hidden>Retry</button><button data-cancel>Cancel</button><button class="go" data-ok>${review?"Save":"Okay"}</button><button type="button" data-cover-resize aria-label="Resize cover editor" title="Drag to resize. Double-click to reset."></button></footer>`;
    document.body.append(dlg);dlg.showModal();resizeStudio(dlg);
    const el=s=>dlg.querySelector(s),canvas=el("canvas"),ctx=canvas.getContext("2d");
    el("[data-help]").onclick=e=>{
      const panel=el("[data-help-panel]");
      panel.hidden=!panel.hidden;e.currentTarget.setAttribute("aria-expanded",String(!panel.hidden));
    };
    const history=[JSON.stringify(draft)];
    let cursor=0;
    function record(){
      const state=JSON.stringify(draft);
      if(history[cursor]!==state){
        history.splice(cursor+1);history.push(state);
        if(history.length>100)history.shift();
        cursor=history.length-1;
      }
      el("[data-undo]").disabled=cursor===0;
      el("[data-redo]").disabled=cursor===history.length-1;
    }
    function restore(direction){
      if(saving)return;
      record();
      const next=cursor+direction;
      if(next<0 || next>=history.length)return;
      cursor=next;Object.assign(draft,JSON.parse(history[cursor]));
      textBox.value=draft.text || originalTitle;
      wordButtons();record();refresh();
    }
    el("[data-undo]").onclick=()=>restore(-1);
    el("[data-redo]").onclick=()=>restore(1);
    for(const name of ["change","click","pointerup","lostpointercapture"])dlg.addEventListener(name,record);
    const W=canvas.width,H=canvas.height;
    const titles={speaker:"Speaker",line0:"Top line",line1:"Big line",line2:"Bottom line",icon:"Icon 1",icon2:"Icon 2",icon3:"Icon 3",image:"Image"};
    const selection=new Set(["speaker"]);
    // Layer controls edit coordinates within the group. Drawing and hit testing use canvas coordinates.
    const autoPosition=k=>iconSlots.includes(k) && draft.fit_auto_icons!==false && !draft.free_icon_placements.includes(k);
    const shape=k=>autoPosition(k)?{...shapes[k]}:{...shapes[k],...draft.layers[k]};
    function placedShape(k){
      const s=shape(k);
      if(k==="speaker" || k==="image")return s;
      const group=draft.artwork,zoom=group.scale/100,[ax,ay]=scene.artwork_anchor;
      s.x=ax+(s.x-ax)*zoom+group.x;s.y=ay+(s.y-ay)*zoom+group.y;s.scale*=zoom;
      if("shadow" in s)s.shadow*=zoom;
      if(iconSlots.includes(k))s.glow*=zoom;
      else {
        s.scale=Math.min(s.scale,90/Math.max(s.w,.000001),94/Math.max(s.h,.000001));
        const dx=s.w*s.scale/2;
        s.x=Math.min(95-dx,Math.max(5+dx,s.x));
      }
      return s;
    }
    const overlapAllowed=()=>scene.lines.every((line,i)=>draft.overlap_lines?.[i]===line);
    function canvasShape(k){
      if(!k.startsWith("line"))return placedShape(k);
      const keys=["line0","line1","line2"].filter((key,i)=>scene.lines[i] && shape(key).scale>0 && draft.artwork.scale>0);
      if(!keys.includes(k))return placedShape(k);
      const rows=keys.map(placedShape);
      const gap=overlapAllowed()?0:.5;
      let bottom;
      for(const row of rows){
        const half=row.h*row.scale/2;
        if(gap && bottom!==undefined)row.y=Math.max(row.y,bottom+gap+half);
        bottom=row.y+half;
      }
      // Same block fit as short_covers.fit_title_rows, also used for pointer hit testing.
      const top=Math.min(...rows.map(row=>row.y-row.h*row.scale/2));
      const height=Math.max(...rows.map(row=>row.y+row.h*row.scale/2))-top;
      const reserved=gap*(rows.length-1),fit=height>94?(94-reserved)/(height-reserved):1;
      const targetTop=Math.max(3,Math.min(top,97-Math.min(height,94)));
      const i=keys.indexOf(k),spacing=i*gap,row=rows[i];
      row.y=targetTop+(row.y-top-spacing)*fit+spacing;row.scale*=fit;row.shadow*=fit;
      return row;
    }
    const number=(key,label,value)=>`<label>${label}<input type="number" class="pt-scrub" step="any" data-scrub-rate="0.5" data-key="${key}" aria-label="${label}" ${key==="roundness"?'min="0" max="50"':["scale","shadow","glow"].includes(key)?'min="0"':""} value="${+Number(value).toFixed(3)}"></label>`;
    const color=(key,label,value)=>`<label>${label}<input type="color" data-key="${key}" aria-label="${label}" value="${value}"></label>`;
    function buttons(selector,entries,current,change){
      const node=el(selector);
      node.innerHTML=entries.map(([k,v])=>`<button type="button" data-value="${esc(k)}" aria-pressed="${String(k)===String(current)}">${esc(v)}</button>`).join("");
      node.querySelectorAll("button").forEach(button=>button.onclick=e=>change(button.dataset.value,e));
    }
    const lineKeys=["line0","line1","line2"];
    // Convert the fitted image back into editable group coordinates. A saved group can
    // place its raw rows far above the safe margin while all three drawn rows are visible.
    function visibleLayer(k){
      const raw=shape(k),zoom=draft.artwork.scale/100;
      if(!k.startsWith("line") || !images[k] || !zoom)return raw;
      const shown=canvasShape(k),[ax,ay]=scene.artwork_anchor;
      return {...raw,x:ax+(shown.x-ax-draft.artwork.x)/zoom,y:ay+(shown.y-ay-draft.artwork.y)/zoom,scale:shown.scale/zoom};
    }
    function visibleTitleOrigins(){
      return lineKeys.filter(k=>images[k]).map(k=>[k,visibleLayer(k)]);
    }
    function commitTitleOrigins(origins){
      for(const [k,{x,y,scale}] of origins)Object.assign(draft.layers[k]||={}, {x,y,scale});
    }
    const position=s=>number("x","Left/Right %",s.x)+number("y","Up/Down %",s.y);
    function fields(){
      const present=artSlots.filter(k=>images[k]);
      if(!images[activeIcon])activeIcon=present[0]||"icon";
      if(!images[activeLine])activeLine=lineKeys.find(k=>images[k])||"line1";
      const ico=shape(activeIcon),line=visibleLayer(activeLine),speaker=shape("speaker");
      const full=iconSlots.every(k=>images[k]);
      el("[data-add-image]").hidden=!!images.image;
      el("[data-icon-source]").hidden=activeIcon==="image";
      el("[data-add]").disabled=el("[data-add-next]").disabled=full;
      el("[data-add-next]").hidden=!present.length||full;
      el("[data-replace]").disabled=el("[data-remove]").disabled=!present.length;
      el("[data-icon-controls]").hidden=!present.length;
      el("[data-icon-scale]").innerHTML=number("scale",activeIcon==="image"?"Image scale %":"Icon scale %",ico.scale);
      el("[data-icon-fields]").innerHTML=position(ico)+number("roundness","Corner roundness %",ico.roundness)+number("rotation","Rotation °",ico.rotation)+number("shadow","Drop shadow",ico.shadow)+number("glow","Glow",ico.glow)+color("glow_color","Glow color",ico.glow_color);
      el("[data-line-label]").textContent="Text line · "+titles[activeLine];
      el("[data-text-section]").hidden=!images[activeLine];
      el("[data-line-scale]").innerHTML=number("scale","Text scale %",line.scale);
      el("[data-fields]").innerHTML=position(line)+color("color","Text color",line.color)+number("shadow","Drop shadow",line.shadow);
      el("[data-speaker-fields]").innerHTML=position(speaker)+number("scale","Speaker scale %",speaker.scale);
    }
    function select(k,event,keep=false){
      const toggle=event && (event.ctrlKey || event.metaKey);
      if(toggle && selection.has(k) && selection.size>1){selection.delete(k);selected=[...selection].at(-1);}
      else{
        if(!keep && !toggle && !event?.shiftKey)selection.clear();
        selection.add(k);selected=k;
      }
      if(artSlots.includes(selected))activeIcon=selected;
      if(selected.startsWith("line"))activeLine=selected;
      fields();
      buttons("[data-parts]",artSlots.filter(id=>images[id]).map(id=>[id,titles[id]]),activeIcon,(id,e)=>{
        setDragArtwork(false);select(id,e);
      });
      for(const b of el("[data-parts]").children){
        const img=document.createElement("img");img.src=images[b.dataset.value].src;img.alt="";b.prepend(img);
      }
      el("[data-selection]").textContent=selection.size>1?selection.size+" layers selected":"";
      paint();
    }
    el("[data-overlap]").onchange=e=>{
      const zoom=draft.artwork.scale/100;
      if(e.target.checked && zoom>0){
        // Start the manual edit at the fitted positions currently visible.
        const keys=["line0","line1","line2"].filter(k=>images[k]);
        const fitted=keys.map(canvasShape),ay=scene.artwork_anchor[1];
        keys.forEach((k,i)=>{
          const layer=draft.layers[k]||={};
          layer.y=ay+(fitted[i].y-ay-draft.artwork.y)/zoom;
          layer.scale=fitted[i].scale/zoom;
        });
      }
      draft.overlap_lines=e.target.checked?[...scene.lines]:[];
      fields();paint();record();
    };
    el("[data-match]").onclick=()=>{
      const lines=["line0","line1","line2"].filter(k=>images[k]);
      const width=Math.max(...lines.map(k=>shape(k).w*shape(k).scale));
      if(!(width>0))return;
      for(const k of lines)(draft.layers[k]||={}).scale=width/shape(k).w;
      fields();paint();
    };
    function artworkFields(){
      const g=draft.artwork;
      el("[data-artwork-fields]").innerHTML=number("scale","Scale %",g.scale)+number("x","Left/Right %",g.x)+number("y","Up/Down %",g.y);
    }
    function setDragArtwork(active){
      dragArtwork=active;
      el("[data-drag-art]").setAttribute("aria-pressed",String(active));
      canvas.classList.toggle("group-drag",active);
      paint();
    }
    el("[data-drag-art]").onclick=()=>setDragArtwork(!dragArtwork);
    function gradientControls(){
      const style=shape("line1");
      el("[data-grad-toggle]").checked=!!style.gradient;
      el("[data-grad]").innerHTML=color("color",style.gradient?"Start color":"Emphasis color",style.color)+
        (style.gradient?color("end_color","End color",style.end_color)+number("angle","Angle °",style.angle):"");
    }
    async function saveDefault(button,path,body,status){
      button.disabled=true;
      try{
        const result=await fetch(path,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
        const data=await result.json();
        if(!result.ok || data.error)throw Error(data.error || "Could not save the default.");
        status.textContent="Saved for future projects.";
      }catch(error){status.textContent=error.message;}
      finally{button.disabled=false;}
    }
    el("[data-cover-paint]").onclick=async e=>{
      if(!confirm("Apply these title colors, gradients and drop shadows to every cover?"))return;
      const button=e.currentTarget;button.disabled=true;
      try{
        const layers={};
        for(const k of ["line0","line1","line2"]){
          const s=shape(k);
          layers[k]=Object.fromEntries(["color","shadow","gradient","angle","end_color"].filter(key=>key in s).map(key=>[key,s[key]]));
        }
        await save("coverpaint",{layers});
        if(review)review.changedAll();
        el("[data-default-result]").textContent="Applied to all covers.";
      }catch(e){el("[data-default-result]").textContent=e.message;}
      finally{button.disabled=false;}
    };
    el("[data-default-color]").onclick=e=>{
      const {color,gradient,end_color,angle}=shape("line1");
      return saveDefault(e.currentTarget,"/api/headline-default",{fill:{color,gradient,end_color,angle}},el("[data-default-result]"));
    };
    el("[data-default-darkness]").onclick=e=>{
      const amount=el('[data-fade] [data-key="darkness"]').valueAsNumber;
      if(!Number.isFinite(amount)){el("[data-darkness-result]").textContent="Enter a darkness percentage.";return;}
      return saveDefault(e.currentTarget,"/api/cover-darkness-default",{darkness:amount},el("[data-darkness-result]"));
    };
    el("[data-apply-placement]").onclick=async e=>{
      if(!confirm("Apply these title and icon placements to all unlocked Shorts covers?"))return;
      const button=e.currentTarget;button.disabled=true;
      try{
        const layers={};
        for(const key of [...lineKeys,...iconSlots].filter(k=>images[k])){
          const shown=canvasShape(key);
          layers[key]={x:shown.x,y:shown.y,scale:shown.scale};
          if(iconSlots.includes(key))layers[key].rotation=shown.rotation;
        }
        await save("coverplacementall",{artwork:draft.artwork,layers});
        review?.changedAll();
        el("[data-placement-result]").textContent="Placement applied to unlocked covers.";
      }catch(e){el("[data-placement-result]").textContent=e.message;}
      finally{button.disabled=false;}
    };
    el("[data-default-placement]").onclick=e=>saveDefault(e.currentTarget,"/api/cover-placement-default",
      {placement:draft.artwork},el("[data-placement-result]"));
    el("[data-grad-toggle]").onchange=e=>{
      (draft.layers.line1||={}).gradient=e.target.checked;gradientControls();paint();
    };
    function markWords(focus){
      for(const btn of el(".cover-words").children)btn.setAttribute("aria-pressed",String(focus.includes(+btn.dataset.value)));
    }
    function redraw(){
      gradientControls();artworkFields();
      el("[data-overlap]").checked=overlapAllowed();
      el("[data-fade]").innerHTML=number("darkness","Darkness %",draft.darkness)+number("reach","Fade reach %",draft.reach);
      el("[data-keep]").checked=draft.keep_fade;
      markWords(scene.focus);
      if(draft.capture){
        el("output").textContent="Captured at "+new Date(draft.source_time*1000).toISOString().slice(11,23);
        const ends=limits.get(draft.source_time)||{};
        for(const b of dlg.querySelectorAll("[data-step]"))b.disabled=+b.dataset.step<0?(ends.at_start || draft.source_time===0):!!ends.at_end;
      }else{
        const n=Math.round(scene.frame*fps);
        el("output").textContent="Source frame "+(n+1)+" / "+(last+1);
        for(const b of dlg.querySelectorAll("[data-step]"))b.disabled=+b.dataset.step<0?n<=0:n>=last;
      }
      for(const k of selection)if(k.startsWith("line") && !images[k])selection.delete(k);
      select(selected.startsWith("line") && !images[selected]?[...selection][0]||"speaker":selected,null,true);
      el("[data-match]").disabled=["line0","line1","line2"].filter(k=>images[k]).length<2;
    }
    let tinted=new Map();
    function tint(k,img,s){
      const key=JSON.stringify([k,s.color,s.gradient,s.end_color,s.angle]);
      if(tinted.has(key))return tinted.get(key);
      const tile=document.createElement("canvas");tile.width=img.width;tile.height=img.height;
      const t=tile.getContext("2d");t.drawImage(img,0,0);t.globalCompositeOperation="source-in";
      t.fillStyle=s.color;
      if(s.gradient){
        const angle=s.angle*Math.PI/180,dx=Math.cos(angle),dy=Math.sin(angle);
        const w=tile.width,h=tile.height,extent=(Math.abs(dx)*w+Math.abs(dy)*h)/2;
        const g=t.createLinearGradient(w/2-dx*extent,h/2-dy*extent,w/2+dx*extent,h/2+dy*extent);
        g.addColorStop(0,s.color);g.addColorStop(1,s.end_color);t.fillStyle=g;
      }
      t.fillRect(0,0,tile.width,tile.height);
      if(tinted.size>16)tinted.clear();tinted.set(key,tile);return tile;
    }
    const roundedTiles=new WeakMap();
    function roundedIcon(img,pct){
      if(!pct)return img;
      const cached=roundedTiles.get(img);
      if(cached?.pct===pct)return cached.tile;
      const tile=document.createElement("canvas");
      tile.width=img.width;tile.height=img.height;
      const t=tile.getContext("2d");
      t.beginPath();t.roundRect(0,0,tile.width,tile.height,Math.min(tile.width,tile.height)*pct/100);t.clip();
      t.drawImage(img,0,0);roundedTiles.set(img,{pct,tile});return tile;
    }
    function drawLayer(k,outline=false){
      const img=images[k];if(!img)return;
      const s=canvasShape(k),w=s.w*W*s.scale/100,h=s.h*H*s.scale/100;
      if(!w || !h)return;
      ctx.save();ctx.translate(s.x*W/100,s.y*H/100);ctx.rotate((s.rotation||0)*Math.PI/180);
      if(outline){
        ctx.lineWidth=2;ctx.setLineDash([6,5]);ctx.strokeStyle="#72e3c6";ctx.strokeRect(-w/2,-h/2,w,h);
      }else{
        const tile=artSlots.includes(k)?roundedIcon(img,s.roundness):s.color?tint(k,img,s):img;
        if(s.shadow || s.glow){
          for(const [amount,col,offset] of [[s.shadow,"black",s.shadow/2],[s.glow,s.glow_color,0]]){
            if(!(amount>0))continue;
            // Draw just the shadow, then the clean icon above both effects.
            ctx.save();ctx.setTransform(1,0,0,1,0,0);
            const fx=document.createElement("canvas");fx.width=W;fx.height=H;
            const f=fx.getContext("2d");f.translate(s.x*W/100,s.y*H/100);f.rotate((s.rotation||0)*Math.PI/180);
            f.drawImage(tile,-w/2,-h/2,w,h);f.globalCompositeOperation="source-in";f.fillStyle=col;f.fillRect(-w/2,-h/2,w,h);
            ctx.filter="blur("+Math.min(2*H,amount*W/1080)+"px)";ctx.drawImage(fx,0,offset*W/1080);ctx.restore();
          }
        }
        ctx.drawImage(tile,-w/2,-h/2,w,h);
      }
      ctx.restore();
    }
    function paint(){
      if(!scene)return;
      ctx.fillStyle="#000";ctx.fillRect(0,0,W,H);
      if(images.base)ctx.drawImage(images.base,0,0,W,H);
      drawLayer("speaker");
      const scope=draft.scope==="auto"?(scene.layout==="split" && !draft.capture?"camera":"canvas"):draft.scope;
      if(draft.reach>0 && draft.darkness>0 && (scope==="canvas" || scene.camera_box)){
        let x=0,y=0,w=W,h=H;
        if(scope==="camera"){const s=shape("speaker");w=W*s.w*s.scale/100;h=H*s.h*s.scale/100;x=W*s.x/100-w/2;y=H*s.y/100-h/2;}
        if(h>0){
          const g=ctx.createLinearGradient(0,y,0,y+h*draft.reach/100);
          for(let i=0;i<=32;i++){const t=i/32;g.addColorStop(t,"rgba(0,0,0,"+Math.min(1,draft.darkness/100*(1-t*t*(3-2*t)))+")");}
          ctx.fillStyle=g;ctx.fillRect(x,y,w,h);
        }
      }
      for(const k of ["image",...iconSlots,"line0","line1","line2"])drawLayer(k);
      for(const k of dragArtwork?[...iconSlots,"line0","line1","line2"]:selection)drawLayer(k,true);
    }
    function keepIconPlacement(k){
      if(!iconSlots.includes(k) || !images[k])return;
      // Start manual edits at the actual fitted position shown on the canvas.
      const s=shape(k);
      if(!draft.free_icon_placements.includes(k))draft.free_icon_placements.push(k);
      const layer=draft.layers[k]||={};
      for(const key of ["x","y","scale","glow","shadow"])layer[key]=s[key];
    }
    function updateField(ev){
      const node=ev.target,key=node.dataset.key;if(!key || !scene)return;
      const value=node.type==="color"?node.value:node.valueAsNumber;
      if(typeof value==="number" && (!Number.isFinite(value) || (["scale","glow","shadow"].includes(key) && value<0)))return;
      if(key==="roundness" && (value<0 || value>50))return;
      if(node.closest("[data-artwork-fields]")){
        iconSlots.forEach(keepIconPlacement);
        draft.artwork[key]=value;el("[data-placement-result]").textContent="";
      }else if(node.closest("[data-fade]")){
        draft[key]=value;
        if(key==="darkness")el("[data-darkness-result]").textContent="";
      }
      else if(node.closest("[data-grad]")){
        (draft.layers.line1||={})[key]=value;
        if(activeLine==="line1" && key==="color")el("[data-fields] [data-key=color]").value=value;
      }else{
        const target=node.closest("[data-icon-controls]")?activeIcon:node.closest("[data-speaker-fields]")?"speaker":activeLine;
        const targets=selection.has(target)?[...selection]:[target];
        if(["x","y","scale"].includes(key) && targets.some(k=>k.startsWith("line")))commitTitleOrigins(visibleTitleOrigins());
        const reference=shape(target)[key];
        for(const k of targets){
          keepIconPlacement(k);
          const old=shape(k)[key];if(old===undefined)continue;
          const adjusted=key==="x" || key==="y" || key==="rotation"?old+value-reference:
            key==="scale" && reference>0?old*value/reference:value;
          (draft.layers[k]||={})[key]=adjusted;
        }
        if(targets.includes("line1") && key==="color")el("[data-grad] [data-key=color]").value=value;
      }
      paint();
    }
    dlg.addEventListener("input",updateField);
    el("[data-keep]").onchange=e=>{draft.keep_fade=e.target.checked;};
    function hit(k,x,y){
      if(!images[k])return false;
      const s=canvasShape(k),dx=x-s.x*W/100,dy=y-s.y*H/100,r=(s.rotation||0)*Math.PI/180;
      return Math.abs(dx*Math.cos(r)+dy*Math.sin(r))<=s.w*W*s.scale/200 &&
        Math.abs(dy*Math.cos(r)-dx*Math.sin(r))<=s.h*H*s.scale/200;
    }
    canvas.onpointerdown=e=>{
      if(!e.isPrimary || e.button!==0 || !scene || pending)return;
      const r=canvas.getBoundingClientRect(),x=(e.clientX-r.left)/r.width*W,y=(e.clientY-r.top)/r.height*H;
      if(dragArtwork){
        const origin={...draft.artwork},id=e.pointerId;
        canvas.setPointerCapture(id);
        canvas.onpointermove=v=>{
          if(v.pointerId!==id || Math.hypot(v.clientX-e.clientX,v.clientY-e.clientY)<2)return;
          iconSlots.forEach(keepIconPlacement);
          draft.artwork.x=origin.x+(v.clientX-e.clientX)/r.width*100;
          draft.artwork.y=origin.y+(v.clientY-e.clientY)/r.height*100;
          for(const key of ["x","y"])el('[data-artwork-fields] [data-key="'+key+'"]').value=+draft.artwork[key].toFixed(2);
          el("[data-placement-result]").textContent="";paint();
        };
        canvas.onlostpointercapture=()=>{canvas.onpointermove=null;};
        return;
      }
      const k=["line2","line1","line0","icon3","icon2","icon","image","speaker"].find(k=>hit(k,x,y));
      if(!k)return;
      select(k,e,selection.has(k));
      if(!selection.has(k))return;
      const fitted=[...selection].some(key=>key.startsWith("line"))?visibleTitleOrigins():[];
      const origins=new Map([...selection].map(key=>[key,visibleLayer(key)])),id=e.pointerId;
      canvas.setPointerCapture(id);
      canvas.onpointermove=v=>{
        if(v.pointerId!==id || Math.hypot(v.clientX-e.clientX,v.clientY-e.clientY)<2)return;
        commitTitleOrigins(fitted);
        for(const [key,s] of origins){
          keepIconPlacement(key);
          const layer=draft.layers[key]||={};
          const zoom=key==="speaker" || key==="image"?1:draft.artwork.scale/100;
          if(zoom){layer.x=s.x+(v.clientX-e.clientX)/r.width*100/zoom;layer.y=s.y+(v.clientY-e.clientY)/r.height*100/zoom;}
        }
        const layer=visibleLayer(selected),section=selected==="speaker"?"[data-speaker-fields]":selected.startsWith("line")?"[data-fields]":"[data-icon-fields]";
        for(const key of ["x","y"])el(section+' [data-key="'+key+'"]').value=+layer[key].toFixed(2);
        paint();
      };
      canvas.onlostpointercapture=()=>{canvas.onpointermove=null;};
    };
    function setPending(value){
      pending=value;
      const moveFocus=value && document.activeElement?.closest(".cover-studio [data-render-controls]");
      if(moveFocus)dlg.focus({preventScroll:true});
      for(const section of dlg.querySelectorAll("[data-render-controls]"))section.inert=value;
    }
    let textTimer;
    async function refresh(){
      clearTimeout(textTimer);
      const id=++generation, key=JSON.stringify([draft.layout,draft.frame,draft.capture,draft.source_time,draft.snapshot]), needSheet=key!==sheetKey;
      const emphasis=draft.emphasis,cacheKey=JSON.stringify([key,draft.text,emphasis,draft.artwork,draft.fit_auto_icons,draft.free_icon_placements,...artSlots.map(slot=>draft[slot])]);
      const cached=frameCache.get(cacheKey);
      if(cached){
        setPending(false);
        ({images,shapes,scene}=cached);sheetKey=key;tinted.clear();
        redraw();el("footer [role=status]").textContent=scene.notes.join(" ") || "Drag a layer to position it.";
        el("[data-retry]").hidden=true;el("[data-ok]").disabled=false;
        return;
      }
      setPending(true);el("[data-ok]").disabled=true;el("[data-retry]").hidden=true;
      const prepared=readyLayers;readyLayers=null;
      el("footer [role=status]").textContent=prepared?"Opening saved frame…":needSheet?"Capturing frame…":"Loading artwork…";
      try{
        const data=prepared || await api("/api/cover-layers",{out:project,clip,value:draft,sheet:needSheet});
        const loaded=await Promise.all(Object.entries(data.sprites).map(async([k,url])=>{
          if(!url)return [k,null];
          const img=new Image();img.src=url;await img.decode();return [k,img];
        }));
        if(!dlg.open || id!==generation)return;
        const previous=needSheet?{}:{speaker:images.speaker,base:images.base};
        images=Object.assign(previous,Object.fromEntries(loaded));shapes=data.shapes;scene=data.plan;sheetKey=key;tinted.clear();
        frameCache.set(cacheKey,{images,shapes,scene});
        if(frameCache.size>8)frameCache.delete(frameCache.keys().next().value);
        // Reuse the arriving photograph if a word was chosen during capture.
        if(emphasis!==draft.emphasis){refresh();return;}
        redraw();el("footer [role=status]").textContent=scene.notes.join(" ") || "Drag a layer to position it.";
        el("[data-ok]").disabled=false;
      }catch(error){if(id===generation){el("footer [role=status]").textContent=error.message;el("[data-retry]").hidden=false;}}
      finally{if(id===generation){setPending(false);}}
    }
    async function frame(step){
      if(!scene || pending || saving)return;
      if(draft.capture){
        const id=++generation;
        setPending(true);el("[data-ok]").disabled=true;
        el("footer [role=status]").textContent="Loading frame…";
        try{
          const r=await api("/api/cover-capture",{out:project,clip,id:crypto.randomUUID(),
            source:draft.source_time,near:scene.frame,step});
          if(!dlg.open || id!==generation)return;
          draft.capture=r.capture;draft.source_time=r.source_time;limits.set(r.source_time,r);
        }catch(e){
          if(id===generation){
            setPending(false);el("[data-ok]").disabled=false;el("footer [role=status]").textContent=e.message;
          }
          return;
        }
      }else{
        draft.frame=Math.max(0,Math.min(last,Math.round(scene.frame*fps)+step))/fps;
      }
      draft.snapshot=null;draft.manual_frame=true;record();refresh();
    }
    for(const b of dlg.querySelectorAll("[data-step]"))b.onclick=()=>frame(+b.dataset.step);
    el("[data-retry]").onclick=refresh;
    const picker=el("[data-icon-file]");
    function pickIcon(slot){
      if(importing || saving)return;
      picker.dataset.slot=slot;picker.value="";picker.click();
    }
    picker.onchange=async()=>{
      const file=picker.files[0],slot=picker.dataset.slot;
      if(!file || !slot)return;
      const status=el("footer [role=status]");
      if(file.size>48*1024*1024){status.textContent="Choose an image under 48 MB.";return;}
      importing=true;setPending(true);el("[data-ok]").disabled=true;status.textContent="Adding artwork…";
      try{
        const response=await fetch("/api/cover-icon-upload?"+new URLSearchParams({out:project}),{method:"POST",body:file});
        const result=await response.json();
        if(!response.ok || !result.icon)throw Error(result.error||"Could not add this artwork.");
        if(!dlg.open)return;
        if(images[slot])keepIconPlacement(slot);
        if(slot!=="image")draft.manual_icons=true;
        draft[slot]=result.icon;selected=activeIcon=slot;selection.clear();selection.add(slot);record();await refresh();
      }catch(e){
        if(dlg.open){setPending(false);el("[data-ok]").disabled=!scene;status.textContent=e.message;}
      }finally{importing=false;}
    };
    el("[data-add]").onclick=el("[data-add-next]").onclick=()=>{
      const slot=iconSlots.find(k=>!images[k]);if(slot)pickIcon(slot);
    };
    el("[data-add-image]").onclick=()=>pickIcon("image");
    el("[data-replace]").onclick=()=>{if(images[activeIcon])pickIcon(activeIcon);};
    el("[data-remove]").onclick=()=>{
      const slot=activeIcon;
      if(slot!=="image")draft.manual_icons=true;
      draft[slot]="none";delete draft.layers[slot];
      draft.free_icon_placements=draft.free_icon_placements.filter(k=>k!==slot);
      images={...images,[slot]:null};selection.delete(slot);
      select(artSlots.find(k=>images[k])||activeLine);record();refresh();
    };
    el("[data-inherit]").onclick=()=>{draft.manual_icons=true;draft[activeIcon]="inherit";refresh();};
    for(const b of dlg.querySelectorAll("[data-cancel]"))b.onclick=()=>{if(!saving)dlg.close();};
    dlg.addEventListener("cancel",e=>{if(saving)e.preventDefault();});
    dlg.addEventListener("close",()=>{generation++;clearTimeout(textTimer);dlg.remove();},{once:true});
    dlg.addEventListener("keydown",e=>{
      e.stopPropagation();
      if((e.ctrlKey||e.metaKey) && ["z","y"].includes(e.key.toLowerCase())){
        e.preventDefault();restore(e.shiftKey || e.key.toLowerCase()==="y"?1:-1);return;
      }
      if(pending || saving || e.target.closest("input, textarea, select") ||
         !["ArrowLeft","ArrowRight"].includes(e.key))return;
      e.preventDefault();frame(e.key==="ArrowLeft"?-1:1);record();
    });
    el("[data-ok]").onclick=async()=>{
      if(pending || saving || importing || OUT!==hostProject || (!review && CUR!==clip))return;
      saving=true;el("[data-ok]").disabled=true;el("footer [role=status]").textContent="Saving cover…";
      try{
        await save("cover",{manual:true,value:{...draft,enabled:review?.enabled??configured(clip)}});
        dlg.dataset.enabled=String(review?.enabled??configured(clip));
        dlg.close("saved");
      }
      catch(e){el("footer [role=status]").textContent=e.message;el("[data-ok]").disabled=false;}
      finally{saving=false;}
    };
    const textBox=el("[data-cover-text]");
    textBox.value=draft.text || originalTitle;
    function wordButtons(){
      el("[data-link-title]").hidden=!draft.text.trim();
      const words=(draft.text.trim() || originalTitle).trim().split(/\s+/);
      buttons(".cover-words",words.map((w,i)=>[String(i),w]),draft.emphasis,k=>{
      draft.emphasis=+k;markWords([+k]);
      if(!pending)refresh();
    });
    }
    textBox.oninput=()=>{
      draft.text=textBox.value===originalTitle?"":textBox.value;
      draft.emphasis=-1;wordButtons();
      generation++;setPending(true);el("[data-ok]").disabled=true;
      clearTimeout(textTimer);textTimer=setTimeout(refresh,180);
    };
    el("[data-link-title]").onclick=()=>{
      textBox.value=originalTitle;textBox.oninput();record();
    };
    wordButtons();markWords(sourcePlan.focus);refresh();
    return dlg;
  }
  function applyAll(){
    if(confirm("Copy cover style, layout, size and position? Each Short keeps its wording, artwork, frame and timing."))
      return D.p.batch && window.parent.applyCoverStyle ? window.parent.applyCoverStyle() : decide("coverdefault",{});
  }
  async function gallery(){
    const project=OUT,opener=document.activeElement;
    if(pendingExportOption){
      try{await pendingExportOption;}catch{return;}
    }
    if(OUT!==project || document.querySelector(".cover-gallery"))return;
    let clips;
    try{
      clips=D.p.batch && window.parent.batchCoverRows ? await window.parent.batchCoverRows() :
        names().filter(c=>inc(c) && flow(c).length).map(clip=>({project,clip,title:rawTitle(clip),enabled:configured(clip),saved:!!D.saved_covers?.[clip]}));
    }catch(error){say(error.message);return;}
    if(OUT!==project || document.querySelector(".cover-gallery"))return;
    const dlg=document.createElement("dialog");dlg.className="cover-gallery";
    dlg.setAttribute("aria-labelledby","cover-gallery-heading");
    dlg.innerHTML='<header><h3 id="cover-gallery-heading">Preview Covers</h3><button type="button" class="go" data-generate title="Create covers for selected Shorts that have no saved cover">Generate Cover</button><button type="button" data-close>Close</button></header><label><input type="checkbox"> Needs review only</label><p role="status"></p><div class="cover-grid"></div>';
    const grid=dlg.querySelector(".cover-grid"),status=dlg.querySelector("[role=status]"),filter=dlg.querySelector("input");
    const controller=new AbortController(),rows=[],queue=[];
    const generate=dlg.querySelector("[data-generate]");
    let workers=0,opening=false,generating=false,notice="",requested=null;
    function display(){
      let checked=0,flagged=0;
      for(const row of rows){
        if(row.state==="ready")checked++;
        if(row.state==="ready" && row.notes?.length)flagged++;
        const hide=filter.checked && row.state==="ready" && !row.notes?.length;
        if(hide && document.activeElement===row.button)filter.focus({preventScroll:true});
        row.card.hidden=hide;
        row.button.disabled=row.state==="error" || (generating && !row.saved);
      }
      const missing=rows.filter(row=>!row.saved).length;
      generate.disabled=generating || opening || !missing;
      let summary;
      if(!rows.length)summary="Select a Short with kept footage to generate a cover.";
      else if(missing)summary=(rows.length-missing)+" saved · "+missing+" without a cover";
      else if(checked<rows.length){
        const failures=rows.filter(row=>row.state==="error").length;
        summary=checked+" of "+rows.length+" covers ready"+(failures?" · "+failures+" to retry":"");
      }
      else if(!flagged && filter.checked)summary="No covers need review. Clear the filter to see them all.";
      else summary=rows.length+" "+(rows.length===1?"cover":"covers")+" · "+flagged+" to review";
      status.textContent=[notice,summary].filter(Boolean).join("  ");
    }
    function state(row,value,message=""){
      row.state=value;row.card.dataset.state=value;
      const busy=value==="capturing" || value==="generating";
      row.meter.hidden=!busy;
      row.message.textContent=message;
      row.card.setAttribute("aria-busy",String(busy));
      row.retry.hidden=value!=="error";row.button.disabled=value==="error" || value==="generating";
    }
    function checkQueue(){
      while(workers<2 && queue.length && dlg.open)work();
    }
    async function work(){
      const row=queue.shift(),version=row.version;workers++;
      state(row,"capturing","Loading saved cover…");
      try{
        const r=await fetch("/api/cover-review?"+new URLSearchParams({out:row.project,clip:row.clip,preview:"1",v:version}),
          {signal:controller.signal,cache:"no-store"});
        const data=await r.json();
        if(!r.ok || data.error)throw Error(data.error||"Could not load cover.");
        if(!dlg.open || row.version!==version)return;
        row.layers=data.layers;row.notes=data.notes;row.note.textContent=row.notes.join(" ");
        row.image.src=data.image;row.image.alt="Cover for "+row.title;
        state(row,"ready",row.layers.plan.cfg.snapshot?"Saved cover":"");
        if(requested===row){requested=null;adjust(row);}
      }catch(error){
        if(controller.signal.aborted || row.version!==version)return;
        if(requested===row){requested=null;notice="";}
        state(row,"error",error.message);
      }finally{workers--;display();checkQueue();}
    }
    function refreshRows(changed){
      changed=changed.filter(row=>row.saved);
      for(const row of changed){
        row.version++;row.layers=null;row.notes=null;row.note.textContent="";state(row,"queued","Waiting for capture…");
        const index=queue.indexOf(row);if(index>=0)queue.splice(index,1);
      }
      queue.unshift(...changed);checkQueue();
    }
    async function adjust(row){
      if(opening || !dlg.open || (generating && !row.saved))return;
      if(row.saved && row.state!=="ready"){
        requested=row;
        const index=queue.indexOf(row);
        if(index>=0){queue.splice(index,1);queue.unshift(row);}
        notice="Opening "+row.title+" when its frame is ready.";display();return;
      }
      requested=null;opening=true;
      const returnTop=dlg.scrollTop;
      notice="Opening "+row.title+"…";display();
      try{
        const layers=row.saved?row.layers:(await api("/api/cover-review?"+new URLSearchParams({
          out:row.project,clip:row.clip,preview:"1",draft:"1"}))).layers;
        if(!dlg.open || project!==OUT)return;
        const studio=expand({},{...row,plan:layers.plan,layers,changedAll:()=>refreshRows(rows)});
        if(!studio)throw Error("This Short has no kept footage.");
        notice="";display();
        studio.addEventListener("close",()=>{
          opening=false;
          if(!dlg.open)return;
          if(studio.returnValue==="saved"){
            row.saved=true;row.enabled=studio.dataset.enabled==="true";notice="Saved “"+row.title+"”.";
            refreshRows([row]);
          }
          display();
          (row.card.hidden?filter:row.button).focus({preventScroll:true});
          dlg.scrollTop=returnTop;
        },{once:true});
      }catch(error){
        notice=error.message;opening=false;display();
      }
    }
    for(const entry of clips){
      const card=document.createElement("article");card.className="cover-preview-card";
      card.innerHTML='<button type="button"><img alt="" width="90" height="160"><strong></strong><span class="cover-preview-adjust">Adjust</span></button><small></small><div class="cover-capture-status"><span></span><progress aria-label="Capturing cover frame" hidden></progress><button type="button" data-capture-retry hidden>Retry capture</button></div>';
      const row={...entry,card,button:card.querySelector("button"),image:card.querySelector("img"),note:card.querySelector("small"),version:0,notes:null,layers:null,
        meter:card.querySelector("progress"),message:card.querySelector(".cover-capture-status span"),retry:card.querySelector("[data-capture-retry]")};
      card.querySelector("strong").textContent=row.title;
      row.button.setAttribute("aria-label","Adjust "+row.title);row.button.onclick=()=>adjust(row);
      row.retry.onclick=()=>refreshRows([row]);
      if(row.saved){state(row,"queued","Loading saved cover…");queue.push(row);}
      else state(row,"missing","No cover yet");
      grid.append(card);rows.push(row);
    }
    generate.onclick=async()=>{
      if(generating || opening)return;
      generating=true;display();
      try{
        await window.prepareToolSwitch();
        const missing=rows.filter(row=>!row.saved);
        let created=0,failed=0;
        for(const [index,row] of missing.entries()){
          if(!dlg.open || OUT!==project)break;
          if(row.saved)continue;
          notice="Generating "+(index+1)+" of "+missing.length+"…";
          state(row,"generating","Preparing cover…");display();
          try{
            const result=await api("/api/generate-cover",{out:row.project,clip:row.clip});
            row.saved=true;if(result.created)created++;
            if(dlg.open)refreshRows([row]);
          }catch(e){
            failed++;state(row,"missing",e.message.replace(/^ValueError: /,""));
          }
        }
        notice=created+" generated"+(failed?" · "+failed+" need manual review":"")+".";
      }catch(e){notice=e.message;}
      finally{
        try{
          if(OUT===project){
            const data=await api("/api/project?"+new URLSearchParams({out:project}));
            if(OUT===project)load(data);
          }
        }catch(e){notice=e.message;}
        generating=false;display();
      }
    };
    filter.onchange=display;dlg.querySelector("[data-close]").onclick=()=>dlg.close();
    dlg.onkeydown=e=>e.stopPropagation();
    dlg.addEventListener("close",()=>{
      controller.abort();dlg.remove();
      const target=opener?.isConnected?opener:document.querySelector("[data-cover-preview]");
      target?.focus({preventScroll:true});
    },{once:true});
    document.body.append(dlg);dlg.showModal();display();checkQueue();
  }
  return {plan,enabled,activate,mount,opening,paint,timing,settled:()=>timingWrite,captureSettled:()=>Promise.all(captures.values()),controls,set,capture,expand,applyAll,gallery};
})();
