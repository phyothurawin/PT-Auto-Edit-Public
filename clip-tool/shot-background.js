// The desktop belongs to one insert. Its canvas follows the insert's timing and transform.
const ShotBackground=(()=>{
  let draft=null;
  const surfaces=new Map(), plates=new Map();
  const context=()=>JSON.stringify([OUT,CUR]);
  const dialog=()=>document.getElementById("shot-background-dialog");
  function value(kind,id,saved){
    return draft?.owner===context() && draft.kind===kind && draft.id===id ? draft.cfg : saved;
  }
  function redraw(){
    Footage.paint();SourceViews.paint();brollTick();
  }
  function open(kind,id){
    const row=kind==="footage"?dec(CUR).footage?.find(r=>r.id===id):currentBroll()?.broll.find(r=>r.key===id);
    if(!row)return say("Select a footage or B-roll shot first.");
    const dlg=dialog();
    draft={owner:context(),kind,id,cfg:{...D.screen_defaults,mode:"wallpaper",...row.desktop}};
    dlg.querySelector("h3").textContent=row.name||row.file.split(/[\\/]/).pop();
    const preset=dlg.querySelector("form").elements.preset;
    preset.replaceChildren(...D.screen_presets.map(v=>new Option(v,v)));
    for(const el of dlg.querySelector("form").elements){if(el.name && Object.hasOwn(draft.cfg,el.name))el.value=draft.cfg[el.name];}
    dlg.querySelector("[data-remove]").hidden=!row.desktop;
    update();dlg.showModal();
  }
  function update(){
    const dlg=dialog();if(!draft)return;
    for(const [key,limit] of Object.entries({padding:35,radius:25,shadow:100,angle:360})){
      const el=dlg.querySelector("form").elements[key];if(el.value!=="")draft.cfg[key]=Math.max(0,Math.min(limit,Number(el.value)));
    }
    for(const key of ["preset","color","end_color","mode"])draft.cfg[key]=dlg.querySelector("form").elements[key].value;
    for(const el of dlg.querySelectorAll("[data-modes]"))el.hidden=!el.dataset.modes.split(" ").includes(draft.cfg.mode);
    redraw();
  }
  async function image(){
    const current=draft;
    const result=await api("/api/pick",{file:true,kind:"wallpaper"});
    if(!result.folder || current!==draft || current.owner!==context())return;
    const file=await api("/api/desktop-import",{file:result.folder});
    if(current!==draft || current.owner!==context())return;
    draft.cfg.image=file.image;
    dlgImageStatus("Image selected");update();
  }
  function dlgImageStatus(text){dialog().querySelector("[data-image-status]").textContent=text;}
  async function save(remove=false){
    const dlg=dialog(),current=draft;
    if(!current || current.owner!==context())return dlg.close();
    if(!remove && current.cfg.mode==="image" && !current.cfg.image)return say("Choose a background image first.");
    dlg.querySelector("fieldset").disabled=true;
    try{
      await decide("shotbackground",{target:current.kind,id:current.id,value:remove?{mode:"off"}:current.cfg});
      dlg.close();
    }catch(e){say(e.message);}
    finally{dlg.querySelector("fieldset").disabled=false;}
  }
  function close(){draft=null;dlgImageStatus("");if(D && CUR)redraw();}
  function picture(kind,id,cfg,el,aspect,displayWidth,displayHeight){
    const sw=el.videoWidth||el.naturalWidth,sh=el.videoHeight||el.naturalHeight;
    if(!cfg || cfg.mode==="off" || !sw || !sh || (cfg.mode==="image"&&!cfg.image))return el;
    const longest=Math.max(2,Math.min(1200,Math.ceil(Math.max(displayWidth,displayHeight)*Math.min(devicePixelRatio||1,2))));
    const w=Math.max(2,2*Math.round(longest*Math.min(1,aspect)/2)),h=Math.max(2,2*Math.round(longest*Math.min(1,1/aspect)/2));
    const url="/api/shot-matte?"+new URLSearchParams({out:OUT,sw,sh,w,h,style:JSON.stringify(cfg)});
    let plate=plates.get(url);
    if(!plate){
      plate=new Image();plate.onload=redraw;plate.src=url;
      if(plates.size>=12)plates.delete(plates.keys().next().value);
      plates.set(url,plate);
    }
    // Each card draws synchronously, so one reusable raster per painter is enough.
    let cv=surfaces.get(kind);
    if(!cv){cv=document.createElement("canvas");surfaces.set(kind,cv);}
    if(cv.width!==w)cv.width=w;if(cv.height!==h)cv.height=h;
    const ctx=cv.getContext("2d"),pad=Math.min(w,h)*cfg.padding/100;
    const k=Math.min((w-pad*2)/sw,(h-pad*2)/sh);
    const iw=Math.max(2,2*Math.floor(sw*k/2+.00001)),ih=Math.max(2,2*Math.floor(sh*k/2+.00001));
    ctx.fillStyle=cfg.color;ctx.fillRect(0,0,w,h);
    ctx.drawImage(el,Math.floor((w-iw)/2),Math.floor((h-ih)/2),iw,ih);
    if(plate.complete&&plate.naturalWidth)ctx.drawImage(plate,0,0);
    return cv;
  }
  return {open,value,picture,update,image,save,close};
})();
