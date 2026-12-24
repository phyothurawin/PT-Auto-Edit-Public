// Each track reads the same decoded video and source clock. Only its crop and placement vary.
const SourceViews = (() => {
  const kinds = ["screen", "camera"];
  const title = k => k === "screen" ? "Screen" : "Camera";
  const icons = {cover:'<rect x="4" y="2" width="16" height="20" rx="2"/><circle cx="9" cy="8" r="1.5"/><path d="m5 17 5-6 3 3 3-3 3 5"/>',
    aicard:'<rect x="2" y="4" width="20" height="16" rx="3"/><path d="M6 9h6m-6 4h3l2 3 4-5 4 5"/>',
    screen:'<rect x="2" y="3" width="20" height="14" rx="2"/><path d="M8 21h8m-4-4v4"/>',
    camera:'<rect x="2" y="6" width="14" height="12" rx="3"/><path d="m16 10 6-3v10l-6-3z"/>',
    views:'<rect x="2" y="4" width="20" height="16" rx="3"/><rect x="13" y="12" width="7" height="5" rx="1"/>',
    lock:'<rect x="5" y="10" width="14" height="11" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3m-4 4v3"/>',
    crop:'<path d="M6 2v14a2 2 0 0 0 2 2h14M2 6h14a2 2 0 0 1 2 2v14"/>',
    split:'<path d="M12 2v20M8 7l-5 5 5 5m8-10 5 5-5 5"/>',
    hide:'<path d="m3 3 18 18M9 5c6-2 11 3 13 7a19 19 0 0 1-3 4M6 6a23 23 0 0 0-4 6c4 7 10 9 16 5"/>',
    eye:'<path d="M2 12c5-9 15-9 20 0-5 9-15 9-20 0Z"/><circle cx="12" cy="12" r="3"/>',
    remove:'<path d="M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7"/>',
    center:'<circle cx="12" cy="12" r="7"/><path d="M12 1v5m0 12v5M1 12h5m12 0h5"/>',
    captions:'<rect x="2" y="4" width="20" height="16" rx="3"/><path d="M10 9H6v6h4m8-6h-4v6h4"/>',
    motions:'<path d="M2 7h7M1 12h6m-4 5h5m6-14 7 9-7 9-6-9z"/>',
    broll:'<rect x="2" y="8" width="20" height="13" rx="2"/><path d="m2 8-1-4 19-3 1 4zM6 3l3 3m3-4 3 3"/>',
    music:'<path d="M9 17V5l12-3v13M9 8l12-3"/><ellipse cx="6" cy="18" rx="3" ry="2"/><ellipse cx="18" cy="16" rx="3" ry="2"/>',
    title:'<path d="M3 5h18m-9 0v15m-4 0h8M3 5v3m18-3v3"/>',
    frame:'<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M7 8h10v8H7z"/>',
    links:'<path d="m10 13 4-4m-6 7-1 1a4 4 0 0 1-6-6l4-4a4 4 0 0 1 6 0m2 2 1-1a4 4 0 0 1 6 6l-4 4a4 4 0 0 1-6 0" transform="translate(1 -1)"/>',
    footage:'<rect x="2" y="4" width="20" height="16" rx="2"/><path d="m10 8 6 4-6 4z"/>',
    zoom:'<circle cx="10" cy="10" r="7"/><path d="m16 16 5 5M7 10h6m-3-3v6"/>',
    blur:'<rect x="3" y="5" width="18" height="14" rx="3"/><path d="M7 9h1m3 0h1m3 0h1M7 12h1m3 0h1m3 0h1M7 15h1m3 0h1m3 0h1"/>',
    look:'<circle cx="12" cy="12" r="8"/><path d="M12 4v16m0-12h6m-6 4h8m-8 4h6"/>'
  };
  const icon = name => '<svg class="pt-ui-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'+icons[name]+'</svg>';
  const bound = (v,lo,hi) => Math.max(lo,Math.min(hi,v));
  const list = () => CUR && D ? dec(CUR).source_views || [] : [];
  const selected = () => list().find(v=>v.id===id);
  const active = () => list().length>0;
  // Bit 1 replaces the main picture with Screen. Bit 2 overlays Camera on either picture.
  function visibleAt(time=V().currentTime){
    if(maskSource || !active() || !flow(CUR).some(p=>p.s<=time && time<p.e))return 0;
    let mask=0;
    for(const v of list()){
      if(!v.hidden && v.start<=time && time<v.end)mask |= v.kind==="screen" ? 1 : 2;
    }
    return mask;
  }
  const round = n => +n.toFixed(4);
  const display = n => +n.toFixed(2);
  const context = () => JSON.stringify([OUT,CUR]);
  let id="", editor=null, live=null, pending=false, dragging=false, maskSource=false;
  function clearDraft() {editor=null;live=null;maskSource=false;}
  function reset() {backgrounds.clear();id="";dragging=false;clearDraft();}
  function leave() {
    if(blurEditing() || !appearanceVisible("views") || ScreenEdit.isPicking()) editor=null;
    if(!blurEditing()) maskSource=false;
    if(!appearanceVisible("views")) live=null;
  }
  function btn(key,label,action,cls="") {
    return '<button type="button" class="'+cls+'" title="'+label+'" aria-label="'+label+'" onclick="SourceViews.'+action+'">'+icon(key)+'<span>'+label+'</span></button>';
  }
  function effect(v,k){
    const desktop=ScreenEdit.style();
    return v[k] ?? (v.kind==="screen" && desktop.mode!=="off" ? desktop[k] : 0);
  }
  function field(key,label,val,step,unit) {
    return '<label class="view-field"><span>'+label+'</span><span class="view-value"><input aria-label="'+label+'" data-view-field="'+key+'" type="number" step="'+step+'" data-scrub-rate="'+(unit==="s"?.02:.3)+'" value="'+display(val)+'" oninput="SourceViews.adjust(this,false)" onchange="SourceViews.adjust(this,true)"><small>'+unit+'</small></span></label>';
  }
  function pieceAtPlayhead(kind) {
    const rows=list().filter(v=>v.kind===kind), time=V().currentTime;
    return rows.findLast(v=>!v.hidden && v.start<=time && time<v.end) || rows.findLast(v=>v.start<=time && time<v.end) || rows[0];
  }
  function pieceFor(kind) {
    const chosen=selected();
    return chosen?.kind===kind ? chosen : pieceAtPlayhead(kind);
  }
  function unlock(kind) {
    if(pending || editor)return;
    const row=pieceFor(kind);
    if(!row)return;
    select(row.id);begin(kind,true);
  }
  function draw() {
    const el=$("#viewtab");
    const clear=$("#clear-views");
    clear.disabled=pending || !(CUR && D && (editor || list().length || dec(CUR).view_frame || dec(CUR).footage?.some(r=>r.target==="screen")));
    if(!CUR || !D){el.replaceChildren();return;}
    const v=editor || selected();
    const cards=kinds.map(k=>{
      const current=pieceFor(k);
      const on=v?.kind===k, label=title(k);
      const shortcuts=current && !editor ? `<div class="view-shortcuts"><button type="button" aria-label="Unlock ${k} crop" onclick="SourceViews.unlock('${k}')">Unlock crop</button><button type="button" title="Copy ${k} position, size and style to matching views" onclick="Styles.copyView(SourceViews.pieceFor('${k}'))" data-bulk>Apply to all</button></div>` : "";
      return '<div class="view-slot"><button class="view-choice" type="button" aria-pressed="'+on+'" onclick="SourceViews.choose(\''+k+'\')">'+icon(k)+'<strong>'+label+'</strong><small>'+(editor?.kind===k?'Selecting crop':current?(current.hidden?'Hidden':'Locked'):'Create view')+'</small></button>'+shortcuts+(k==="screen" && current && !editor?'<button type="button" onclick="Footage.add(\'screen\')">Add footage inside screen</button>':'')+'</div>';
    }).join("");
    const pieces=editor?[]:list().filter(r=>r.kind===v?.kind).sort((a,b)=>a.start-b.start);
    let details='';
    if(editor){
      const c=editor.crop;
      details='<p>Drag around the '+title(editor.kind).toLowerCase()+' in the original recording. Lock the crop to place it on the canvas.</p><div class="view-fields crop-fields">'+
        [["x","Left"],["y","Top"],["w","Width"],["h","Height"]].map(([k,label])=>field(k,label,100*c[k],.01,"%")).join("")+'</div><div class="view-actions">'+
        btn("lock","Lock "+title(editor.kind).toLowerCase(),"lock()","go")+'<button onclick="SourceViews.cancel()">Cancel</button></div>';
    } else if(v){
      details='<div class="view-state">'+icon("lock")+'<strong>'+title(v.kind)+' crop locked</strong></div><p>Drag the dotted frame to move it or its corner to scale. Drag a value sideways, or click to type.</p><div class="view-fields">'+
        field("x","Position X",v.x*100,.01,"%")+field("y","Position Y",v.y*100,.01,"%")+field("scale","Scale",v.scale*100,.01,"%")+'</div><div class="view-fields view-effects">'+
        field("radius","Corner radius",effect(v,"radius"),.1,"%")+field("shadow","Drop shadow",effect(v,"shadow"),.1,"%")+'</div><div class="view-actions">'+
        btn("center","Center","center()")+btn(v.hidden?"eye":"hide",v.hidden?"Show":"Hide","visibility()")+'</div>'+
        '<div class="view-fields view-time">'+field("start","Start",v.start,.001,"s")+field("end","End",v.end,.001,"s")+'</div><div class="view-actions">'+btn("split","Split at playhead","split()")+btn(v.kind,"Fill track gap","fillGap()")+btn("remove","Remove "+title(v.kind),"remove()")+'</div>';
      details+=`<div class="view-actions"><button onclick="Styles.setTarget('view/'+SourceViews.selected().id,true)">Color look</button><button onclick="ScreenEdit.selectBackground(SourceViews.selected().id)">Layer background</button></div>`+Styles.bar(v.kind);
      if(pieces.length>1)details+='<div class="view-pieces">'+pieces.map((r,i)=>'<button aria-pressed="'+(r.id===id)+'" onclick="SourceViews.select(\''+r.id+'\')">'+(i+1)+' · '+mt(r.start)+'</button>').join("")+'</div>';
    } else details='<p>Select a view, then draw around it in the recording.</p>';
    if(!editor && list().length){
      const parts=flow(CUR);
      if(parts.length && (list().length>new Set(list().map(r=>r.kind)).size ||
         list().some(row=>parts.some(p=>p.s<row.start || p.e>row.end))))
        details='<div class="view-actions"><button type="button" onclick="SourceViews.fitClip()">Use one layout for whole clip</button></div>'+details;
    }
    el.innerHTML='<div class="view-panel"><div class="view-choices">'+cards+'</div>'+Styles.pairBar(!editor && kinds.every(k=>pieceFor(k)),!!editor)+(list().length?'<button type="button" onclick="Styles.copyLayout()" data-bulk title="Copy position, size and style without changing camera switches">Apply views to all</button>':'')+details+(editor?'':Footage.screenPanel())+'</div>';
    if(!editor){
      const bar=document.createElement("div");
      bar.className="interview-actions";
      bar.innerHTML='<button type="button">Auto frame interview</button><button type="button" title="Analyze each clip separately" aria-label="Auto frame interview for all clips">Apply to all</button>';
      for(const [i,button] of [...bar.children].entries()){
        button.onclick=async()=>{
          const replace=!!list().length;
          if(i && !confirm("Analyze every clip and replace Camera and Screen layouts where two speakers are detected? Solo clips stay unchanged. Undo restores all layouts."))return;
          if(!i && replace && !confirm("Replace Camera and Screen for this clip? You can undo this change."))return;
          button.textContent="Analyzing...";
          await save("interview",i?"all":replace,result=>{
            id="";
            say(i ? `Framed ${result.framed} of ${result.scanned} clips. Undo restores all layouts.` : "Interview framed. Select Camera or Screen to adjust.");
          });
        };
      }
      el.firstElementChild.prepend(bar);
    }
    el.inert=pending;
  }
  function choose(kind){
    if(pending)return;
    const row=pieceAtPlayhead(kind);
    if(row)select(row.id);else begin(kind);
  }
  function select(uid,at=null,stay=false){
    if(pending)return;
    id=uid;editor=null;live=null;maskSource=false;
    const v=selected();if(!v)return;
    const time=at ?? V().currentTime;
    if(!stay && (time<v.start || time>=v.end || at!==null)){
      const span=flow(CUR).map(s=>[Math.max(s.s,v.start),Math.min(s.e,v.end)]).find(([a,b])=>a<b);
      V().currentTime=at ?? (span?(span[0]+span[1])/2:(v.start+v.end)/2);
    }
    Adjustment.pick("view",uid);V().pause();ScreenEdit.followSelection(uid);Styles.setTarget("view/"+uid,false);dTab("views");refresh();
  }
  function begin(kind,edit=false){
    if(pending)return;
    if(ScreenEdit.isPicking())ScreenEdit.cancel();
    maskSource=false;
    const parts=flow(CUR);if(!parts.length)return say("Keep a segment before creating a view.");
    const existing=edit && selected();
    const wide=D.p.width>D.p.height, portrait=D.screen_output[1]>D.screen_output[0], cam=kind==="camera";
    // The wide defaults follow the creator's side-by-side broadcast; any rectangle can be redrawn.
    const crop=wide?(cam?{x:.73,y:.36,w:.26,h:.28}:{x:.052,y:.135,w:.623,h:.733}):{x:.1,y:.1,w:.8,h:.8};
    editor=existing?{...existing,crop:{...existing.crop}}:{id:crypto.randomUUID(),kind,crop,
      start:Math.min(...parts.map(s=>s.s)),end:Math.max(...parts.map(s=>s.e)),
      x:cam&&!portrait?.81:.5,y:cam?(portrait?.73:.79):(portrait?.34:.5),scale:cam?(portrait?.58:.30):.94,hidden:false,...(cam?{radius:5,shadow:35}:{})};
    if(!existing && (V().currentTime<editor.start || V().currentTime>=editor.end))V().currentTime=parts[0].s;
    V().pause();dTab("views");refresh();
  }
  function refresh(){draw();layFrame();drawStrip();}
  function cancel(){editor=null;live=null;refresh();}
  function closeEditor(){
    if(!editor && !maskSource)return false;
    maskSource=false;cancel();return true;
  }
  async function save(action,value,after){
    if(pending)return;
    const owner=context();pending=true;$("#viewtab").inert=true;
    try {
      if(action==="clearviews" || action==="interview"){
        await Promise.allSettled([Adjustment.settled(),Footage.settled(),ScreenEdit.flushBackgrounds(),Styles.settled()]);
        if(owner!==context())return;
      }
      if(action==="viewset"){
        const group=viewGroups(list()).find(g=>g.some(row=>row.id===value.id));
        if(group?.length===2){
          const old=group.find(row=>row.id===value.id);
          if(old.start!==value.start || old.end!==value.end)
            value={...value,linked_id:group.find(row=>row.id!==value.id).id};
        }
      }
      const result=await decide(action,{value});
      if(owner===context()){editor=null;live=null;if(after)after(result);}
    } catch(err){if(owner===context()){live=null;say(err.message);}}
    finally {pending=false;if(owner===context())refresh();else draw();}
  }
  function lock(){if(editor){const v=editor;return save("viewset",v,()=>{id=v.id;Adjustment.pick("view",id);ScreenEdit.followSelection(id);Styles.setTarget("view/"+id);});}}
  function center(){const v=selected();if(v)return save("viewset",{...v,x:.5,y:.5});}
  function visibility(){const v=selected();if(v)return save("viewset",{...v,hidden:!v.hidden});}
  function remove(){const v=selected();if(v)return save("viewremove",{id:v.id},()=>{id="";});}
  async function clearAll(){
    if(pending || !CUR || !D)return;
    const row=dec(CUR);
    const finish=()=>{
      reset();ScreenEdit.followSelection("");Styles.setTarget("clip");Adjustment.pick();
    };
    if(!list().length && !row.view_frame && !row.footage?.some(r=>r.target==="screen")){
      finish();refresh();return;
    }
    $("#clear-views").disabled=true;
    await save("clearviews",{},finish);
  }
  function fillGap(){
    const source=selected(),at=round(V().currentTime);
    if(!source || pending)return;
    const part=flow(CUR).find(s=>s.s<=at && at<s.e);
    const siblings=list().filter(r=>r.kind===source.kind);
    if(!part || siblings.some(v=>v.start<=at && at<v.end))return say("Put the playhead in a gap on this track inside a kept segment.");
    const end=Math.min(part.e,...siblings.filter(v=>v.start>at).map(v=>v.start));
    if(end-at<.04)return say("Leave at least 0.04 seconds for the view.");
    const v={...source,id:crypto.randomUUID(),start:at,end,hidden:false};
    return save("viewset",v,()=>{id=v.id;});
  }
  function split(){
    const v=selected(),at=V().currentTime;if(!v)return;
    if(!flow(CUR).some(s=>s.s<=at && at<s.e))return say("Move the playhead into a kept segment.");
    const [,peer]=linkedTargets([["view",v.id]]);
    const link=peer?{linked_id:peer[1],linked_new_id:crypto.randomUUID()}:{};
    const next=crypto.randomUUID();return save("viewsplit",{id:v.id,at,new_id:next,...link},()=>{id=next;});
  }
  function syncFields(){
    const v=editor||live;if(!v)return;
    for(const i of $("#viewtab").querySelectorAll("[data-view-field]")){
      const k=i.dataset.viewField;i.value=display(editor?100*v.crop[k]:["radius","shadow"].includes(k)?effect(v,k):["start","end"].includes(k)?v[k]:100*v[k]);
    }
  }
  function adjust(input,commit){
    if(pending)return;
    const n=input.valueAsNumber,k=input.dataset.viewField;if(!Number.isFinite(n)){if(commit)draw();return;}
    if(editor){
      const c=editor.crop;
      c[k]=round(bound(n/100,k==="w"||k==="h"?.005:0,1-c[({x:"w",y:"h",w:"x",h:"y"})[k]]));
      paintSource();if(commit)syncFields();return;
    }
    const old=selected();if(!old)return;
    const v={...old};
    if(k==="start")v.start=round(bound(n,0,v.end-.04));
    else if(k==="end")v.end=round(bound(n,v.start+.04,D.p.duration));
    else if(k==="radius" || k==="shadow")v[k]=round(bound(n,0,k==="radius"?50:100));
    else v[k]=round(bound(n/100,k==="scale"?.001:-100,100));
    live=v;paint();if(commit)return save("viewset",v);
  }
  function position(box,x,y,w,h){
    Object.assign(box.style,{left:x*100+"%",top:y*100+"%",width:w*100+"%",height:h*100+"%"});
  }
  function fit(el,w,h){const scale=Math.min(el.clientWidth/w,el.clientHeight/h);return [w*scale,h*scale];}
  function sizeCanvas(c,w,h){
    const ratio=Math.min(2,window.devicePixelRatio||1);
    const width=Math.max(2,Math.round(w*ratio)),height=Math.max(2,Math.round(h*ratio));
    if(c.width!==width)c.width=width;if(c.height!==height)c.height=height;
  }
  function paintSource(){
    const el=$("#view-source"),v=V();el.hidden=!editor;if(!editor)return;
    const st=el.parentElement,[w,h]=fit(st,D.p.width,D.p.height);
    Object.assign(el.style,{width:w+"px",height:h+"px",left:(st.clientWidth-w)/2+"px",top:(st.clientHeight-h)/2+"px"});
    const cv=el.querySelector("canvas");sizeCanvas(cv,w,h);
    if(v.readyState>=2)cv.getContext("2d").drawImage(v,0,0,cv.width,cv.height);
    const c=editor.crop;position($("#view-region"),c.x,c.y,c.w,c.h);
    $("#view-region-label").textContent=title(editor.kind)+" crop";
  }
  function gesture(ev,target,move,finish){
    if(pending || dragging || ev.button!==0 || !ev.isPrimary)return;
    const pid=ev.pointerId,owner=context();dragging=true;ev.preventDefault();ev.stopPropagation();target.setPointerCapture(pid);
    const updates=e=>{if(e.pointerId===pid && owner===context())move(e);};
    const end=e=>{
      if(e.pointerId!==pid)return;
      target.removeEventListener("pointermove",updates);
      for(const name of ["pointerup","pointercancel","lostpointercapture"])target.removeEventListener(name,end);
      dragging=false;
      if(owner===context())finish(e,e.type==="pointerup");
    };
    target.addEventListener("pointermove",updates);
    for(const name of ["pointerup","pointercancel","lostpointercapture"])target.addEventListener(name,end);
  }
  function drawCrop(e){
    if(!editor)return;
    const el=e.currentTarget,b=el.getBoundingClientRect(),previous={...editor.crop},owner=editor;
    const point=ev=>[bound((ev.clientX-b.left)/b.width,0,1),bound((ev.clientY-b.top)/b.height,0,1)];
    const [x,y]=point(e);
    const update=ev=>{
      if(editor!==owner)return;
      const [ex,ey]=point(ev);if(Math.abs(ex-x)<.005 || Math.abs(ey-y)<.005)return;
      editor.crop={x:round(Math.min(x,ex)),y:round(Math.min(y,ey)),w:round(round(Math.max(x,ex))-round(Math.min(x,ex))),h:round(round(Math.max(y,ey))-round(Math.min(y,ey)))};
      paintSource();syncFields();
    };
    gesture(e,el,update,(ev,ok)=>{if(editor!==owner)return;if(ok)update(ev);else editor.crop=previous;paintSource();syncFields();});
  }
  const buf=document.createElement("canvas"),patch=document.createElement("canvas");
  function prepared(v,view,frame){
    const masks=BLW.filter(b=>b.space!=="canvas" && blurVis(b,frame));
    const pic=ColorPreview.picture(v,Styles.recipe(view ? "view/"+view.id : "clip"),view?.kind || "footage",frame);
    if(!masks.length)return pic;
    const scale=Math.min(1,1280/v.videoWidth);
    const w=Math.max(2,Math.round(v.videoWidth*scale)),h=Math.max(2,Math.round(v.videoHeight*scale));
    if(buf.width!==w || buf.height!==h){buf.width=w;buf.height=h;}
    const ctx=buf.getContext("2d");
    ctx.drawImage(pic,0,0,w,h);
    for(const b of masks){
      const x=b.x*w,y=b.y*h,bw=Math.max(1,b.w*w),bh=Math.max(1,b.h*h);
      // A downsampled privacy mask also works in browsers without Canvas filter support.
      const blur=Math.max(2,b.s/100*.04*h);
      patch.width=Math.max(1,Math.round(bw/blur));patch.height=Math.max(1,Math.round(bh/blur));
      patch.getContext("2d").drawImage(buf,x,y,bw,bh,0,0,patch.width,patch.height);
      ctx.drawImage(patch,0,0,patch.width,patch.height,x,y,bw,bh);
    }
    return buf;
  }
  function box(v){
    const c=v.crop,[ow,oh]=D.screen_output,cw=c.w*D.p.width,ch=c.h*D.p.height;
    const scale=Math.min(ow/cw,oh/ch)*v.scale,w=cw*scale*(v.stretchX??1)/ow,h=ch*scale*(v.stretchY??1)/oh;
    return {x:v.x-w/2,y:v.y-h/2,w,h};
  }
  function hit(x,y,kind){
    const mount=$(kind==="camera"?"#camera-layer":"#view-mount");
    if(mount.hidden)return null;
    const r=mount.getBoundingClientRect(),u=(x-r.left)/r.width,t=(y-r.top)/r.height,now=V().currentTime;
    if(!(u>=0&&u<1&&t>=0&&t<1))return null;
    const picked=list().findLast(view=>{
      if(view.kind!==kind || view.hidden || now<view.start || now>=view.end)return false;
      const b=box(view);
      return u>=b.x && u<b.x+b.w && t>=b.y && t<b.y+b.h;
    });
    return picked?.id ?? null;
  }
  function screenArea(){
    const t=V().currentTime,v=list().filter(v=>v.kind==="screen"&&!v.hidden&&v.start<=t&&t<v.end).at(-1);
    const mount=$("#view-mount");if(!v||mount.hidden)return null;
    const r=mount.getBoundingClientRect(),b=box(v),bg=ScreenEdit.viewStyle(v),pad=bg?.mode&&bg.mode!=="off"?bg.padding/100:0;
    return {aspect:v.crop.w*D.p.width/(v.crop.h*D.p.height),left:r.left+(b.x+b.w*pad)*r.width,top:r.top+(b.y+b.h*pad)*r.height,width:r.width*b.w*(1-2*pad),height:r.height*b.h*(1-2*pad)};
  }
  function layout(st,w,h,transform,mask){
    st.classList.toggle("has-view-layers",Boolean(mask&1));
    st.classList.toggle("view-mask-mode",maskSource);
    const [ow,oh]=D.screen_output;
    const k=Math.min(st.clientWidth/ow,st.clientHeight/oh);
    for(const kind of kinds){
      const camera=kind==="camera",mount=$(camera?"#camera-layer":"#view-mount");
      mount.hidden=!(mask & (camera?2:1));
      if(mount.hidden)continue;
      const width=camera?ow*k:w,height=camera?oh*k:h;
      Object.assign(mount.style,{width:width+"px",height:height+"px",left:(st.clientWidth-width)/2+"px",
        top:(st.clientHeight-height)/2+"px",transform:camera?"":transform});
    }
    paint();paintSource();
  }
  const backgrounds=new Map();
  function layerWallpaper(v,style,w,h){
    const r=Math.min(1,800/Math.max(w,h)), width=Math.max(2,Math.round(w*r)),height=Math.max(2,Math.round(h*r));
    const url="/api/view-background?"+new URLSearchParams({out:OUT,style:JSON.stringify(style),w:width,h:height});
    let img=backgrounds.get(v.id);
    if(img?.dataset.url!==url){img=new Image();img.dataset.url=url;img.onload=paint;img.src=url;backgrounds.set(v.id,img);}
    return img;
  }
  function paintPicture(ctx,v,src,sw,sh,b){
    const w=ctx.canvas.width,h=ctx.canvas.height,c=v.crop;
    const x=b.x*w,y=b.y*h,bw=b.w*w,bh=b.h*h;
    const short=Math.min(bw,bh),radius=short*effect(v,"radius")/100,shadow=effect(v,"shadow");
    ctx.save();
    if(radius || shadow){
      ctx.beginPath();ctx.roundRect(x,y,bw,bh,radius);
      if(shadow){
        const sigma=Math.min(.03*Math.min(w,h),short*.055);
        ctx.save();ctx.shadowColor=`rgba(0,0,0,${shadow/100})`;ctx.shadowBlur=2*sigma;
        ctx.shadowOffsetY=.7*sigma;ctx.fillStyle="black";ctx.fill();ctx.restore();
      }
      ctx.clip();
    }
    const bg=ScreenEdit.viewStyle(v), pad=bg?.mode && bg.mode!=="off"?bg.padding/100:0;
    if(bg && bg.mode!=="off"){
      const img=layerWallpaper(v,bg,bw,bh);
      if(img.complete && img.naturalWidth)ctx.drawImage(img,x,y,bw,bh);
    }
    ctx.drawImage(src,c.x*sw,c.y*sh,c.w*sw,c.h*sh,x+bw*pad,y+bh*pad,bw*(1-2*pad),bh*(1-2*pad));
    if(v.kind==="screen")Footage.screen(ctx,x+bw*pad,y+bh*pad,bw*(1-2*pad),bh*(1-2*pad),c.w*sw/(c.h*sh));
    ctx.restore();
  }
  function paint(){

    const video=V(),handle=$("#view-handle"),hit=$("#camera-hit");
    const editable=!blurEditing() && !editor && !ScreenEdit.isPicking() && (appearanceVisible("views")||appearanceVisible("frame"));
    handle.hidden=true;hit.hidden=true;
    if($("#view-mount").hidden && $("#camera-layer").hidden)return;
    const frame=video.currentTime;
    const ready=video.readyState>=2 && flow(CUR).some(p=>p.s<=frame && frame<p.e);
    const items = ready ? list().map(row=>live?.id===row.id?live:row)
      .filter(v=>!v.hidden && v.start<=frame && frame<v.end) : [];
    for(const kind of kinds){
      const camera=kind==="camera",mount=$(camera?"#camera-layer":"#view-mount");
      if(mount.hidden)continue;
      const cv=mount.querySelector("canvas");sizeCanvas(cv,mount.clientWidth,mount.clientHeight);
      const ctx=cv.getContext("2d");ctx.clearRect(0,0,cv.width,cv.height);ctx.imageSmoothingQuality="high";
      const visible=items.filter(v=>v.kind===kind);
      for(const v of visible){
        const src=prepared(video,v,frame);
        paintPicture(ctx,v,src,src.videoWidth||src.width,src.videoHeight||src.height,box(v));
      }
      if(!editable)continue;
      const front=visible.at(-1);
      if(camera && front && front.id!==id){
        const b=box(front);
        hit.hidden=false;hit.dataset.id=front.id;position(hit,b.x,b.y,b.w,b.h);
      }
      const v=visible.find(row=>row.id===id);
      if(!v)continue;
      const b=box(v);
      if(handle.parentElement!==mount)mount.append(handle);
      handle.hidden=false;position(handle,b.x,b.y,b.w,b.h);
      const corner=handle.querySelector(".view-corner");
      corner.style.right=Math.max(-1,(b.x+b.w-1)*mount.clientWidth+1)+"px";
      corner.style.bottom=Math.max(-1,(b.y+b.h-1)*mount.clientHeight+1)+"px";
      handle.querySelector("span").textContent=title(kind)+" · Locked";handle.setAttribute("aria-label",title(kind)+" position");
    }
  }
  function grabCamera(e){
    if(pending || e.button!==0 || !e.isPrimary)return;
    id=e.currentTarget.dataset.id;Adjustment.pick("view",id);ScreenEdit.followSelection(id);Styles.setTarget("view/"+id);live=null;draw();drawStrip();paint();moveHandle(e);
  }
  function moveHandle(e){
    const old=selected();if(!old||pending)return;
    Adjustment.pick("view",old.id);V().pause();
    const mount=$(old.kind==="camera"?"#camera-layer":"#view-mount"),r=mount.getBoundingClientRect();
    const size=Boolean(e.target.closest(".view-corner")),b=box(old);
    const x=e.clientX,y=e.clientY;
    const update=ev=>{
      const dx=(ev.clientX-x)/r.width,dy=(ev.clientY-y)/r.height;
      if(size){
        const dw=b.w*r.width,dh=b.h*r.height;
        const ratio=bound(1+((ev.clientX-x)*dw+(ev.clientY-y)*dh)/(dw*dw+dh*dh),.001/old.scale,100/old.scale);
        live={...old,scale:round(old.scale*ratio),x:round(old.x+b.w*(ratio-1)/2),y:round(old.y+b.h*(ratio-1)/2)};
      }else live={...old,x:round(bound(old.x+dx,-100,100)),y:round(bound(old.y+dy,-100,100))};
      paint();syncFields();
    };
    gesture(e,mount,update,(ev,ok)=>{
      if(ok && Math.hypot(ev.clientX-x,ev.clientY-y)>2){update(ev);return save("viewset",live);}
      live=null;paint();draw();
    });
  }
  function maskEdit(){maskSource=!maskSource;editor=null;drawBlurTab();layFrame();layBlur();}
  function singleTargets(targets){
    if(!targets.some(([type])=>type==="view"))return targets;
    const views=viewGroups(list()),seen=new Set();
    return targets.filter(([type,key])=>{
      if(type!=="view")return true;
      const group=views.find(g=>g.some(v=>v.id===key));
      if(!group)return true;
      if(seen.has(group))return false;
      seen.add(group);
      return true;
    });
  }
  function linkedTargets(targets){
    if(!targets.some(([type])=>type==="view"))return targets;
    const linked=targets.slice();
    for(const group of viewGroups(list())){
      if(group.length!==2)continue;
      const active=group.filter(row=>targets.some(([type,key])=>type==="view" && key===row.id));
      if(active.length===1)linked.push(["view",group.find(row=>row!==active[0]).id]);
    }
    return linked;
  }
  // Pair by source edges, independent of zoom, playhead and visibility.
  function viewGroups(rows){
    const used=new Set(), groups=[];
    for(const first of rows){
      if(used.has(first.id))continue;
      used.add(first.id);
      const mate=rows.find(v=>!used.has(v.id) && v.kind!==first.kind &&
        Math.abs(v.start-first.start)<1e-6 && Math.abs(v.end-first.end)<1e-6);
      if(mate)used.add(mate.id);
      groups.push(!mate?[first]:first.kind==="camera"?[first,mate]:[mate,first]);
    }
    return groups;
  }
  function fitClip(){
    if(editor || pending || !list().length)return;
    const chosen={};
    for(const k of kinds){
      const row=pieceFor(k);
      if(row)chosen[k]=row.id;
    }
    if(list().length>Object.keys(chosen).length &&
        !confirm("Use the selected layout across this entire clip? This replaces the other Camera and Screen pieces. You can undo this change."))return;
    return save("viewfit",chosen);
  }
  function strip(a,b){
    if(dragging)return;
    const rows=list(),lane=$("#view-track-camera"),unused=$("#view-track-screen");
    unused.hidden=unused.previousElementSibling.hidden=true;
    unused.replaceChildren();
    lane.hidden=lane.previousElementSibling.hidden=!rows.length;
    lane.replaceChildren();
    if(!rows.length || b<=a)return;
    const both="Camera & Screen";
    const label=new Set(rows.map(v=>v.kind)).size>1?both:title(rows[0].kind);
    lane.previousElementSibling.textContent=label;
    lane.setAttribute("aria-label",label+" track");
    const parts=flow(CUR),laneEnds=[];
    for(const group of viewGroups(rows).sort((l,r)=>l[0].start-r[0].start)){
      const v=group.find(row=>row.id===id) || group.find(row=>!row.hidden) || group[0];
      const spans=parts.map(p=>[Math.max(v.start,p.s),Math.min(v.end,p.e)]).filter(([l,r])=>l<r);
      if(!spans.length)continue;
      const start=Math.min(...spans.map(p=>p[0])),end=Math.max(...spans.map(p=>p[1]));
      if(end<=a || start>=b)continue;
      let slot=laneEnds.findIndex(right=>right<=start);
      if(slot===-1)slot=laneEnds.length;
      laneEnds[slot]=end;
      const el=document.createElement("button");
      el.type="button";el.dataset.id=v.id;el.dataset.transformRef=Adjustment.ref("view",v.id);
      const name=group.length>1?both:title(v.kind);
      el.setAttribute("aria-label",name+" "+mt(start)+" to "+mt(end));
      el.setAttribute("aria-pressed",String(group.some(row=>row.id===id)));
      el.classList.toggle("view-muted",group.every(row=>row.hidden));
      el.classList.toggle("paired-view",group.length>1);
      el.classList.toggle("screen-only",group.length===1 && v.kind==="screen");
      // One hit target and two outer edges. Tint skipped source time inside the bar.
      const place=(s,t)=>{
        const l=Math.max(s,a),r=Math.min(t,b);
        el.style.left=100*(l-a)/(b-a)+"%";
        el.style.width=100*Math.max(0,r-l)/(b-a)+"%";
        if(r<=l)return;
        const stops=["#0005 0%"];
        const at=time=>100*(time-l)/(r-l)+"%";
        for(const p of parts.filter(p=>p.s<r && p.e>l).sort((x,y)=>x.s-y.s)){
          const from=at(Math.max(l,p.s)),to=at(Math.min(r,p.e));
          stops.push("#0005 "+from,"transparent "+from,"transparent "+to,"#0005 "+to);
        }
        el.style.backgroundImage="linear-gradient(90deg,"+stops.join(",")+",#0005 100%)";
      };
      place(start,end);el.style.top=(slot*20)+"px";el.style.height="20px";
      const grip=edge=>'<i data-edge="'+edge+'"></i>';
      const member=row=>'<span data-member="'+row.kind+'" class="view-member'+(row.hidden?' muted-member':'')+'">'+icon(row.kind)+title(row.kind)+'</span>';
      el.innerHTML=(start>=a?grip("start"):"")+group.map(member).join(" &amp; ")+(end<=b?grip("end"):"");
      el.onclick=e=>{if(!e.detail)select(v.id,null,true);};
      el.onpointerdown=e=>{
        const edge=e.target.dataset.edge,r=lane.getBoundingClientRect(),x=e.clientX,last=D.p.duration;
        const memberKind=e.target.closest("[data-member]")?.dataset.member;
        const choice=group.find(row=>row.kind===memberKind)||v;
        let s=v.start,t=v.end;
        const update=ev=>{
          const delta=(ev.clientX-x)*(b-a)/r.width;
          if(edge==="start")s=round(bound(start+delta,0,end-.04));
          else if(edge==="end")t=round(bound(end+delta,start+.04,last));
          else {s=round(bound(v.start+delta,0,last-(v.end-v.start)));t=round(s+v.end-v.start);}
          place(s,t);
        };
        gesture(e,el,update,(ev,ok)=>{
          if(!ok)return strip(a,b);
          if(Math.abs(x-ev.clientX)<3)return select(choice.id,null,true);
          update(ev);
          if(!parts.some(p=>Math.max(s,p.s)<Math.min(t,p.e)))return strip(a,b);
          id=choice.id;return save("viewset",{...choice,start:s,end:t});
        });
      };
      lane.append(el);
    }
    lane.style.height=(Math.max(1,laneEnds.length)*20)+"px";
  }
  return {box,cropDraft:()=>editor,linkedTargets,singleTargets,fitClip,clearDraft,hit,screenArea,selected,pieceFor,unlock,effect,icon,active,draw,select,choose,begin,lock,cancel,closeEditor,reset,leave,drawCrop,
    visibleAt,layout,paint,paintSource,grabCamera,moveHandle,adjust,center,visibility,remove,clearAll,split,fillGap,strip,maskEdit,isMask:()=>maskSource};
})();


// PT_LINKED_VIEWS_V1
