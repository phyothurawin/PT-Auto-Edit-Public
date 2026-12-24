// Inspector selection belongs to a clip. Drafts are preview-only until a field commits.
const Adjustment = (() => {
  let revision=0, tab="clips", kind="main", id="", owner="", draft=null, saving=null;
  const context=()=>JSON.stringify([OUT,CUR]);
  const raw=()=>D.p.decisions[CUR] || {};
  const enabled=()=>D && CUR;
  const ref=(kind,id="")=>JSON.stringify([kind,String(id)]);
  const field=(key,label,min,max,factor=100)=>({key,label,min,max,factor});
  const xy=(x="x",y="y",lo=0,hi=100)=>[field(x,"Position X",lo,hi),field(y,"Position Y",lo,hi)];
  const size=(k="scale",lo=1,hi=400)=>field(k,"Scale",lo,hi);

  function targets(){
    const d=raw(), items=[];
    function add(type,uid,name,values,fields,action,makeBody,patch,range){
      if(type!=="blur"){
        const [x,y]=({main:["fsx","fsy"],title:["csx","csy"],icon:["isx","isy"]})[type]||["stretchX","stretchY"];
        const defaults=type==="main"?D.p.frame_default:["title","icon"].includes(type)?D.p.card_default:null;
        const axis=k=>values[k]??(["main","title","icon"].includes(type)?d[k]??defaults?.[k]:undefined)??1;
        values={...values,[x]:axis(x),[y]:axis(y)};
        const lo=type==="icon"?40:type==="zoom"?100:25,hi=type==="icon"?200:300;
        fields=[...fields,field(x,"Horizontal scale",lo,hi),field(y,"Vertical scale",lo,hi)];
      }
      items.push({type,id:String(uid),name,values,fields,action,makeBody,patch,range});
    }
    const simple=(type,name,values,fields,action)=>add(type,"",name,values,fields,action,v=>v,v=>v);
    const stored=(key,def)=>d[key]??D.p.frame_default?.[key]??def;
    simple("main","Main video",{fx:stored("fx",0),fy:stored("fy",0),fs:stored("fs",1)},
      [...xy("fx","fy",-50,50),size("fs",30,200)],"frame");
    function layer(type,group,row,name,fields,action,values=row){
      add(type,row.id,name,values,fields,action,v=>({value:{...row,...v}}),
        v=>({[group]:d[group].map(r=>r.id===row.id?{...r,...v}:r)}),row);
    }
    for(const r of d.source_views||[])layer("view","source_views",r,(r.kind==="camera"?"Camera":"Screen")+" · "+mt(r.start),
      [...xy("x","y",-10000,10000),size("scale",.1,10000)],"viewset");
    for(const r of d.footage||[]){
      const inside=r.target==="screen";
      const fields=inside?[...xy("screenX","screenY",-200,300),size("screenScale",1,800)]:[...xy("x","y",-200,300),size()];
      add("footage",r.id,(r.aiCard?"Graphic · ":inside?"Screen footage · ":"Footage · ")+r.name,
        {screenX:.5,screenY:.5,screenScale:1,...r},fields,"footageedit",v=>({value:{id:r.id,...v}}),
        v=>({footage:d.footage.map(e=>e.id===r.id?{...e,...v}:e)}),r);
    }
    if(D.p.mode==="vertical" && (d.card??false)){
      const card=(key,def)=>d[key]??D.p.card_default?.[key]??def;
      simple("title","Title card",{cx:card("cx",0),cy:card("cy",0),cs:card("cs",1)},
        [...xy("cx","cy",-100,100),size("cs",50,160)],"meta");
      if(savedIcon(CUR)!=="none")simple("icon","Title icon",{ix:card("ix",0),iy:card("iy",0),isize:card("isize",.28)},
        [field("ix","Position X",-45,45),field("iy","Position Y",-6,30),size("isize",12,50)],"meta");
    }
    if(captionStyle().enabled)add("captions","","Captions",captionStyle(),
      [field("x","Position X",0,100,1),field(captionStacked(captionStyle())?"splitY":"y","Position Y",0,100,1),field("scale","Scale",25,250,1)],
      "captionstyle",v=>({style:v}),v=>({caption:{...d.caption,...v}}));
    for(const r of D.motions?.[CUR]||[])if(r.placement)add("motion",r.id,r.name,r.placement,[...xy(),size("scale",10,300)],
      "motionplacement",v=>({id:r.id,placement:{...r.placement,...v}}),null,r.ranges?.length?{start:r.ranges[0][0],end:r.ranges[0][1]}:null);
    for(const r of currentBroll()?.broll||[])add("broll",r.key,"B-roll · "+r.name,
      bpos(r),[...xy("x","y",-1000,1000),size("scale",1,1000)],"brollpos",v=>({key:r.key,...bpos(r),...v}),null);
    for(const r of d.screen_zooms||[])layer("zoom","screen_zooms",r,"Zoom · "+mt(r.start),
      [field("x","Focus X",0,100),field("y","Focus Y",0,100),size("scale",100,500)],"screenzoom");
    for(const r of d.screen_callouts||[])layer("callout","screen_callouts",r,(r.label||"Arrow")+" · "+mt(r.start),
      [...xy(),size("size",25,400)],"screencallout",{size:1,...r});
    (d.blurs||[]).forEach((r,i)=>{
      const fields=[field("x","Left",0,100*(1-r.w)),field("y","Top",0,100*(1-r.h)),
        field("w","Horizontal scale (width)",2,100*(1-r.x)),field("h","Vertical scale (height)",2,100*(1-r.y))];
      const update=v=>({blurs:d.blurs.map((e,j)=>i===j?{...e,...v}:e)});
      add("blur",i,"Blur "+(i+1),r,fields,"blurs",update,update,r.t0==null?null:{start:r.t0,end:r.t1});
    });
    return items;
  }
  function decision(c, original){
    return draft?.patch && draft.ctx===context() && c===CUR ? {...original,...draft.patch} : original;
  }
  function override(type,uid){return draft?.ctx===context() && draft.type===type && draft.id===String(uid)?draft.values:null;}
  function clear(){draft=null;}
  function clips(renderNow=true){
    revision++;LayerSelection.clear();tab="clips";kind="main";id="";owner=context();clear();
    if(renderNow)render();
  }
  function pick(type="main",uid=""){
    if(!enabled())return;
    revision++;LayerSelection.observe(type,uid);clear();tab="adjust";kind=type;id=String(uid);owner=context();render();
  }
  function choose(key){
    const [type,uid]=JSON.parse(key);
    const item=targets().find(r=>r.type===type&&r.id===uid);
    if(!item)return;
    V().pause();
    if(type==="broll")return selectBroll(uid,undefined,true);
    if(type==="view")return SourceViews.select(uid,null,true);
    if(type==="footage")return Footage.select(uid);
    if(type==="motion")return focusMotion(D.motions[CUR].findIndex(r=>r.id===uid),false,undefined,true);
    if(type==="zoom")return ScreenEdit.select(uid,true);
    if(type==="callout")return ScreenEdit.selectCall(uid,true);
    if(type==="blur"){dTab("blur");return pickBlur(Number(uid),true);}
    pick(type,uid);
  }
  function paint(){
    if(!CUR||!D)return;
    layFrame();layCard();layBlur();
  }
  function render(){
    const panel=document.getElementById("adjust-panel");
    if(!enabled()||!panel)return;
    if(owner!==context()){owner=context();kind="main";id="";tab="clips";clear();}
    const on=tab==="adjust";$(".stage").dataset.selectedLayer=on?kind:"";markBlocks();
    for(const b of document.querySelectorAll("#left-tabs [role=tab]")){
      const active=(b.dataset.tab==="adjust")===on;
      b.setAttribute("aria-selected",active);b.tabIndex=active?0:-1;
    }
    const batchButton=document.getElementById("batch-adjust");
    if(batchButton)batchButton.setAttribute("aria-expanded",String(on));
    panel.hidden=!on;
    const clipsPanel=document.getElementById("clips-panel");
    if(clipsPanel && clipsPanel.hidden!==on){
      const list=clipsPanel.querySelector(".clips");
      if(on && list.clientHeight)clipListView.top=list.scrollTop;
      clipsPanel.hidden=on;
      if(!on){list.scrollTop=clipListView.top;revealClipRow(list);}
    }
    if(!on)return;
    const items=targets();LayerSelection.reconcile(items);
    let item=items.find(t=>t.type===kind&&t.id===id);
    // B-roll metadata arrives asynchronously after a decision reload.
    if(!item && kind==="broll" && !currentBroll()){panel.textContent="Loading B-roll placement…";return;}
    if(!item){item=items[0];kind=item.type;id=item.id;clear();}
    const moreOpen=panel.dataset.focus===ref(kind,id)&&panel.querySelector(".adjust-more")?.open;
    if(panel.dataset.focus!==ref(kind,id))panel.scrollTop=0;
    panel.dataset.focus=ref(kind,id);
    panel.replaceChildren();
    const picker=document.createElement("select");picker.setAttribute("aria-label","Selected layer");
    for(const t of items)picker.add(new Option(t.name,ref(t.type,t.id),false,t===item));
    picker.onchange=()=>{picker.blur();choose(picker.value);};
    const multiple=LayerSelection.count()>1;
    if(multiple){const n=document.createElement("b");n.className="selection-count";n.textContent=LayerSelection.count()+" layers selected";panel.append(n);}
    panel.append(picker);

    const group=document.createElement("fieldset");group.className="adjust-fields";
    const legend=document.createElement("legend");legend.textContent="Position and size";group.append(legend);
    for(const f of item.fields){
      const label=document.createElement("label");label.textContent=f.label;
      const input=document.createElement("input");input.type="number";input.className="pt-scrub";input.dataset.transform=f.key;
      input.min=+f.min.toFixed(4);input.max=+f.max.toFixed(4);input.step="any";input.dataset.scrubRate=".5";
      input.defaultValue=input.value=+(item.values[f.key]*f.factor).toFixed(3);input.title="Drag sideways or type a percentage";
      const unit=document.createElement("span");unit.textContent="%";
      label.append(input,unit);group.append(label);
      input.oninput=()=>{
        const n=input.valueAsNumber;
        if(!Number.isFinite(n)||n<f.min||n>f.max)return;
        const values={[f.key]:n/f.factor};
        draft={ctx:context(),type:kind,id,values,patch:item.patch?.(values)};
        paint();
      };
      input.onchange=()=>{
        const n=input.valueAsNumber;
        if(!Number.isFinite(n)){clear();render();paint();return;}
        const value=Math.min(f.max,Math.max(f.min,n))/f.factor;
        if(Math.abs(value-item.values[f.key])<1e-8){clear();paint();return;}
        return commit(item,{[f.key]:value});
      };
      input.onkeydown=e=>{if(e.key==="Enter"){e.preventDefault();input.blur();}else if(e.key==="Escape"){
        e.preventDefault();e.stopPropagation();input.value=input.defaultValue=+(item.values[f.key]*f.factor).toFixed(3);clear();input.blur();paint();
      }};
    }
    panel.append(group);alignment(panel,item); panel.inert=!!saving;
    const buttons=document.createElement("div");buttons.className="view-actions";
    const button=(text,fn)=>{const b=document.createElement("button");b.type="button";b.textContent=text;b.onclick=fn;buttons.append(b);};
    if(kind==="main"){
      button("Reset",()=>commit(item,{fx:0,fy:0,fs:1,fsx:1,fsy:1}));
      button("Apply to all",makeFrameDefault);buttons.lastChild.dataset.bulk="";buttons.lastChild.title="Use this picture placement across clips";
      panel.append(buttons);panel.insertAdjacentHTML("beforeend",Styles.bar("picture"));
    }else if(kind==="footage" && item.values.aiCard){
      button("Edit design…",()=>clipIllustration(item.values));
      button("Apply to all",()=>decide("graphicstyleall",{id:item.id}));
      buttons.lastChild.dataset.bulk="";
      buttons.lastChild.title="Copy zoom, fonts, caption paint and transitions. Copy the position and size, keeping each design and timing.";
      panel.append(buttons);
    }
    styleControls(panel,item);extraStyles(panel,item);layerActions(panel,item);
    if(moreOpen)panel.querySelector(".adjust-more").open=true;
  }
  function glyph(path,rotate=false){
    return '<svg aria-hidden="true" width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path '+(rotate?'transform="matrix(0 1 1 0 0 0)"':'')+' d="'+path+'"/></svg>';
  }
  function aligned(item,axis,f){
    const v=item.values,field=item.fields[axis],key=field.key;
    const dim=axis?"height":"width",edge=axis?"top":"left";
    const centered=size=>(f-.5)*(1-size);
    switch(item.type){
      case "main":return centered(v.fs*(axis?v.fsy:v.fsx));
      case "view":{
        const box=SourceViews.box(v);
        return .5+centered(axis?box.h:box.w);
      }
      case "footage":{
        if(f===.5)return .5;
        const size=Footage.bounds(v);
        return size ? .5+centered(size[axis]) : null;
      }
      case "broll":{
        const shot=currentBroll().broll.find(r=>r.key===item.id);
        const [w,h]=ScreenEdit.output(),cfg=ShotBackground.value("broll",shot.key,shot.desktop);
        const ar=cfg&&cfg.mode!=="off"?w/h:shot.ar;
        const height=Math.max(w/ar,h)*v.scale;
        return centered(axis?height*v.stretchY/h:height*ar*v.stretchX/w);
      }
      case "blur":return f*(1-(axis?v.h:v.w));
      case "title":{
        updateTitleGuide();
        const guide=$("#title-guide"),r=guide.firstElementChild.getBoundingClientRect();
        const base=$("#cardov").parentElement.getBoundingClientRect();
        if(!r[dim]||!base[dim])return null;
        return v[key]+(base[edge]-r[edge]+f*(base[dim]-r[dim]))/base[dim];
      }
      case "motion":{
        const rects=Array.from(document.querySelectorAll("#motion-overlay [data-motion-id]"))
          .filter(el=>el.dataset.motionId===item.id).map(el=>el.getBoundingClientRect()).filter(r=>r[dim]);
        const base=$("#motion-overlay").getBoundingClientRect();
        if(!rects.length||!base[dim])return f;
        const start=Math.min(...rects.map(r=>r[edge])),end=Math.max(...rects.map(r=>r[edge]+r[dim]));
        return v[key]+(base[edge]-start+f*(base[dim]-end+start))/base[dim];
      }
      case "icon":{
        const bounds=iconBounds(v.isize,v.isx,v.isy);
        return axis ? f*(1-bounds.height)-bounds.top : centered(bounds.width);
      }
      case "captions":{
        const r=$("#caption-overlay").getBoundingClientRect(),space=positionSpace(item);
        return 100*(.5+centered(r[dim]&&space[dim]?r[dim]/space[dim]:0));
      }
      default:return f;
    }
  }
  function alignment(panel,item){
    const row=document.createElement("div");row.className="adjust-align";
    row.setAttribute("role","group");row.setAttribute("aria-label","Alignment");
    const paths=["M2 3H22 M7 6V21H10V6Z M15 6V15H18V6Z","M2 12H22 M7 3V21H10V3Z M15 7V17H18V7Z","M2 21H22 M7 3V18H10V3Z M15 9V18H18V9Z"];
    ["top","middle vertically","bottom","left","center horizontally","right"].forEach((name,i)=>{
      const b=document.createElement("button");b.type="button";b.title="Align "+name;
      b.setAttribute("aria-label",b.title);b.innerHTML=glyph(paths[i%3],i>=3);
      b.onclick=()=>{
        const axis=i<3?1:0,field=item.fields[axis],value=aligned(item,axis,(i%3)/2);
        if(!Number.isFinite(value))return say("Move the playhead onto this layer and wait for its preview.");
        const result=Math.max(field.min,Math.min(field.max,value*field.factor))/field.factor;
        if(Math.abs(result-value)>.00001)say("Reached the position limit for this layer.");
        if(Math.abs(result-item.values[field.key])>.000001)return commit(item,{[field.key]:result});
      };
      row.append(b);
    });
    panel.append(row);
  }
  function extraStyles(panel,item){
    const more=document.createElement("details");more.className="adjust-more";
    more.innerHTML="<summary>More styles</summary>";
    const section=(name,group,handler)=>{
      const block=document.createElement("div");
      const label=document.createElement("strong");label.textContent=name;block.append(label);
      if(group)block.insertAdjacentHTML("beforeend",Styles.bar(group));
      if(handler){
        const b=document.createElement("button");b.type="button";b.textContent="Apply to all";b.dataset.bulk="";
        b.title="Apply "+name+" across clips";b.onclick=handler;block.append(b);
      }
      more.append(block);return block;
    };
    const scope=({main:"clip",view:"view/"+item.id,icon:"title",title:"title",captions:"captions",
      callout:"callout/"+item.id,broll:"broll/"+item.id,motion:"motion/"+item.id})[item.type];
    if(scope&&Styles.hasTarget(scope)){
      const block=section("Look · selected layer","look",Styles.applyAll);
      const activate=()=>Styles.setTarget(scope);
      block.addEventListener("click",activate,true);block.addEventListener("change",activate,true);
    }
    if(!D.p.batch){
      const block=section("Full appearance",null,()=>$("#appearance-presets [data-all]").click());
      const save=document.createElement("button");save.type="button";save.textContent="Save style…";
      save.onclick=()=>$("#appearance-presets [data-save]").click();
      block.insertBefore(save,block.lastChild);
      block.lastChild.disabled=!names().some(c=>c!==CUR&&!D.p.decisions[c]?.appearance_locked);
    }
    if(Covers.enabled(CUR))section("Shorts cover",null,Covers.applyAll);
    if(D.music?.[CUR]?.[0])section("Music","music",()=>decide("musicall",{}));
    section(ScreenEdit.bgView()?"View background":"Desktop background","desktop",ScreenEdit.bgView()?null:ScreenEdit.makeDefault);
    panel.append(more);
  }
  function styleControls(panel,item){
    const {type,id:uid,values:v}=item;
    const group=type==="view"?v.kind:({captions:"caption",icon:"title",title:"title",motion:"motion",zoom:"zoom",callout:"callout",blur:"blur",broll:"broll"})[type];
    if(!group)return;
    const bulk=(hint,fn)=>{
      const b=document.createElement("button");b.type="button";b.className="pt-apply-all";
      b.title=hint;b.textContent="Apply to all";b.onclick=fn;panel.append(b);
    };
    panel.insertAdjacentHTML("beforeend",Styles.bar(group));
    if(type==="view"){
      bulk("Copy this "+group+" style to other clips",()=>Styles.copyView(v));
      const title=document.createElement("strong");title.textContent="Camera & Screen";panel.append(title);
      panel.insertAdjacentHTML("beforeend",Styles.pairBar(!SourceViews.cropDraft()&&["camera","screen"].every(k=>SourceViews.pieceFor(k)),!!SourceViews.cropDraft()));
      bulk("Style matching Camera and Screen views",()=>Styles.copyLayout());
    }
    if(group==="title")bulk("Copy title style, size and position",makeCardDefault);
    if(type==="captions")bulk("Copy caption style and on-screen positions, keeping each clip timeline",()=>D.p.batch&&typeof window.parent.batchCaptions==="function"?window.parent.batchCaptions("style"):decide("captiondefault",{}));
    if(type==="blur")bulk("Update matching blur squares",()=>makeBlurDefault(Number(uid)));
    if(type==="motion")bulk("Style animations with the same template",()=>saveMotionDefault(D.motions[CUR].findIndex(m=>m.id===uid)));
  }
  function layerActions(panel,item){
    const {type,id:uid,values}=item;
    const bar=document.createElement("div");bar.className="view-actions adjust-actions";
    const btn=(label,action,hint)=>{
      const el=document.createElement("button");el.type="button";el.setAttribute("aria-label",label);el.title=label+" · "+hint;
      el.innerHTML=glyph({Add:"M12 4V20M4 12H20",Replace:"M3 8H21L16 3M21 16H3L8 21",Remove:"M3 6H21M9 6V3H15V6M6 6L7 21H17L18 6M10 10V17M14 10V17","Add Background":"M3 4H21V20H3ZM3 17L10 10L15 15L18 12L21 15M16 8h1"}[label]);el.disabled=!action;
      el.onclick=()=>Promise.resolve().then(action).catch(e=>say(e.message));bar.append(el);
    };
    const inside=type==="view"&&values.kind==="screen" || type==="footage"&&values.target==="screen";
    btn("Add",()=>Footage.add(inside?"screen":"canvas"),inside?"Add footage inside Screen at the playhead":"Insert footage at the playhead");
    if((type==="footage" && !values.aiCard) || type==="broll")
      btn("Add Background",()=>ShotBackground.open(type,uid),"Frame this shot for its timeline duration");
    const replacements={
      footage:()=>Footage.replaceSelected(uid),
      view:()=>{SourceViews.select(uid,null,true);SourceViews.begin(values.kind,true);},
      broll:()=>replaceBroll(uid),
      motion:()=>replaceMotion(uid),
      icon:()=>{setFeature("title",true);loadIconBox().then(()=>$("#isel")?.focus());}
    };
    const replace=LayerSelection.count()===1 && replacements[type];
    btn("Replace",replace,replace?(type==="view"?"Redraw this crop":"Choose a replacement for this layer"):"Select one layer with replaceable media");
    btn("Remove",type==="main"?null:()=>LayerSelection.edit("remove"),type==="main"?"The original livestream stays in place":"Remove the selected layers from this clip");
    panel.append(bar);
  }
  async function replaceBroll(uid){
    const owner=context(),file=(await api("/api/pick",{kind:"footage"})).folder;
    if(file && context()===owner)await decide("brollreplace",{key:uid,file});
  }
  async function replaceMotion(uid){
    const owner=context(), library=await api("/api/motions");
    if(context()!==owner)return;
    if(!library.length)return say("Save a motion in My Templates first.");
    const dialog=document.createElement("dialog"),label=document.createElement("label"),list=document.createElement("select");
    label.textContent="Replacement motion ";label.append(list);dialog.append(label);
    for(const m of library)list.add(new Option(m.name,m.id));
    for(const text of ["Cancel","Replace"]){
      const button=document.createElement("button");button.type="button";button.textContent=text;
      button.onclick=()=>dialog.close(text);dialog.append(button);
    }
    document.body.append(dialog);const answer=new Promise(resolve=>dialog.addEventListener("close",resolve,{once:true}));
    dialog.showModal();await answer;const ok=dialog.returnValue==="Replace";dialog.remove();
    if(ok&&context()===owner)await decide("motionreplace",{id:uid,template:list.value});
  }
  async function commit(item,values){
    if(saving)return;
    const ctx=context();
    const body=item.makeBody(values);
    clear();
    const panel=document.getElementById("adjust-panel");if(panel)panel.inert=true;
    try{saving=decide(item.action,body);await saving;}
    catch(e){say(e.message);}
    finally{saving=null;if(context()===ctx){render();paint();}}
  }
  function tabKey(e){
    if(!["ArrowLeft","ArrowRight","Home","End"].includes(e.key))return;
    e.preventDefault();e.stopPropagation();
    const open=e.key==="End"||(e.key!=="Home"&&tab==="clips");
    if(open)pick(kind,id);else clips();
    document.querySelector('#left-tabs [aria-selected="true"]').focus();
  }
  const editingTitle=()=>enabled() && owner===context() && tab==="adjust" && kind==="title";
  let guideImage="",consumedPreview=false;
  function iconBounds(size,sx,sy){
    const im=$("#cardov"),w=im.naturalWidth,h=im.naturalHeight;
    const bottom=Math.floor(h*(cv(CUR,"title_style","gold")==="gold" ? .042 : .07))+Number(im.dataset.inset||0)-3;
    const scale=cv(CUR,"cs",1);
    sx/=scale*cv(CUR,"csx",1);
    sy/=scale*cv(CUR,"csy",1);
    const fit=Math.min(1,(bottom-2)/(w*size*sy));
    const height=Math.round(w*size*sy*fit);
    return {width:size*sx*fit,height:height/h,top:(bottom-height)/h};
  }
  function updateTitleGuide(){
    const guide=$("#title-guide"),im=$("#cardov");
    if(!guide || !im)return;
    const selected=editingTitle() && V().paused && !TrackStack.hidden("title");
    im.closest(".stage").classList.toggle("title-placement-mode",Boolean(selected && featureIsOpen("title")));
    guide.hidden=!selected || !im.complete || !im.naturalWidth;
    if(guide.hidden || guideImage===im.currentSrc)return;
    const canvas=document.createElement("canvas");
    const k=Math.min(1,220/Math.max(im.naturalWidth,im.naturalHeight));
    const w=canvas.width=Math.max(1,Math.round(im.naturalWidth*k)),h=canvas.height=Math.max(1,Math.round(im.naturalHeight*k));
    const ctx=canvas.getContext("2d");ctx.drawImage(im,0,0,w,h);
    const pixels=ctx.getImageData(0,0,w,h).data;
    let left=w,top=h,right=0,bottom=0;
    for(let y=0;y<h;y++)for(let x=0;x<w;x++){
      if(pixels[4*(y*w+x)+3]<=24)continue;
      left=Math.min(left,x);top=Math.min(top,y);right=Math.max(right,x+1);bottom=Math.max(bottom,y+1);
    }
    const rect=guide.firstElementChild;
    rect.hidden=right<=left || bottom<=top;
    Object.assign(rect.style,{left:100*left/w+"%",top:100*top/h+"%",width:100*(right-left)/w+"%",height:100*(bottom-top)/h+"%"});
    guideImage=im.currentSrc;
  }
  function alphaHit(im,cx,cy){
    const box=im.getBoundingClientRect();
    if(!im.complete||!im.naturalWidth||!box.width||!box.height)return false;
    const x=Math.floor((cx-box.left)*im.naturalWidth/box.width);
    const y=Math.floor((cy-box.top)*im.naturalHeight/box.height);
    if(x<0||y<0||x>=im.naturalWidth||y>=im.naturalHeight)return false;
    const surface=document.createElement("canvas");surface.width=surface.height=1;
    const ctx=surface.getContext("2d");ctx.drawImage(im,x,y,1,1,0,0,1,1);
    return ctx.getImageData(0,0,1,1).data[3]>24;
  }
  function positionSpace(item){
    if(item.type==="footage" && item.values.target==="screen")return SourceViews.screenArea();
    if(item.type==="blur")return $(item.values.space==="canvas"?"#canvas-blurs":"#blurlay").getBoundingClientRect();
    if(item.type==="icon")return $("#cardov").getBoundingClientRect();
    if(item.type==="view")return $(item.values.kind==="camera"?"#camera-layer":"#view-mount").getBoundingClientRect();
    if(item.type==="callout")return $("#source-callouts").getBoundingClientRect();
    const stage=$(".stage"), composition=$("#composition").getBoundingClientRect();
    const [w,h]=item.type==="main" && !(SourceViews.visibleAt()&1)
      ? [V().videoWidth||D.p.width,V().videoHeight||D.p.height] : ScreenEdit.output();
    const fit=Math.min(stage.clientWidth/w,stage.clientHeight/h);
    return {width:w*fit*composition.width/stage.clientWidth,height:h*fit*composition.height/stage.clientHeight};
  }
  function beginMove(e,type,key){
    const main=type==="main",item=targets().find(t=>t.type===type&&t.id===key);
    if(!item||saving)return;
    const space=positionSpace(item);
    if(!space?.width||!space.height)return;
    const ctx=context(),stage=$(".stage"),pointer=e.pointerId,x=e.clientX,y=e.clientY;
    const controller=new AbortController(),opts={signal:controller.signal};
    const fields=item.fields.slice(0,2);
    let moved=false,values=null,frame=0;
    if(!main){V().pause();choose(ref(type,key));consumedPreview=true;e.preventDefault();e.stopImmediatePropagation();}
    function move(ev){
      if(ev.pointerId!==pointer||ctx!==context())return;
      const dx=ev.clientX-x,dy=ev.clientY-y;
      if(!moved && Math.hypot(dx,dy)<3)return;
      if(!moved){
        if(main){V().pause();pick();consumedPreview=true;}
        moved=true;stage.classList.add("moving-preview-item");stage.setPointerCapture(pointer);
      }
      values={};
      fields.forEach((f,i)=>{
        const delta=(i?dy/space.height:dx/space.width)*100;
        const n=Math.max(f.min,Math.min(f.max,item.values[f.key]*f.factor+delta));
        values[f.key]=+(n/f.factor).toFixed(5);
        const input=document.querySelector('#adjust-panel [data-transform="'+f.key+'"]');
        if(input)input.value=+n.toFixed(2);
      });
      draft={ctx,type,id:key,values,patch:item.patch?.(values)};
      if(!frame)frame=requestAnimationFrame(()=>{frame=0;paint();});
    }
    function finish(ev){
      if(ev.pointerId!==pointer)return;
      if(ev.type==="pointerup")move(ev);
      controller.abort();cancelAnimationFrame(frame);
      stage.classList.remove("moving-preview-item");
      if(stage.hasPointerCapture(pointer))stage.releasePointerCapture(pointer);
      if(ctx!==context())return;
      if(ev.type==="pointerup" && moved && values)commit(item,values);
      else if(moved){clear();render();paint();}
    }
    window.addEventListener("keydown",event=>{
      if(event.key==="Escape" && moved){
        event.preventDefault();event.stopImmediatePropagation();
        finish({pointerId:pointer,type:"pointercancel"});
      }
    },{...opts,capture:true});
    window.addEventListener("pointermove",move,opts);
    for(const event of ["pointerup","pointercancel","lostpointercapture"])window.addEventListener(event,finish,opts);
  }
  function previewPointer(e){
    if(e.type==="pointerdown")consumedPreview=false;
    if(e.type==="click" && consumedPreview){consumedPreview=false;e.preventDefault();e.stopImmediatePropagation();return;}
    if(e.type!=="pointerdown" || !D || !CUR || e.button!==0 || e.isPrimary===false)return;
    if(blurPlace || ScreenEdit.isPicking() || e.target.closest("button:not(#camera-hit),input,.bbox,#view-source,#view-handle,#motion-placement-grip,.placing,.footage-place,.source-inspection"))return;
    const x=e.clientX,y=e.clientY;
    function inside(el){
      if(!el || el.hidden || getComputedStyle(el).visibility==="hidden")return false;
      const r=el.getBoundingClientRect();
      return x>=r.left && x<r.right && y>=r.top && y<r.bottom;
    }
    if(!inside($("#output-image")))return;
    const card=$("#cardov");
    if(!enabled()){
      if(e.target===card && alphaHit(card,x,y))dragPreviewTitle(e);
      return;
    }
    if(!$("#cover-ink").hidden && inside($("#cover-ink")))return;
    const shot=$("#blay").dataset.shot;
    const brollHit=()=>inside($("#blay")) && ["#broll-card","#brollimg","#brollv"].some(k=>inside($(k)));
    const captionHit=()=>inside($("#caption-overlay"));
    const titleHit=()=>TrackStack.front().includes("title") && inside(card) && alphaHit(card,x,y);
    const title=()=>{consumedPreview=true;dragPreviewTitle(e);};
    function iconHit(){
      if(savedIcon(CUR)==="none" || !titleHit())return false;
      const box=card.getBoundingClientRect(),u=(x-box.left)/box.width,v=(y-box.top)/box.height;
      const bounds=iconBounds(cv(CUR,"isize",.28),cv(CUR,"isx",1),cv(CUR,"isy",1));
      const top=bounds.top+cv(CUR,"iy",0);
      return Math.abs(u-.5-cv(CUR,"ix",0))<=bounds.width/2 && v>=top && v<top+bounds.height;
    }
    const maskHit=(selector,uid)=>Array.from(document.querySelectorAll(selector+" .bbox")).reverse()
      .find(el=>(uid==null || el.dataset.i===uid) && inside(el));
    const callHit=uid=>Array.from(document.querySelectorAll("#source-callouts img")).reverse()
      .find(im=>(!uid || im.dataset.calloutId===uid) && inside(im) && alphaHit(im,x,y));
    const motionHit=uid=>Array.from(document.querySelectorAll("#motion-overlay [data-motion-id]")).reverse()
      .find(el=>(!uid || el.dataset.motionId===uid) && inside(el));
    // An explicit selection can be grabbed through another overlapping overlay.
    if(tab==="adjust" && kind==="captions" && captionHit())return beginMove(e,"captions","");
    if(tab==="adjust" && kind==="broll" && id===shot && brollHit())return beginMove(e,"broll",shot);
    if(tab==="adjust"){
      if(kind==="icon" && iconHit())return beginMove(e,"icon","");
      if(kind==="motion" && motionHit(id))return beginMove(e,kind,id);
      if(kind==="callout" && callHit(id))return beginMove(e,kind,id);
      if(kind==="view" && [SourceViews.hit(x,y,"camera"),SourceViews.hit(x,y,"screen")].includes(id))return beginMove(e,kind,id);
      if(kind==="footage" && [Footage.hit(x,y,true),Footage.hit(x,y,false,"graphic"),Footage.hit(x,y,false,"footage")].includes(id))return beginMove(e,kind,id);
    }
    const mask=maskHit("#canvas-blurs");if(mask)return beginMove(e,"blur",mask.dataset.i);
    if(editingTitle() && !TrackStack.hidden("title") && inside($("#title-guide span")))return title();
    if(captionHit())return beginMove(e,"captions","");
    const motion=motionHit();
    if(motion)return beginMove(e,"motion",motion.dataset.motionId);
    for(const track of TrackStack.custom()?TrackStack.front():["media","title"]){
      if(track==="title" && titleHit()){
        if(iconHit())return beginMove(e,"icon","");
        return title();
      }
      if(track==="graphic" || track==="footage" || track==="media"){
        const key=Footage.hit(x,y,false,track);if(key)return beginMove(e,"footage",key);
      }
    }
    if(brollHit())return beginMove(e,"broll",shot);
    const cam=SourceViews.hit(x,y,"camera");if(cam)return beginMove(e,"view",cam);
    const call=callHit();
    if(call)return beginMove(e,"callout",call.dataset.calloutId);
    const insert=Footage.hit(x,y,true);if(insert)return beginMove(e,"footage",insert);
    const screen=SourceViews.hit(x,y,"screen");if(screen)return beginMove(e,"view",screen);
    const sourceMask=maskHit("#blurlay");if(sourceMask)return beginMove(e,"blur",sourceMask.dataset.i);
    if(!TrackStack.hidden("main") && inside(V()))beginMove(e,"main","");
  }
  // A network refresh must not replace a number field while it is being scrubbed.
  function refreshTargets(){
    if(tab==="adjust" && !document.getElementById("adjust-panel")?.contains(document.activeElement))render();
  }
  function markBlocks(){
    updateTitleGuide();
    for(const el of document.querySelectorAll("#timeline-tracks [data-transform-ref]")){
      el.classList.toggle("adjust-selected",tab==="adjust" && (el.dataset.transformRef===ref(kind,id)||LayerSelection.has(el.dataset.transformRef)));
    }
  }
  return {decision,override,render,clips,pick,tabKey,open:()=>pick(kind,id),settled:()=>saving,
    updateTitleGuide,editingTitle,revision:()=>revision,previewPointer,refreshTargets,ref,markBlocks,maskDraft:()=>draft?.ctx===context()?draft.patch?.blurs:null};
})();
