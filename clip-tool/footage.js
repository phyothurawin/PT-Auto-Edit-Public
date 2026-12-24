// Silent insert media share the original recording clock with the layer tracks.
const Footage = (() => {
  const players = new Map();
  const blurFrame=document.createElement("canvas");
  let placing=null;
  let selected = "", owner = "", live = null, saving = null, visible = [];
  const rows = () => (CUR && D && dec(CUR).footage) || [];
  const row = () => rows().find(r => r.id === selected);
  const context = () => JSON.stringify([OUT,CUR]);
  function dispose(id,el) {
    players.delete(id);
    el.onerror = el.onload = el.onseeked = el.onloadeddata = null;
    if (el.tagName === "VIDEO") { el.pause(); el.removeAttribute("src"); el.load(); el.remove(); }
  }
  function resetPlayers() {
    for (const [id,el] of players) dispose(id,el);
  }
  function player(r) {
    if(players.has(r.id) && players.get(r.id).dataset.file!==r.file)dispose(r.id,players.get(r.id));
    if (players.has(r.id)) return players.get(r.id);
    const el = r.still ? new Image() : document.createElement("video");
    const url = "/api/footage-file?" + new URLSearchParams({out:OUT,clip:CUR,id:r.id,revision:r.file});el.dataset.file=r.file;
    if (!r.still) {
      el.muted = true; el.playsInline = true; el.preload = "auto";
      el.setAttribute("aria-hidden","true"); el.className="footage-decoder"; document.body.append(el);
    }
    const refresh = () => { if (players.get(r.id)===el) { paint(); SourceViews.paint(); } };
    el.onload = el.onloadeddata = el.onseeked = () => requestAnimationFrame(refresh);
    el.onerror = () => {
      if (!r.still && !el.dataset.proxy) { el.dataset.proxy="1"; el.src=url+"&proxy=1"; }
      else say("Could not load footage: "+r.name);
    };
    players.set(r.id,el); el.src=url; return el;
  }
  function paint() {
    const cv=$("#footage-canvas");
    if (!cv) return;
    if (owner!==context()) { endPlace();resetPlayers(); owner=context(); live=null; visible=[]; }
    const list=rows(), v=V(), t=v.currentTime;
    const split=list.length && TrackStack.custom(), front=list.length && TrackStack.front();
    const screenOn=list.length && (SourceViews.visibleAt(t)&1);
    visible = list.length && !$("#C").classList.contains("setup") && flow(CUR).some(s=>s.s<=t && t<s.e)
      ? list.map(r=>live?.id===r.id ? live : r).filter(r=>r.start<=t && t<r.end && (!r.aiCard || detailAllowed("aicard")) &&
          (r.target==="screen" ? screenOn : front.includes(r.aiCard?"graphic":"footage"))) : [];
    for (const [id,el] of players) {
      if (!list.some(r=>r.id===id)) dispose(id,el);
      else if (!visible.some(r=>r.id===id) && el.tagName==="VIDEO" && !el.paused) el.pause();
    }
    for (const r of visible) {
      const el=player(r); if (r.still || el.readyState<1) continue;
      const length = r.duration || el.duration;
      if (!(length > 0 && Number.isFinite(length))) continue;
      el.loop = r.offset + r.end - r.start > length + .000001;
      const time = (r.offset + t - r.start) % length;
      if (!el.seeking && Math.abs(el.currentTime-time)>(v.paused || v.seeking ? .018 : .13)) el.currentTime=time;
      el.playbackRate=v.playbackRate;
      if (v.paused || v.seeking) el.pause();
      else if (el.paused && el.readyState>=2) el.play().catch(()=>{});
    }
    const floating=visible.filter(r=>r.target==="canvas");
    paintCanvas(cv, split ? floating.filter(r=>!r.aiCard) : floating);
    paintCanvas($("#graphic-canvas"), split ? floating.filter(r=>r.aiCard) : []);
  }
  function paintCanvas(cv, floating) {
    cv.hidden=!floating.length;
    if (cv.hidden) return;
    const st=cv.parentElement, [ow,oh]=ScreenEdit.output(), fit=Math.min(st.clientWidth/ow,st.clientHeight/oh);
    const w=Math.max(1,Math.round(ow*fit)),h=Math.max(1,Math.round(oh*fit));
    Object.assign(cv.style,{width:w+"px",height:h+"px",left:(st.clientWidth-w)/2+"px",top:(st.clientHeight-h)/2+"px"});
    const ratio=Math.min(devicePixelRatio||1,2);
    if(cv.width!==Math.round(w*ratio)||cv.height!==Math.round(h*ratio)){cv.width=Math.round(w*ratio);cv.height=Math.round(h*ratio);}
    const ctx=cv.getContext("2d");ctx.clearRect(0,0,cv.width,cv.height);
    for (const r of floating) {
      const el=players.get(r.id); if (!ready(el)) continue;
      drawMedia(ctx,r,el,0,0,cv.width,cv.height,false);
    }
  }
  function ready(el) { return el && (el.tagName==="IMG" ? el.complete && el.naturalWidth : el.readyState>=2 && !el.seeking); }
  function envelope(r,t){
    let a=r.entrance&&r.entrance!=="none"?(r.inSeconds??.35):0,b=r.exit&&r.exit!=="none"?(r.outSeconds??.35):0;
    const len=r.end-r.start,k=Math.min(1,len/(a+b||1));a*=k;b*=k;
    const clamp=n=>Math.max(0,Math.min(1,n)),first=a?clamp(1-(t-r.start)/a):0,last=b?clamp(1-(r.end-t)/b):0;
    const ease=n=>(1-Math.cos(n*Math.PI))/2;
    return {alpha:1-first-last,blur:(r.entrance==="blur"?first:0)+(r.exit==="blur"?last:0),
      zoom:1+({"zoom-in":-.18,"zoom-out":.18}[r.entrance]||0)*ease(first)+({"zoom-in":.18,"zoom-out":-.18}[r.exit]||0)*ease(last)};
  }
  function mediaRect(r,el,w,h,screen,aspect){
    const e=envelope(r,V().currentTime),sw=el.videoWidth||el.naturalWidth,sh=el.videoHeight||el.naturalHeight;
    const cfg=ShotBackground.value("footage",r.id,r.desktop);
    const contentW=cfg && screen && aspect ? sh*aspect : sw;
    const sx=screen&&aspect?w/(h*aspect):1;
    const k=(screen?Math.max(w/(contentW*sx),h/sh)*(r.screenScale??1):Math.min(w/sw,h/sh)*r.scale)*e.zoom;
    const dw=contentW*k*sx*(r.stretchX??1),dh=sh*k*(r.stretchY??1),left=(screen?(r.screenX??.5):r.x)*w-dw/2,top=(screen?(r.screenY??.5):r.y)*h-dh/2;
    return {dw,dh,left,top,e};
  }
  function hit(x,y,screen=false,track="media"){
    const box=screen?SourceViews.screenArea():$(track==="graphic"?"#graphic-canvas":"#footage-canvas").getBoundingClientRect();
    if(!box||x<box.left||x>=box.left+box.width||y<box.top||y>=box.top+box.height)return null;
    for(let i=visible.length-1;i>=0;i--){
      const r=visible[i],el=players.get(r.id);
      if((r.target==="screen")!==screen||!ready(el))continue;
      if(track!=="media" && (r.aiCard?"graphic":"footage")!==track)continue;
      const rect=mediaRect(r,el,box.width,box.height,screen,box.aspect),u=x-box.left-rect.left,v=y-box.top-rect.top;
      if(rect.e.alpha>.03 && u>=0 && u<rect.dw && v>=0 && v<rect.dh)return r.id;
    }
    return null;
  }
  function drawMedia(ctx,r,el,x,y,w,h,screen,aspect){
    const {dw,dh,left,top,e}=mediaRect(r,el,w,h,screen,aspect);
    const cfg=ShotBackground.value("footage",r.id,r.desktop);
    const ar=screen && aspect?aspect:(el.videoWidth||el.naturalWidth)/(el.videoHeight||el.naturalHeight);
    const picture=cfg?ShotBackground.picture("footage",r.id,cfg,el,ar,dw/e.zoom,dh/e.zoom):el;
    ctx.save();ctx.translate(x,y);ctx.beginPath();ctx.rect(0,0,w,h);ctx.clip();ctx.globalAlpha*=Math.max(0,e.alpha);
    const draw=(c)=>{c.save();if(!screen&&r.radius){c.beginPath();c.roundRect(left,top,dw,dh,Math.min(dw,dh)*r.radius/100);c.clip();}
      c.drawImage(picture,left,top,dw,dh);c.restore();};
    if(e.blur>.001){
      const ww=Math.max(1,Math.ceil(w)),hh=Math.max(1,Math.ceil(h));if(blurFrame.width!==ww||blurFrame.height!==hh){blurFrame.width=ww;blurFrame.height=hh;}
      const mix=blurFrame.getContext("2d");mix.clearRect(0,0,ww,hh);mix.save();mix.globalAlpha=1-e.blur;draw(mix);
      mix.globalCompositeOperation="lighter";mix.globalAlpha=e.blur;mix.filter="blur("+Math.max(.4,Math.min(w,h)*.022*e.zoom)+"px)";draw(mix);mix.restore();ctx.drawImage(blurFrame,0,0);
    }else draw(ctx);
    ctx.restore();
  }
  function screen(ctx,x,y,w,h,aspect) {
    for (const r of visible) {
      if(r.target!=="screen")continue;
      const el=players.get(r.id);if(ready(el))drawMedia(ctx,r,el,x,y,w,h,true,aspect);
    }
  }
  function field(k,label,value,step=.1) {
    return '<label class="view-field"><span>'+label+'</span><input type="number" class="pt-scrub" aria-label="'+label+'" step="'+step+'" data-key="'+k+'" value="'+Number(value.toFixed(3))+'" oninput="Footage.adjust(this,false)" onchange="Footage.adjust(this,true)"></label>';
  }
  function draw() {
    const panel=$("#footage-options");if (!panel || !D || !CUR) return;
    const list=rows(); if(!row())selected=list.at(-1)?.id || "";
    const r=row();
    panel.innerHTML='<button type="button" class="go" onclick="Footage.add(\'canvas\')">Add footage at playhead</button> <button type="button" onclick="openStockFootage(\'canvas\')">Find stock footage</button>';
    if(D.shared_footage?.length){
      const select=document.createElement("select");select.setAttribute("aria-label","Footage from Edit Tool");
      select.append(new Option("From Edit Tool…",""),...D.shared_footage.map(f=>new Option(f.split(/[\\/]/).pop(),f)));
      select.onchange=()=>{if(select.value)add("canvas",select.value);};panel.append(select);
    }
    if (!r) return;
    for(const item of list) {
      const b=document.createElement("button");b.type="button";b.className="footage-pick";b.textContent=(item.target==="screen"?"Screen · ":"Canvas · ")+item.name;
      b.setAttribute("aria-pressed",item.id===selected);b.onclick=()=>select(item.id);panel.append(b);
    }
    panel.insertAdjacentHTML("beforeend",r.target==="screen"?trimAndReplace(r):controls(r));
  }
  function trimAndReplace(r){
    return r.aiCard?"":'<div class="view-actions"><button type="button" title="Frame only this shot" onclick="ShotBackground.open(\'footage\',this.dataset.id)" data-id="'+esc(r.id)+'">Add Background</button><button type="button" title="Trim or extend this layer to the current playhead" onclick="Footage.endHere()">End at playhead</button><button type="button" title="Keep this layer’s timing and placement and choose a new file" onclick="Footage.replaceSelected()">Replace footage…</button></div>';
  }
  function controls(r){
    const screen=r.target==="screen",x=screen?"screenX":"x",y=screen?"screenY":"y",scale=screen?"screenScale":"scale";
    const numbers=field("start","Start (s)",r.start,.01)+field("length","Length (s)",r.end-r.start,.01)+(r.still?"":field("offset","Source in (s)",r.offset,.01))+
      field(x,"Position X (%)",(r[x]??.5)*100)+field(y,"Position Y (%)",(r[y]??.5)*100)+field(scale,"Scale (%)",(r[scale]??1)*100)+(screen?"":field("radius","Corner radius (%)",r.radius));
    const modes=[["none","None"],["fade","Fade"],["blur","Blur"],["zoom-in","Zoom in"],["zoom-out","Zoom out"]];
    const animations=["entrance","exit"].map((key,i)=>'<fieldset class="footage-fx"><legend>'+(i?"Exit":"Entrance")+'</legend>'+
      modes.map(([v,label])=>'<button type="button" aria-pressed="'+((r[key]||"none")===v)+'" onclick="Footage.effect(this)" data-effect="'+key+'" data-mode="'+v+'">'+label+'</button>').join("")+
      ((r[key]||"none")!=="none"?field(i?"outSeconds":"inSeconds","Duration (s)",r[i?"outSeconds":"inSeconds"]??.35,.05):"")+'</fieldset>').join("");
    return '<div data-insert-controls="'+esc(r.id)+'"><div class="view-actions"><button type="button" onclick="Footage.place(this)">Place on preview</button><button type="button" onclick="Footage.reset(this)">Reset placement</button></div><div class="view-fields">'+numbers+'</div>'+
      (r.still?'':'<div class="view-actions"><button type="button" onclick="Footage.resetLength()" title="Start this footage from its first frame and restore its original duration, up to the clip end">Reset to original length</button><small>Source '+r.duration.toFixed(2)+' s'+(r.offset+r.end-r.start>r.duration+.001?' · Repeating':'')+'</small></div>')+
      trimAndReplace(r)+animations+'<button type="button" onclick="Footage.remove()">Remove footage</button></div>';
  }
  function screenPanel(){
    const list=rows().filter(r=>r.target==="screen");if(!list.length)return "";
    const r=row();
    return '<div class="screen-inserts"><b>Screen footage</b><div>'+list.map(l=>'<button type="button" aria-pressed="'+(l.id===selected)+'" data-pick="'+esc(l.id)+'" onclick="Footage.select(this.dataset.pick)">'+esc(l.name)+'</button>').join("")+'</div>'+
      (r?.target==="screen"?controls(r):"")+'</div>';
  }
  function select(id,time) {
    endPlace();selected=id;live=null;Adjustment.pick("footage",id);if(Number.isFinite(time)){V().pause();V().currentTime=time;}
    dTab(row()?.target==="screen"?"views":"footage");draw();SourceViews.draw();
  }
  async function saveChanges(r,values){
    if(!r||saving)return;
    try{saving=decide("footageedit",{value:{id:r.id,...values}});await saving;}
    catch(e){say(e.message);}
    finally{saving=null;live=null;draw();SourceViews.draw();paint();SourceViews.paint();}
  }
  function effect(el){const r=row();if(!r)return;saveChanges(r,{[el.dataset.effect]:el.dataset.mode});}
  function reset(el){const r=row();if(r)saveChanges(r,r.target==="screen"?{screenX:.5,screenY:.5,screenScale:1}:{x:.5,y:.5,scale:.62});}
  function resetLength(){const r=row();if(r&&!r.still)saveChanges(r,{resetLength:true});}
  function endHere() {
    const r=row(), v=V();
    if(!r || saving)return;
    v.pause();
    const end=v.currentTime;
    if(end-r.start<.03999)return say("Move the playhead at least 0.04 seconds after this layer starts.");
    if(!flow(CUR).some(p=>p.s<=end+.0001 && end<=p.e+.0001))
      return say("Move the playhead into a kept section of this clip.");
    if(Math.abs(end-r.end)<.00001)return say("The footage already ends at the playhead.");
    return saveChanges(r,{end});
  }
  async function replaceSelected(id,sharedFile) {
    const r=id?rows().find(item=>item.id===id):row();
    if(!r || saving)return false;
    const project=context();
    let chosen=sharedFile;
    try{if(!chosen)chosen=(await api("/api/pick",{kind:"footage"})).folder;}catch(e){say(e.message);return false;}
    if(!chosen || context()!==project)return false;
    const dialog=document.getElementById("insert-replace");
    dialog.querySelector("strong").textContent=r.name;
    dialog.querySelector("select").value=r.fitMode || (r.target==="screen"?"fill":"fit");
    dialog.returnValue="";
    const answer=new Promise(resolve=>dialog.addEventListener("close",()=>resolve(dialog.returnValue),{once:true}));
    dialog.showModal();
    if(await answer!=="replace" || project!==context())return false;
    try {
      say("Preparing replacement footage…");
      saving=decide("footagereplace",{value:{id:r.id,file:chosen,fit:dialog.querySelector("select").value}});
      await saving;
      if(context()===project){select(r.id);paint();}
      return true;
    } catch(e){say(e.message);return false;}
    finally{saving=null;}
  }
  function endPlace(){if(placing){placing.abort.abort();placing.el.remove();placing=null;}live=null;}
  async function place(){
    endPlace();const r=row();if(!r||saving)return;const screen=r.target==="screen";
    const v=V();v.pause();
    const cuts=flow(CUR),screens=screen?(dec(CUR).source_views||[]).filter(v=>v.kind==="screen"&&!v.hidden):[{start:r.start,end:r.end}];
    const spans=cuts.flatMap(c=>screens.map(s=>[Math.max(r.start,c.s,s.start),Math.min(r.end,c.e,s.end)])).filter(([a,b])=>b>a);
    const now=v.currentTime;
    if(!spans.length){say("This footage has no visible frames inside the current cut.");return;}
    const active=spans.find(([a,b])=>a<=now&&now<b);
    if(!active||envelope(r,now).alpha<.45){
      const [a,b]=active||spans[0];const dest=(a+b)/2;if(Math.abs(v.currentTime-dest)>.001){
        const done=new Promise(resolve=>{const finish=()=>{clearTimeout(timer);v.removeEventListener("seeked",finish);resolve();};const timer=setTimeout(finish,1200);v.addEventListener("seeked",finish);});
        v.currentTime=dest;await done;
      }
      if(row()?.id!==r.id)return;paint();SourceViews.paint();
    }
    const track=r.aiCard?"graphic":"footage";
    if(!screen && !TrackStack.front().includes(track)){
      say(TrackStack.hidden(track)?"Open the track eye to place it on the preview.":"Move this track above Main clip to place it on the preview.");return;
    }
    const canvas=track==="graphic" && TrackStack.custom() ? $("#graphic-canvas") : $("#footage-canvas");
    const measure=()=>screen?SourceViews.screenArea():canvas.getBoundingClientRect();
    let bounds=measure();
    if(!bounds||bounds.width<=0||bounds.height<=0){say("Move the playhead to a visible screen.");return;}
    const el=document.createElement("div");el.className="footage-place";el.tabIndex=0;
    Object.assign(el.style,{left:bounds.left+"px",top:bounds.top+"px",width:bounds.width+"px",height:bounds.height+"px"});
    el.setAttribute("aria-label","Drag to position footage. Drag the corner to scale. Enter saves and Escape cancels.");el.innerHTML='<span class="footage-center">＋</span><button type="button" class="footage-resize" title="Drag sideways to resize the footage" aria-label="Scale footage">⤢</button><button type="button" class="footage-done">Done</button>';
    const x=screen?"screenX":"x",y=screen?"screenY":"y",scale=screen?"screenScale":"scale";
    const val={[x]:r[x]??.5,[y]:r[y]??.5,[scale]:r[scale]??1},abort=new AbortController(),opts={signal:abort.signal};
    const repaint=()=>{live={...r,...val};paint();SourceViews.paint();Object.assign(el.firstChild.style,{left:val[x]*100+"%",top:val[y]*100+"%"});};
    const finish=()=>{endPlace();saveChanges(r,val);};
    const cancel=()=>{endPlace();paint();SourceViews.paint();};
    document.body.append(el);placing={el,abort};el.focus({preventScroll:true});repaint();
    el.querySelector(".footage-done").onclick=finish;
    el.onpointerdown=e=>{
      if(e.target.closest(".footage-done"))return;e.preventDefault();const sx=e.clientX,sy=e.clientY,old={...val},resizing=!!e.target.closest(".footage-resize");el.setPointerCapture(e.pointerId);
      el.onpointermove=ev=>{if(resizing)val[scale]=Math.max(.01,Math.min(screen?8:4,old[scale]*Math.exp((ev.clientX-sx-(ev.clientY-sy))/180)));
        else{val[x]=Math.max(-2,Math.min(3,old[x]+(ev.clientX-sx)/bounds.width));val[y]=Math.max(-2,Math.min(3,old[y]+(ev.clientY-sy)/bounds.height));}repaint();};
      el.onpointerup=el.onpointercancel=()=>el.onpointermove=null;
    };
    document.addEventListener("keydown",e=>{if(e.key==="Escape"||e.key==="Enter"){e.preventDefault();e.stopImmediatePropagation();e.key==="Enter"?finish():cancel();}}, {...opts,capture:true});
    document.addEventListener("pointerdown",e=>{if(!el.contains(e.target))cancel();},{...opts,capture:true});
    function followPreview(){
      const next=measure();
      if(!next || !next.width || !next.height){cancel();return;}
      bounds=next;
      Object.assign(el.style,{left:next.left+"px",top:next.top+"px",width:next.width+"px",height:next.height+"px"});
    }
    window.addEventListener("resize",followPreview,opts);document.addEventListener("scroll",followPreview,{...opts,capture:true});
  }
  async function add(target,sharedFile) {
    if(saving)return;
    const project=context(),start=V().currentTime;
    try {
      const pick=sharedFile?{folder:sharedFile}:await api("/api/pick",{kind:"footage"});if(!pick.folder||context()!==project)return;
      const result=await decide("footageadd",{value:{target,start,file:pick.folder}});
      if(context()===project){select(result.p.decisions[CUR].footage.at(-1).id);paint();return true;}
    } catch(e){say(e.message);}
  }
  function adjust(input,commit) {
    const old=row();
    if (!old || saving) return;
    if (!Number.isFinite(input.valueAsNumber)) {
      if (commit) {live=null;draw();paint();SourceViews.paint();}
      return;
    }
    const r={...old}, k=input.dataset.key, n=input.valueAsNumber;
    if(k==="start"){r.start=n;r.end=n+old.end-old.start;}
    else if(k==="length")r.end=r.start+n;
    else r[k]=["x","y","scale","screenX","screenY","screenScale"].includes(k)?n/100:n;
    if(r.scale<=0 || r.radius<0 || r.radius>50){if(commit){live=null;draw();paint();SourceViews.paint();say("Use a positive scale and a corner radius from 0 to 50%.");}return;}
    live=r;paint();SourceViews.paint();
    if(commit){
      saveChanges(old,r);
    }
  }
  async function remove(){if(row())try{await decide("footageremove",{value:{id:selected}});}catch(e){say(e.message);}}
  let trim = null;
  function beginTrim(e, r, edge, a, b, activate) {
    if (e.button !== 0 || saving || trim) return;
    e.preventDefault(); e.stopPropagation();
    const lane=e.currentTarget.closest(".media-track"), width=lane.getBoundingClientRect().width;
    if(!width)return;
    const pieces=flow(CUR), min=Math.min(...pieces.map(p=>p.s)), max=Math.max(...pieces.map(p=>p.e));
    const project=context(), initial=e.clientX, pointer=e.pointerId;
    const fps=D.p.fps || 30, minimum=Math.min(r.end-r.start,Math.max(.04,1/fps));
    const abort=new AbortController(), opts={signal:abort.signal};
    let moved=false;
    V().pause();selected=r.id;trim={...r};lane.setPointerCapture(pointer);
    function update(ev) {
      if (ev.pointerId!==pointer || (!moved && Math.abs(ev.clientX-initial)<2)) return;
      moved=true;
      const delta=Math.round((ev.clientX-initial)*(b-a)/width*fps)/fps;
      if(edge==="move"){
        trim.start=Math.max(min,Math.min(max-(r.end-r.start),r.start+delta));
        trim.end=trim.start+r.end-r.start;
      } else if(edge==="end")trim.end=Math.max(r.start+minimum,Math.min(max,r.end+delta));
      else {
        trim.start=Math.min(r.end-minimum,Math.max(min,r.start+delta));
        if(!r.still)trim.offset=((r.offset+trim.start-r.start)%r.duration+r.duration)%r.duration;
      }
      live=trim;strip(a,b);paint();SourceViews.paint();
    }
    function finish(ev) {
      if(ev.pointerId!==pointer)return;
      if(ev.type==="pointerup")update(ev);
      const result=trim;
      abort.abort();trim=null;live=null;
      if(lane.hasPointerCapture(pointer))lane.releasePointerCapture(pointer);
      if(context()!==project)return;
      strip(a,b);paint();SourceViews.paint();
      if(ev.type==="pointerup" && moved){
        if(edge==="move"){
          const ranges=r.target==="screen"?(dec(CUR).source_views||[]).filter(v=>v.kind==="screen"&&!v.hidden):[{start:min,end:max}];
          if(!pieces.some(p=>ranges.some(v=>Math.max(p.s,v.start,result.start)<Math.min(p.e,v.end,result.end)))){
            say("Drop the footage over a visible part of this clip"+(r.target==="screen"?" with an active Screen view.":"."));return;
          }
        }
        Adjustment.pick("footage",r.id);
        saveChanges(r,{start:result.start,end:result.end,offset:result.offset});
      }else if(ev.type==="pointerup" && !moved && activate){
        activate();
      }
    }
    lane.addEventListener("pointermove",update,opts);
    for(const name of ["pointerup","pointercancel","lostpointercapture"])lane.addEventListener(name,finish,opts);
  }
  function strip(a,b){
    const list=rows(),cuts=flow(CUR);
    paintLane($("#screen-footage-track"),list.filter(r=>r.target==="screen"),cuts,a,b);
    const motion=r=>r.explainer || /[\\\/]Explainers[\\\/][a-f0-9]{32}\.mp4$/i.test(r.originalFile||r.file);
    const drafts=(dec(CUR).motion_ranges||[]).map(r=>({...r,draft:true}));
    paintLane($("#explainer-track"),[...drafts,...list.filter(motion)].sort((x,y)=>x.start-y.start),cuts,a,b);
    paintLane($("#footage-track"),list.filter(r=>r.target==="canvas"&&!r.aiCard),cuts,a,b);
    paintLane($("#graphic-track"),list.filter(r=>r.target==="canvas"&&r.aiCard),cuts,a,b);
  }
  function revealGraphic(){
    const lane=$("#graphic-track"),scroll=$("#timeline-tracks");
    if(lane.hidden)return;
    const newest=rows().filter(r=>r.aiCard).at(-1);
    if(!newest)return;
    let blocks=[...lane.children].filter(el=>el.dataset.footageId===newest.id);
    if(!blocks.length && VIEW){
      const part=flow(CUR).find(p=>p.e>newest.start && p.s<newest.end);
      if(part){
        const span=VIEW[1]-VIEW[0];
        const left=Math.max(0,Math.min(D.p.duration-span,Math.max(part.s,newest.start)-span*.15));
        VIEW=[left,left+span];drawStrip();
        blocks=[...lane.children].filter(el=>el.dataset.footageId===newest.id);
      }
    }
    const block=blocks[0]||lane;
    const r=block.getBoundingClientRect(),area=scroll.getBoundingClientRect();
    if(r.top<area.top)scroll.scrollTop+=r.top-area.top;
    else if(r.bottom>area.bottom)scroll.scrollTop+=r.bottom-area.bottom;
  }
  function paintLane(lane,list,cuts,a,b){
    lane.hidden=lane.previousElementSibling.hidden=!list.length;lane.replaceChildren();
    const occupied=[];
    list.forEach((original,i)=>{
      if(lane.id==="explainer-track"){
        i=occupied.findIndex(end=>end<=original.start);
        if(i<0)i=occupied.length;
        occupied[i]=original.end;
      }
      const r=trim?.id===original.id?trim:original;
      const parts=cuts.filter(p=>p.e>r.start&&p.s<r.end);
      const first=Math.min(...parts.map(p=>Math.max(r.start,p.s)));
      const last=Math.max(...parts.map(p=>Math.min(r.end,p.e)));
      for(const part of parts){
        const start=Math.max(a,r.start,part.s),end=Math.min(b,r.end,part.e);if(start>=end)continue;
        const btn=document.createElement("button");btn.type="button";btn.textContent=r.name;btn.title=(r.aiCard?"Motion Graphic":r.target==="screen"?"Screen":"Canvas")+" · "+r.name;
        btn.setAttribute("aria-label",btn.title+" · "+start.toFixed(1)+"–"+end.toFixed(1)+" s");
        Object.assign(btn.style,{top:i*18+"px",left:(start-a)/(b-a)*100+"%",width:(end-start)/(b-a)*100+"%"});
        if(r.draft){
          Explainer.bindDraft(btn,lane,r,cuts,a,b,start,end);
          lane.append(btn);
          continue;
        }
        if(lane.id==="explainer-track"){
          btn.title=btn.textContent="Motion";
          btn.setAttribute("aria-label","Motion "+mt(start)+" - "+mt(end));
        }
        btn.dataset.footageId=r.id;btn.dataset.transformRef=Adjustment.ref("footage",r.id);
        for(const [edge,show] of [["start",Math.abs(start-first)<.0001],["end",Math.abs(end-last)<.0001]]){
          if(!show)continue;
          const handle=document.createElement("i");handle.dataset.edge=edge;
          handle.title=edge==="end"?"Drag to trim or repeat footage":"Drag to trim the start";
          handle.onpointerdown=e=>beginTrim(e,original,edge,a,b);
          handle.onclick=e=>e.stopPropagation();btn.append(handle);
        }
        const activate=()=>{if(r.aiCard && D.p.batch){V().pause();clipIllustration(r);}else select(r.id);};
        btn.title+=" · Drag to move; drag either edge to trim";
        btn.onpointerdown=e=>{if(!e.target.dataset.edge)beginTrim(e,original,"move",a,b,activate);};
        btn.onclick=e=>{if(!e.detail)activate();};lane.append(btn);
      }
    });
    lane.style.height=18*(occupied.length||list.length)+"px";
  }
  function bounds(r){
    const el=players.get(r.id),screen=r.target==="screen";
    const area=screen?SourceViews.screenArea():$("#footage-canvas").getBoundingClientRect();
    if(!ready(el)||!area?.width||!area.height)return null;
    const rect=mediaRect(r,el,area.width,area.height,screen,area.aspect);
    return [rect.dw/area.width,rect.dh/area.height];
  }
  return {bounds,captureReady:()=>visible.every(r=>ready(players.get(r.id))),hit,endHere,replaceSelected,selectedId:()=>selected,paint,screen,screenPanel,effect,reset,resetLength,place,draw,add,adjust,select,remove,strip,revealGraphic,settled:()=>saving};
})();
