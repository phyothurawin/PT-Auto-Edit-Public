// Desktop frames and source-timed zooms share the existing review transport.
const ScreenEdit = (() => {
  let draft = null, chosen = "", callId = "", picking = null, drag = null, matteTimer, busy = false;
  let backgroundId="", layerDraft=null;
  let previewZoom=null, gesture=null, saving=false;
  const bound=(v,lo,hi)=>Math.max(lo,Math.min(hi,v));
  const key = () => JSON.stringify([OUT,CUR]);
  const saved = () => ({...D.screen_defaults,...D.p.desktop_default,...dec(CUR).desktop});
  const style = () => draft?.key === key() ? draft.value : saved();
  const zooms = () => dec(CUR).screen_zooms || [];
  const currentCall = () => (dec(CUR).screen_callouts||[]).find(v=>v.id===callId);
  const current = () => zooms().find(z=>z.id===chosen);
  const options = (list,active) => list.map(([id,label])=>`<option value="${esc(id)}" ${active===id?"selected":""}>${esc(label)}</option>`).join("");
  const num = (v,min,max,step,fn) => `<input type="number" value="${v}" min="${min}" max="${max}" step="${step}" onchange="${fn}">`;
  function output() {
    return D.screen_output;
  }
  const bgView=()=>dec(CUR).source_views?.find(v=>v.id===backgroundId);
  const viewStyle=v=>layerDraft?.key===key() && layerDraft.id===v.id?layerDraft.value:v.desktop;
  function editingStyle(){const v=bgView();return v?{...D.screen_defaults,mode:"off",...viewStyle(v)}:style();}
  function selectBackground(id){backgroundId=id;layerDraft=null;dTab("frame");redraw();}
  function followSelection(id){
    if(backgroundId && backgroundId!==id){backgroundId=id;layerDraft=null;}
  }
  async function useStyle(value){
    if(bgView())layerDraft={key:key(),id:backgroundId,value};
    else draft={key:key(),value};
    await save();redraw();
  }
  function controls() {
    const cfg=editingStyle();
    const fields=[["padding","Padding",35]];
    if(!SourceViews.active())fields.push(["radius","Corner radius",25],["shadow","Drop shadow",100]);
    return `<div class="tsec screen-edit" id="screen-tools"><h4>Background</h4><div class="pt-options"><button aria-pressed="${!bgView()}" onclick="ScreenEdit.selectBackground('')">Canvas</button>${SourceViews.selected()?`<button aria-pressed="${!!bgView()}" onclick="ScreenEdit.selectBackground(SourceViews.selected().id)">Selected layer · ${SourceViews.selected().kind}</button>`:""}</div>
      <div class="pt-options" role="group" aria-label="Background mode">${[["off","None"],["wallpaper","Wallpaper"],["color","Color"],["gradient","Gradient"],["image","Image"]].map(([id,label])=>`<button aria-pressed="${cfg.mode===id}" onclick="ScreenEdit.mode('${id}')">${label}</button>`).join("")}</div>
      ${cfg.mode==="wallpaper"?`<div class="pt-options" role="group" aria-label="Wallpaper">${D.screen_presets.map(n=>`<button aria-pressed="${n===cfg.preset}" onclick="ScreenEdit.preset('${n}')"><i class="pt-swatch" style="background-image:url('/wallpaper-swatch/${n}')"></i>${n}</button>`).join("")}</div>`:""}
      ${cfg.mode==="color"||cfg.mode==="gradient"?`<label>Color <input type="color" value="${cfg.color}" oninput="ScreenEdit.set('color',this.value)"></label>`:""}
      ${cfg.mode==="gradient"?`<div class="options"><label>End color <input type="color" value="${cfg.end_color}" oninput="ScreenEdit.set('end_color',this.value)"></label><label>Angle ° ${num(cfg.angle,0,360,1,"ScreenEdit.set('angle',+this.value)")}</label></div>`:""}
      ${cfg.mode==="image"?'<button onclick="ScreenEdit.importImage()">Choose another image…</button>':""}
      ${cfg.mode==="off"?"":fields.map(([k,label,max])=>`<label>${label} <output>${cfg[k]}%</output><input type="number" class="pt-scrub" min="0" max="${max}" value="${cfg[k]}" oninput="this.previousElementSibling.value=this.value+'%';ScreenEdit.set('${k}',+this.value)"></label>`).join("")}
      <div class="row"><button class="go" onclick="ScreenEdit.save()">Apply background</button>${bgView()?"":'<button onclick="ScreenEdit.makeDefault()" data-bulk>Apply to all</button>'}</div>
      ${Styles.bar("desktop")}</div>`;
  }
  function extraControls(){
    const calls=dec(CUR).screen_callouts||[], call=calls.find(c=>c.id===callId);
    return `<div class="tsec screen-edit">
      ${pickerHelp(true)}
      <details ${call?"open":""}><summary>Arrows and labels</summary>
        ${calls.length?`<label>Callout <select onchange="ScreenEdit.selectCall(this.value)"><option value="">New callout</option>${options(calls.map(c=>[c.id,mt(c.start)+" "+(c.label||"Arrow")]),callId)}</select></label>`:""}
        <label>Label <input id="screen-label" maxlength="72" placeholder="Optional for arrows" value="${esc(call?.label||"")}"></label>
        <label>Placement <select id="screen-side">${options([["right","Arrow from right"],["left","Arrow from left"],["label","Label only"]],call?.side||"right")}</select></label>
        ${call?`<div class="options"><label>Start (s) <input type="number" id="call-start" value="${call.start}" step=".01"></label><label>End (s) <input type="number" id="call-end" value="${call.end}" step=".01"></label></div><button onclick="ScreenEdit.callout(true)">Save callout</button> <button onclick="ScreenEdit.removeCall()">Remove callout</button>`:""}
        <button onclick="ScreenEdit.callout(false)">${call?"Pick callout position":"Place callout at playhead"}</button>${call?Styles.bar("callout"):""}</details>
      </div>`;
  }
  function pickerHelp(call) {
    if(!isPicking() || Boolean(picking.call)!==call)return "";
    const hint=call?"Click the callout position.":"Drag a box around the area to enlarge, or click a point to keep the current scale.";
    return `<p role="status">${hint} <button id="screen-center" onclick="ScreenEdit.center()">Use center</button> <button onclick="ScreenEdit.cancel()">Cancel</button></p>`;
  }
  function zoomField(name,label,value,min,max,step,rate) {
    const id="zoom-"+name;
    const events=`oninput="ScreenEdit.adjust('${name}',this,false)" onchange="ScreenEdit.adjust('${name}',this,true)"`;
    return `<div class="zoom-param"><label for="${id}">${label}</label>
      <input id="${id}" type="number" class="pt-scrub" min="${min}" max="${max}" step="${step}" value="${value}" data-scrub-rate="${rate}"
       title="Drag to adjust · Shift for fine control · Click to type" ${events}></div>`;
  }
  function timingBounds(z) {
    const part=flow(CUR).find(p=>p.s<=z.start+.001 && z.end<=p.e+.001);
    if(!part)return null;
    const others=zooms().filter(other=>other.id!==z.id);
    return [Math.max(part.s,...others.filter(r=>r.end<=z.start).map(r=>r.end)),
      Math.min(part.e,...others.filter(r=>r.start>=z.end).map(r=>r.start))];
  }
  function drawZoom() {
    const panel=$("#zoomtab");
    if(!CUR || !D){panel.replaceChildren();return;}
    const z=current(), times=z && timingBounds(z);
    const toTime=v=>+v.toFixed(4);
    const fields=z?[
      ...(times?[zoomField("start","Start (s)",z.start,toTime(times[0]),toTime(z.end-.12),.001,.02),
                zoomField("end","End (s)",z.end,toTime(z.start+.12),toTime(times[1]),.001,.02)]:[]),
      zoomField("scale","Magnification (×)",z.scale,1,5,.001,.012),
      zoomField("x","Horizontal focus (%)",+(z.x*100).toFixed(2),0,100,.01,.35),
      zoomField("y","Vertical focus (%)",+(z.y*100).toFixed(2),0,100,.01,.35)].join(""):"";
    panel.innerHTML=`<div class="tsec screen-edit">
      <label><input type="checkbox" ${!!dec(CUR).intro_zoom?"checked":""} onchange="decide('introzoom',{value:this.checked})"> Centered zoom-out at start</label>
      <div class="row"><button class="go" onclick="ScreenEdit.pick()">Add zoom at playhead</button>
      <button title="Copy the preceding zoom to the playhead. Inside a zoom, keep its timing and replace its framing." onclick="ScreenEdit.usePrevious()">Use previous zoom</button></div>${pickerHelp(false)}
      ${zooms().length?`<div class="pt-options zoom-list" role="group" aria-label="Screen zooms">${zooms().map(v=>`<button data-id="${esc(v.id)}" onclick="ScreenEdit.select(this.dataset.id)" aria-pressed="${chosen===v.id}">${mt(v.start)} – ${mt(v.end)}</button>`).join("")}</div>`:""}
      ${z?`${times?"":'<p>This zoom crosses a changed cut. Remove it and place it inside a kept segment to set new times.</p>'}<div class="zoom-fields">${fields}</div><div class="row"><button onclick="ScreenEdit.pick(true)">Reselect area</button> <button onclick="ScreenEdit.remove()">Remove zoom</button></div>`:""}
    ${z?Styles.bar("zoom"):""}</div>`;
  }
  function isPicking(){return Boolean(picking && picking.key===key());}
  function clearPicker(){
    picking=null;gesture=null;
    const area=$("#screen-area");if(area)area.hidden=true;
    const target=$("#screen-focus-target");if(target)target.hidden=true;
  }
  function clearSelection(){backgroundId="";layerDraft=null;clearPicker();chosen="";callId="";previewZoom=null;}
  function leavePickerUnless(visible){if(picking && !visible(picking.call?"frame":"zoom")){clearPicker();if(D && CUR)layFrame();}}
  const memoryKey=()=>"ptPreviousZoom:"+OUT;
  function remember(z){try{localStorage.setItem(memoryKey(),JSON.stringify([CUR,z.id]));}catch{}}
  function previous(time, active) {
    const earlier=zooms().filter(z=>z.end<=time+.00001 && z.id!==active?.id)
                         .sort((a,b)=>b.end-a.end)[0];
    if(earlier)return earlier;
    try {
      const [clipName,id]=JSON.parse(localStorage.getItem(memoryKey())||"[]");
      if(clipName && (clipName!==CUR || id!==active?.id))
        return D.p.decisions[clipName]?.screen_zooms?.find(z=>z.id===id);
    } catch {}
  }
  function availableEnd(time) {
    const part=flow(CUR).find(p=>p.s<=time && time<p.e);
    if(!part || zooms().some(z=>z.start<=time && time<z.end))return time;
    return Math.min(part.e,...zooms().filter(z=>z.start>time).map(z=>z.start));
  }
  async function usePrevious() {
    if(saving)return;
    const time=V().currentTime, active=zooms().find(z=>z.start<=time && time<z.end);
    const source=previous(time,active);
    if(!source)return say("Add or select a zoom first, then move the playhead to reuse it.");
    if(!flow(CUR).some(p=>p.s<=time && time<p.e))return say("Put the playhead inside a kept segment.");
    const end=Math.min(availableEnd(time),time+source.end-source.start);
    if(!active && end-time<.12-1e-8)return say("Leave at least 0.12 seconds for the zoom.");
    const entry=active || {id:crypto.randomUUID(),start:time,end};
    clearPicker();V().pause();
    await storeZoom({...entry,x:source.x,y:source.y,scale:source.scale},true);
  }
  async function storeZoom(z,seek=false) {
    if(saving)return;
    saving=true;
    const context=key(), panel=$("#zoomtab"), active=document.activeElement;
    const field=panel.contains(active) && active.tagName==="INPUT"?active.id:"";
    panel.inert=true;
    try {
      await decide("screenzoom",{value:z});
      if(key()===context) {
        chosen=z.id;Adjustment.pick("zoom",z.id);remember(z);
        if(seek)V().currentTime=(z.start+z.end)/2;
      }
    } finally {
      saving=false;previewZoom=null;panel.inert=false;
      if(key()===context){
        drawZoom();layFrame();drawStrip();
        if(field && document.activeElement===document.body)document.getElementById(field)?.focus({preventScroll:true});
      }
    }
  }
  function adjust(k,input,commit) {
    const z=current();if(!z||saving)return;
    if(input.value===""||!Number.isFinite(input.valueAsNumber)){if(commit)drawZoom();return;}
    const value=bound(input.valueAsNumber,+input.min,+input.max);
    if(commit)input.value=value;
    const updated={...z,[k]:["x","y"].includes(k)?value/100:value};
    if(Math.abs(z[k]-updated[k])<1e-8) {
      previewZoom=null;layFrame();
      const [a,b]=VIEW || [0,D.p.duration];strip(a,b);
      if(commit)drawZoom();
      return;
    }
    if(commit)return storeZoom(updated);
    previewZoom={key:key(),value:updated};
    V().pause();
    const ramp=Math.min(.32,(updated.end-updated.start)/2);
    if(k==="start"||k==="end"||V().currentTime<updated.start+ramp||V().currentTime>updated.end-ramp)
      V().currentTime=(updated.start+updated.end)/2;
    layFrame();
    const [a,b]=VIEW || [0,D.p.duration];strip(a,b);
  }
  function set(k,v) {
    if(bgView())layerDraft={key:key(),id:backgroundId,value:{...editingStyle(),[k]:v}};
    else draft={key:key(),value:{...style(),[k]:v}};
    layFrame();layCard();
  }
  function preset(value){set("preset",value);redraw();}
  function redraw() { drawFrame();drawZoom();SourceViews.draw();layFrame();layCard(); }
  async function importImage() {
    const before=key(), target=backgroundId, pick=await api("/api/pick",{file:true,kind:"wallpaper"});
    if(!pick.folder || key()!==before || target!==backgroundId) { redraw();return; }
    const result=await api("/api/desktop-import",{file:pick.folder});
    if(key()===before && target===backgroundId) { set("image",result.image);set("mode","image");redraw(); }
  }
  async function mode(m) {
    if(m==="image"&&!editingStyle().image) { await importImage();return; }
    set("mode",m);redraw();
  }
  async function save(){
    const old=layerDraft;
    if(bgView() && old?.key===key() && old.id===backgroundId){
      await decide("viewdesktop",{id:old.id,value:old.value});if(layerDraft===old)layerDraft=null;
    }else await saveCanvas();
  }
  async function saveCanvas() {
    const old=draft;
    if(old?.key===key()) { await decide("desktop",{value:old.value});if(old===draft)draft=null; }
  }
  async function flushBackgrounds(){
    await saveCanvas();
    if(bgView() && layerDraft?.key===key())await save();
  }
  async function makeDefault() {
    if(!confirm("Use this desktop background for every clip in this project?"))return;
    await save();await decide("desktopdefault",{});
  }
  // Keep the two decoded canvas mattes ready across timeline boundaries.
  const matteImages=new Map();
  function matteImage(url){
    if(!matteImages.has(url)){
      const img=new Image();img.alt="";img.dataset.url=url;img.src=url;
      if(matteImages.size>=4)matteImages.delete(matteImages.keys().next().value);
      matteImages.set(url,img);
    }
    return matteImages.get(url);
  }
  function layout(st, sourceW, sourceH, screenActive) {
    const cfg=style(), sw=st.clientWidth,sh=st.clientHeight;
    if(!sw||!sh||!sourceW||!sourceH)return;
    const [ow,oh]=output(), k=Math.min(sw/ow,sh/oh),w=ow*k,h=oh*k;
    const plate=$("#desk-matte"), framed=cfg.mode!=="off";
    $("#composition-window").style.clipPath=`inset(${(sh-h)/2}px ${(sw-w)/2}px)`;
    const pad=framed?Math.min(w,h)*cfg.padding/100:0;
    const fill=!framed && !screenActive && D.source_fill;
    const visibleWidth=fill?sourceW*(1-2*(D.p.pillar_fraction||0)):sourceW;
    const visibleHeight=fill?sourceH*(1-2*(D.p.letter_fraction||0)):sourceH;
    const factor=(fill?Math.max:Math.min)((w-2*pad)/visibleWidth,(h-2*pad)/visibleHeight);
    $("#desk-plane").style.transform=factor===1?"":`scale(${factor})`;
    const desk=$("#desk-plane");
    if(screenActive && plate.nextElementSibling!==desk)desk.before(plate);
    if(!screenActive && desk.nextElementSibling!==plate)desk.after(plate);
    if(framed) {
      Object.assign(plate.style,{left:(sw-w)/2+"px",top:(sh-h)/2+"px",width:w+"px",height:h+"px"});
      const url=mode=>"/api/desktop-matte?"+new URLSearchParams({out:OUT,clip:CUR,views:String(mode),canvas:output().join("x"),style:JSON.stringify(cfg)});
      const desired=url(screenActive);
      if(plate.dataset.pending!==desired && plate.dataset.url!==desired){
        clearTimeout(matteTimer);plate.dataset.pending=desired;
        const swap=()=>{
          if(plate.dataset.pending!==desired || !plate.isConnected)return;
          const next=matteImage(desired);
          next.id="desk-matte";next.hidden=false;next.style.cssText=plate.style.cssText;
          delete next.dataset.pending;plate.removeAttribute("id");delete plate.dataset.pending;
          plate.replaceWith(next);
          if(SourceViews.active())matteImage(url(!screenActive));
        };
        if(matteImages.has(desired))swap();else matteTimer=setTimeout(swap,40);
      }else if(plate.dataset.url===desired && plate.dataset.pending){
        clearTimeout(matteTimer);delete plate.dataset.pending;
      }
    }else if(plate.dataset.pending){
      clearTimeout(matteTimer);delete plate.dataset.pending;
    }
    plate.hidden=!framed;
    const callLayer=$("#source-callouts"), frame=pictureAtPlayhead();
    Object.assign(callLayer.style,{left:(sw-sourceW)/2+"px",top:(sh-sourceH)/2+"px",width:sourceW+"px",height:sourceH+"px",
      transform:`translate(${frame.x*sourceW}px,${frame.y*sourceH}px) scale(${frame.s*(frame.sx??1)},${frame.s*(frame.sy??1)})`});
    const now=V().currentTime, active=(dec(CUR).screen_callouts||[]).filter(c=>c.start<=now&&now<c.end);
    const originals=active.map(c=>D.p.decisions[CUR]?.screen_callouts?.find(v=>v.id===c.id)||c);
    const signature=JSON.stringify([OUT,CUR,screenActive,originals]);
    if(callLayer.dataset.key!==signature) {
      callLayer.dataset.key=signature;
      callLayer.replaceChildren(...originals.map(c=>{const img=new Image();img.alt=c.label||"Arrow";img.dataset.calloutId=c.id;
        img.src="/api/screen-callout?"+new URLSearchParams({out:OUT,clip:CUR,id:c.id,views:String(screenActive),v:JSON.stringify(c)});return img;}));
    }
    for(const [i,c] of active.entries()){
      const original=originals[i], img=callLayer.children[i];
      img.style.filter=graphicLook("callout/"+c.id,Styles.recipe("callout/"+c.id));
      img.style.transformOrigin=original.x*100+"% "+original.y*100+"%";
      img.style.transform=original===c?"":`translate(${100*(c.x-original.x)}%,${100*(c.y-original.y)}%) scale(${(c.size||1)*(c.stretchX||1)/((original.size||1)*(original.stretchX||1))},${(c.size||1)*(c.stretchY||1)/((original.size||1)*(original.stretchY||1))})`;
    }
    const clipper=$("#zoom-clip");
    clipper.style.clipPath=`inset(${(sh-sourceH)/2}px ${(sw-sourceW)/2}px)`;
    const time=V().currentTime, part=CUR && flow(CUR).find(r=>r.s<=time&&time<r.e);
    const live=previewZoom?.key===key()?previewZoom.value:null;
    const z=!isPicking() && part && (live || zooms().find(r=>r.start<=time&&time<r.end));
    const plane=$("#zoom-plane");
    plane.style.transform="";
    if(z) {
      const a=Math.max(part.s,z.start),b=Math.min(part.e,z.end),ramp=Math.min(.32,(b-a)/2);
      if(b-a>=.12-1e-8) {
        const u=Math.min(1,Math.max(0,Math.min(time-a,b-time)/ramp)), ease=u*u*(3-2*u);
        const axis=(factor,focus,dim)=>{
          const zoom=Math.max(1,z.scale*factor),inset=1-1/zoom,size=1/(1-inset*ease);
          return [(inset/2-Math.max(0,Math.min(inset,focus-.5/zoom)))*ease*size*dim,size];
        };
        const [dx,sx]=axis(z.stretchX??1,z.x,sourceW),[dy,sy]=axis(z.stretchY??1,z.y,sourceH);
        plane.style.transform=`translate(${dx}px,${dy}px) scale(${sx},${sy})`;
      }
    }
    const target=$("#screen-focus-target");
    target.hidden=!(picking && picking.key===key());
    if(!target.hidden)Object.assign(target.style,{width:sourceW*factor+"px",height:sourceH*factor+"px",left:(sw-sourceW*factor)/2+"px",top:(sh-sourceH*factor)/2+"px"});
  }
  function select(id,stay=false) {
    chosen=id;const z=current();
    clearPicker();previewZoom=null;
    if(z){Adjustment.pick("zoom",id);remember(z);if(!stay)V().currentTime=(z.start+z.end)/2;}
    dTab("zoom");drawZoom();layFrame();drawStrip();
  }
  async function remove() { if(current())await decide("screenzoomremove",{id:chosen});chosen="";redraw(); }
  function selectCall(id,stay=false) {callId=id;const c=(dec(CUR).screen_callouts||[]).find(v=>v.id===id);if(c){Adjustment.pick("callout",id);if(!stay)V().currentTime=(c.start+c.end)/2;Styles.setTarget("callout/"+c.id);}redraw();}
  async function removeCall() {await decide("screencalloutremove",{id:callId});selectCall("");}
  async function callout(saveOnly) {
    SourceViews.closeEditor();
    const time=V().currentTime, part=flow(CUR).find(r=>r.s<=time&&time<r.e);
    const old=(dec(CUR).screen_callouts||[]).find(v=>v.id===callId);
    if(!old&&(!part||part.e-time<.12))return say("Put the playhead inside a kept segment.");
    const c={...(old||{id:crypto.randomUUID(),start:time,end:Math.min(time+2.5,part.e)}),label:$("#screen-label").value.trim(),side:$("#screen-side").value};
    if(old){c.start=Number($("#call-start").value);c.end=Number($("#call-end").value);}
    if(c.side==="label"&&!c.label)return say("Enter the label to place.");
    if(saveOnly){await decide("screencallout",{value:c});return;}
    V().pause();picking={key:key(),value:c,call:true};redraw();$("#screen-center")?.focus();
  }
  function cancel() {clearPicker();redraw();}
  function pick(existing=false) {
    if(saving || (existing && !current()))return;
    SourceViews.closeEditor();
    const time=V().currentTime, end=Math.min(time+2.5,availableEnd(time));
    if(!existing && end-time<.12-1e-8)return say("Move the playhead into a kept segment with room for a zoom.");
    clearPicker();
    if(existing && !(current().start<=time && time<current().end)) V().currentTime=(current().start+current().end)/2;
    V().pause();
    picking={key:key(),value:existing?{...current()}:{id:crypto.randomUUID(),start:time,end,scale:1.8}};
    redraw();
    if(existing)showArea(current(),1/current().scale);
    $("#screen-center")?.focus();
  }
  function center() {return place({x:.5,y:.5});}
  function point(ev,target) {
    const box=target.getBoundingClientRect();
    return {x:bound((ev.clientX-box.left)/box.width,0,1),y:bound((ev.clientY-box.top)/box.height,0,1)};
  }
  function areaBetween(a,b) {
    // Equal normalized extents preserve the source aspect ratio, including for portrait.
    const size=bound(Math.max(Math.abs(a.x-b.x),Math.abs(a.y-b.y)),.2,1);
    return {x:bound((a.x+b.x)/2,size/2,1-size/2),y:bound((a.y+b.y)/2,size/2,1-size/2),size};
  }
  function showArea(focus,size) {
    const area=$("#screen-area");
    Object.assign(area.style,{left:100*bound(focus.x-size/2,0,1-size)+"%",
      top:100*bound(focus.y-size/2,0,1-size)+"%",width:100*size+"%",height:100*size+"%"});
    area.hidden=false;
  }
  function beginArea(ev) {
    if(!isPicking() || picking.call || ev.button!==0 || !ev.isPrimary)return;
    const target=ev.currentTarget, id=ev.pointerId, start=point(ev,target), owner=picking;
    const area=$("#screen-area"), x0=ev.clientX,y0=ev.clientY;
    const token={};gesture=token;
    let moved=false;
    ev.preventDefault();target.setPointerCapture(id);
    const live=e=>{
      if(e.pointerId!==id || gesture!==token || picking!==owner)return;
      moved ||= Math.hypot(e.clientX-x0,e.clientY-y0)>=4;
      if(!moved)return;
      const r=areaBetween(start,point(e,target));
      showArea(r,r.size);
    };
    const finish=e=>{
      if(e.pointerId!==id)return;
      const valid=gesture===token && picking===owner && isPicking();
      if(valid && e.type==="pointerup")live(e);
      target.removeEventListener("pointermove",live);
      for(const type of ["pointerup","pointercancel","lostpointercapture"])target.removeEventListener(type,finish);
      if(gesture===token){gesture=null;area.hidden=true;}
      if(!valid || e.type!=="pointerup")return;
      const end=point(e,target);
      if(!moved){place(end);return;}
      const r=areaBetween(start,end);place({x:r.x,y:r.y,scale:1/r.size});
    };
    target.addEventListener("pointermove",live);
    for(const type of ["pointerup","pointercancel","lostpointercapture"])target.addEventListener(type,finish);
  }
  function targetClick(ev) {
    if(!isPicking())return;
    if(ev.detail===0)return center();
    if(picking.call)return place(point(ev,ev.currentTarget));
  }
  async function place(values) {
    if(!isPicking())return;
    const z={...picking.value,...values}, call=picking.call;
    clearPicker();
    if(call) {
      const f=pictureAtPlayhead();
      z.x=Math.max(0,Math.min(1,.5+(z.x-.5-f.x)/f.s));z.y=Math.max(0,Math.min(1,.5+(z.y-.5-f.y)/f.s));
      callId=z.id;try{await decide("screencallout",{value:z});}finally{redraw();}return;
    }
    await storeZoom(z,true);
  }
  function strip(a,b) {
    const lane=$("#zoomstrip"), list=zooms();
    lane.hidden=lane.previousElementSibling.hidden=!list.length;
    if(drag)return;
    lane.replaceChildren();
    for(const savedZoom of list) {
      const z=previewZoom?.key===key() && previewZoom.value.id===savedZoom.id ? previewZoom.value : savedZoom;
      if(z.end<=a||z.start>=b)continue;
      const button=document.createElement("button");button.type="button";button.dataset.transformRef=Adjustment.ref("zoom",z.id);button.title="Screen zoom "+mt(z.start)+" – "+mt(z.end);
      button.setAttribute("aria-label",button.title);
      button.setAttribute("aria-pressed",String(z.id===chosen));
      button.innerHTML='<i data-edge="start"></i>Zoom<i data-edge="end"></i>';
      const place=(s,e)=>{button.style.left=(100*(Math.max(a,s)-a)/(b-a))+"%";button.style.width=(100*(Math.min(b,e)-Math.max(a,s))/(b-a))+"%";};
      place(z.start,z.end);
      button.onkeydown=e=>{if(e.key==="Enter"||e.key===" "){e.preventDefault();select(z.id,true);}};
      button.onpointerdown=e=>{
        e.preventDefault();const edge=e.target.dataset.edge, start=e.clientX,limits=timingBounds(z);
        if(!limits)return select(z.id,true);
        const [first,last]=limits;
        let s=z.start,t=z.end;
        drag=button;button.setPointerCapture(e.pointerId);
        button.onpointermove=ev=>{
          const d=(ev.clientX-start)*(b-a)/lane.clientWidth;
          if(edge==="start")s=Math.max(first,Math.min(t-.12,z.start+d));
          else if(edge==="end")t=Math.max(s+.12,Math.min(last,z.end+d));
          else {s=Math.max(first,Math.min(last-(z.end-z.start),z.start+d));t=s+z.end-z.start;}
          place(s,t);
        };
        button.onpointercancel=()=>{drag=null;strip(a,b);};
        button.onpointerup=async ev=>{
          drag=null;button.onpointermove=null;
          if(Math.abs(ev.clientX-start)<3)return select(z.id,true);
          await storeZoom({...z,start:s,end:t});
        };
      };
      lane.append(button);
    }
  }
  return {bgView,controls,extraControls,style,output,layout,strip,selectCall,callout,removeCall,set,mode,preset,importImage,save,flushBackgrounds,makeDefault,select,adjust,remove,pick,cancel,targetClick,beginArea,center,usePrevious,drawZoom,isPicking,leavePickerUnless,clearSelection,current,currentCall,useStyle,viewStyle,selectBackground,followSelection,editingStyle};
})();
