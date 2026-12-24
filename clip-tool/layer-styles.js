// Appearance presets are stored by the local application and survive browser changes.
const Styles = (() => {
  const pick = (v,keys)=>Object.fromEntries(keys.filter(k=>v?.[k]!=null).map(k=>[k,v[k]]));
  const fields=["temperature","tint","exposure","contrast","blacks","whites","saturation","vibrance","sharpen","detail","vignette"];
  const label={temperature:"Temperature",tint:"Tint",blacks:"Black point",whites:"White point"};
  let target="clip", draft=null, pending=null;
  let originalFor = null;
  const clipKey = () => JSON.stringify([OUT, CUR]);
  const bypassed = () => originalFor !== null && originalFor === clipKey();
  function updateEye() {
    const button = $("#look-eye"), original = bypassed();
    button.innerHTML = eyeIcon(!original) + (original ? "Before" : "After");
    button.setAttribute("aria-label", "Preview Look adjustments");
    button.setAttribute("aria-pressed", String(!original));
    button.title = original ? "Show your Look adjustments" : "Show the original colors and bypass Look effects";
  }
  function compare() {
    originalFor = bypassed() ? null : clipKey();
    updateEye();
    refresh();
  }
  const owner=()=>JSON.stringify([OUT,CUR,target]);
  const base=()=>dec(CUR).grade ?? (Object.hasOwn(dec(CUR),"lut") ? dec(CUR).lut : D.p.lut) ?? {};
  function recipe(key) {
    if(draft?.owner===owner() && key===target)return draft.value;
    if(key==="clip")return base();
    if(key.startsWith("view/"))return dec(CUR).source_views?.find(v=>"view/"+v.id===key)?.grade ?? recipe("clip");
    return dec(CUR).layer_grades?.[key] || {};
  }
  function targets(){
    const out=[["clip","Clip footage"]];
    for(const [i,v] of (dec(CUR).source_views||[]).entries())out.push(["view/"+v.id,(v.kind==="camera"?"Camera":"Screen")+" · "+mt(v.start)+"–"+mt(v.end)]);
    for(const v of dec(CUR).screen_callouts||[])out.push(["callout/"+v.id,"Callout · "+(v.label || mt(v.start))]);
    if(D.opening_hooks?.[CUR])out.push(["hook","Opening hook"]);
    if(ScreenEdit.style().mode!=="off")out.push(["desktop","Desktop background"]);
    if(D.p.mode==="vertical"){
      if(!D.p.live_frame)out.push(["title","Title"]);
      for(const b of currentBroll()?.broll||[])out.push(["broll/"+b.key,"B-roll · "+b.name]);
    }
    for(const m of D.motions?.[CUR]||[])out.push(["motion/"+m.id,m.name]);
    if(captionStyle().enabled)out.push(["captions","Captions"]);
    return out;
  }
  function setTarget(key,open=false){target=key;draft=null;if(open)dTab("look");else drawLook();}
  function look(files){
    const choices=targets();if(!choices.some(([k])=>k===target))target="clip";
    const v=recipe(target);
    const inputs=fields.map(k=>`<label class="grade-field">${label[k]||k[0].toUpperCase()+k.slice(1)}<input aria-label="${label[k]||k}" class="pt-scrub" type="number" min="${["sharpen","vignette"].includes(k)?0:-100}" max="100" value="${v[k]||0}" oninput="Styles.adjust('${k}',this.valueAsNumber)" onchange="Styles.commit()"></label>`).join("");
    return `<section class="tsec"><h4>Color adjustment</h4><label>Adjust <select onchange="Styles.setTarget(this.value)">${choices.map(([k,n])=>`<option value="${esc(k)}" ${target===k?"selected":""}>${esc(n)}</option>`).join("")}</select></label>
      <div class="grade-fields">${inputs}</div><label>Color LUT <select onchange="Styles.adjust('file',this.value);Styles.commit()"><option value="">None</option>${files.map(f=>`<option value="${esc(f.file)}" ${v.file===f.file?"selected":""}>${esc(f.name)}</option>`).join("")}</select></label>
      <button onclick="Styles.importLut()">Import .cube…</button><label class="grade-field">LUT strength (%)<input class="pt-scrub" type="number" min="0" max="100" value="${Math.round((v.mix??1)*100)}" oninput="Styles.adjust('mix',this.valueAsNumber/100)" onchange="Styles.commit()"></label>
      <div class="row"><button onclick="Styles.reset()">Reset color</button><button onclick="Styles.applyAll()" data-bulk title="Copy this look to matching layers">Apply to all</button></div>${bar("look")}</section>`;
  }
  function adjust(k,n){if(typeof n==="number"&&!Number.isFinite(n))return;draft={owner:owner(),value:{...recipe(target),[k]:n}};refresh();}
  function refresh(){layFrame();brollTick();paintMotions();paintCaptions();}
  async function commit(all=false){
    const value=recipe(target),old=draft;
    const write=decide("grade",{target,value,all});pending=write;
    try{await write;} finally{if(pending===write)pending=null;if(old===draft)draft=null;}refresh();
  }
  async function importLut(){
    const before=owner(), file=(await api("/api/pick",{file:true,kind:"lut"})).folder;
    if(!file || owner()!==before)return;
    const imported=await api("/api/import-lut",{file});LUTS=null;
    if(owner()===before){adjust("file",imported.file);await commit();}
  }
  function reset(){draft={owner:owner(),value:{}};return commit();}
  function applyAll(){if(confirm("Apply this look to matching layers throughout this project? Ctrl+Z undoes it."))return commit(true);}
  function bar(group){
    const options=D.visual_styles?.[group]||[];
    return `<div class="preset-bar"><button type="button" onclick="Styles.savePreset('${group}')">${group==="look"?"Save current LUT style":"Save style…"}</button>${options.length?`<select aria-label="Saved ${group} styles" onchange="if(this.value)Styles.loadPreset('${group}',this.value);this.selectedIndex=0"><option value="">${group==="look"?"Use saved LUT style…":"Use saved style…"}</option>${options.map(n=>`<option value="${esc(n)}">${esc(n)}</option>`).join("")}</select>`:""}</div>`;
  }
  function pairBar(canSave, editing){
    const names=D.visual_styles?.views || [];
    return `<div class="preset-bar"><button type="button" ${canSave?"":"disabled"} title="Save the locked Camera and Screen together for future clips" onclick="Styles.savePair()">Save Camera &amp; Screen style…</button>
      ${names.length?`<select aria-label="Apply Camera and Screen style" ${editing?"disabled":""} onchange="if(this.value)Styles.applyPair(this.value);this.selectedIndex=0"><option value="">Apply Camera &amp; Screen style…</option>${names.map(n=>`<option value="${esc(n)}">${esc(n)}</option>`).join("")}</select>`:""}</div>`;
  }
  async function savePair(){
    const project=OUT,c=CUR,name=prompt("Camera & Screen style name")?.trim();if(!name)return;
    if(D.visual_styles?.views?.includes(name)&&!confirm("Update this Camera & Screen style?"))return;
    try{
      await window.prepareToolSwitch();
      if(project!==OUT || c!==CUR)return;
      await api("/api/style-preset",{group:"views",clip:c,name});
      if(project===OUT && c===CUR){const names=D.visual_styles.views??=[];if(!names.includes(name))names.push(name);SourceViews.draw();Adjustment.render();say("Camera & Screen style saved.");}
    }catch(e){say(e.message);}
  }
  async function applyPair(name){
    try{
      const c=CUR,project=OUT;await window.prepareToolSwitch();if(project!==OUT || c!==CUR)return;
      await decide("viewpair",{clip:c,name});
      if(c===CUR && project===OUT){LUTS=null;SourceViews.reset();SourceViews.draw();invalidatePreviewFrame();}
    }catch(e){say(e.message);}
  }
  function values(g){
    const v=SourceViews.selected(), d=dec(CUR);
    switch(g){
      case "camera":case "screen":return v?.kind===g?{...pick(v,["crop","x","y","scale","stretchX","stretchY","desktop"]),grade:recipe("view/"+v.id),radius:SourceViews.effect(v,"radius"),shadow:SourceViews.effect(v,"shadow")}:null;
      case "look":return recipe(target);
      case "desktop":return {desktop:ScreenEdit.editingStyle()};
      case "picture":return {fx:fv(CUR,"fx",0),fy:fv(CUR,"fy",0),fs:fv(CUR,"fs",1),fsx:fv(CUR,"fsx",1),fsy:fv(CUR,"fsy",1)};
      case "caption":return captionStyle();
      case "music":return {value:d.music_level??.16};
      case "title":return Object.fromEntries(Object.entries({ix:0,iy:0,isize:.28,isx:1,isy:1,cx:0,cy:0,cs:1,csx:1,csy:1,title_style:"gold"}).map(([k,v])=>[k,cv(CUR,k,v)]));
      case "blur":return BLW[blurSel()]?pick(BLW[blurSel()],["w","h","s","f"]):null;
      case "hook":return pick(dec(CUR).opening_hook,["style","position","seconds","accent","hide_captions","sound","zoom"]);
      case "callout":return ScreenEdit.currentCall()?pick(ScreenEdit.currentCall(),["x","y","size","side","stretchX","stretchY"]):null;
      case "zoom":return ScreenEdit.current()?pick(ScreenEdit.current(),["x","y","scale","stretchX","stretchY"]):null;
      case "motion":return D.motions?.[CUR]?.find(m=>m.id===motionFocus)?.placement;
      case "broll":return selectedBroll()?bpos(selectedBroll()):null;
    }
  }
  async function savePreset(group){
    const value=values(group);if(!value)return say("Select a layer first.");
    const name=prompt("Style name")?.trim();if(!name)return;
    if(D.visual_styles?.[group]?.includes(name)&&!confirm("Replace this saved style?"))return;
    const p=OUT;await api("/api/style-preset",{group,name,value});
    if(OUT===p){const arr=(D.visual_styles[group]??=[]);if(!arr.includes(name))arr.push(name);draw();Adjustment.render();say("Style saved for future projects.");}
  }
  async function loadPreset(group,name){
    const p=OUT,c=CUR,id=SourceViews.selected()?.id,scope=target;
    const v=await api("/api/style-preset",{group,name});
    if(p!==OUT||c!==CUR||scope!==target||id!==SourceViews.selected()?.id)return;
    if(["camera","screen","look"].includes(group))LUTS=null;
    if(["camera","screen"].includes(group))return decide("viewstyle",{id,value:v});
    if(group==="desktop")return ScreenEdit.useStyle(v.desktop);
    if(group==="look"){draft={owner:owner(),value:v};return commit();}
    if(group==="picture")return decide("frame",v);
    if(group==="title")return decide("meta",v);
    if(group==="caption")return decide("captionstyle",{style:v});
    if(group==="music")return decide("musiclevel",v);
    if(group==="blur" && BLW[blurSel()]){const box=BLW[blurSel()];Object.assign(box,v);box.x=Math.min(box.x,1-box.w);box.y=Math.min(box.y,1-box.h);return saveBlurs();}
    if(group==="hook")return decide("openinghook",{config:{...dec(CUR).opening_hook,...v}});
    if(group==="callout" && ScreenEdit.currentCall())return decide("screencallout",{value:{...ScreenEdit.currentCall(),...v}});
    if(group==="zoom" && ScreenEdit.current())return decide("screenzoom",{value:{...ScreenEdit.current(),...v}});
    if(group==="motion"){const m=D.motions?.[CUR]?.find(m=>m.id===motionFocus);if(m)return saveMotionPlacement(m,v);}
    if(group==="broll" && selectedBroll())return decide("brollpos",{key:selectedBroll().key,x:v.x,y:v.y,scale:v.scale,stretchX:v.stretchX??1,stretchY:v.stretchY??1});
  }
  async function copyToClips(request, description){
    const source=CUR, project=OUT, others=Object.keys(D.p.resolved).filter(name=>name!==source && !D.p.decisions[name]?.appearance_locked && flow(name).length);
    if(!others.length)return say("No unlocked destination clips have a kept segment.");
    const dlg=document.createElement("dialog");dlg.className="copy-views";
    dlg.innerHTML='<form method="dialog"><h3>Apply to all</h3><p></p><label><input type="checkbox" data-all checked> Select all</label><div class="clip-picks"></div><label><input type="checkbox" data-layout> Also replace crops and create missing tracks</label><div class="row"><button value="cancel">Cancel</button><button class="go" value="apply">Apply</button></div></form>';
    dlg.querySelector("p").textContent=description+" Existing pieces keep their timing.";
    const list=dlg.querySelector(".clip-picks");
    const titles=others.map(nm);
    const inputs=others.map((name,index)=>{
      const label=document.createElement("label"),input=document.createElement("input");
      const title=titles[index], duplicate=titles.indexOf(title)!==titles.lastIndexOf(title);
      const caption=duplicate && title!==name ? title+" ("+name+")" : title;
      input.type="checkbox";input.checked=true;label.append(input,document.createTextNode(caption));list.append(label);return input;
    });
    const all=dlg.querySelector("[data-all]"), apply=dlg.querySelector('[value="apply"]');
    const sync=()=>{
      const count=inputs.filter(x=>x.checked).length;
      all.checked=count===inputs.length;all.indeterminate=count>0 && count<inputs.length;
      apply.disabled=count===0;apply.textContent="Apply to "+count+(count===1?" clip":" clips");
    };
    all.onchange=()=>{for(const input of inputs)input.checked=all.checked;sync();};
    list.onchange=sync;sync();document.body.append(dlg);
    const closed=new Promise(resolve=>dlg.addEventListener("close",resolve,{once:true}));dlg.showModal();await closed;
    const confirmed=dlg.returnValue==="apply", destinations=others.filter((_,i)=>inputs[i].checked);dlg.remove();
    if(confirmed && destinations.length && source===CUR && project===OUT)await decide("viewcopy",{...request,destinations,include_layout:dlg.querySelector("[data-layout]").checked});
  }
  function copyView(v=SourceViews.selected()){
    if(v)return copyToClips({id:v.id},"Copy this "+v.kind+" position, size and style to matching views. Crops stay local.");
  }
  function copyLayout(){
    return copyToClips({both:true,at:V().currentTime},"Copy position, size and style to matching solo or paired views.");
  }
  return {hasTarget:key=>targets().some(([id])=>id===key),pairBar,savePair,applyPair,importLut,copyLayout,bar,look,adjust,commit,reset,applyAll,setTarget,recipe:key=>bypassed()||!detailAllowed("look")?{}:recipe(key),savePreset,loadPreset,copyView,settled:()=>pending,compare,bypassed,updateEye,clearComparison:()=>{originalFor=null;}};
})();

const ColorPreview=createColorPreview("/api/grade-table",()=>{
  if(D && CUR){layFrame();brollTick();paintCaptions();paintMotions();}
},message=>say(message));

// DOM graphics retain their blend modes and alpha. Interpolate a smaller red/green grid
// for the interactive vector preview; the rendered preview uses the full export table.
const graphicLook=(()=>{
  const ns="http://www.w3.org/2000/svg", cache=new Map();
  return (key,value)=>{
    if(!ColorPreview.active(value))return "";
    const tab=ColorPreview.lookup(value,key);if(!tab)return "";
    const signature=JSON.stringify(value), old=cache.get(key);
    if(old?.signature===signature)return "url(#"+old.filter.id+")";
    if(!old && cache.size>=32){
      const [first,entry]=cache.entries().next().value;entry.filter.remove();cache.delete(first);
    }
    const f=old?.filter||document.createElementNS(ns,"filter");
    if(!old){f.id="grade-graphic-"+crypto.randomUUID();$("#blur-effects defs").append(f);}
    f.setAttribute("color-interpolation-filters","sRGB");
    let html='<feColorMatrix in="SourceGraphic" values="0 0 1 0 0  0 0 1 0 0  0 0 1 0 0  0 0 0 0 1" result="blue"/>';
    const tent=n=>[0,1,2,3,4].map(i=>+(i===n)).join(" ");
    for(const ch of ["R","G"])for(let n=0;n<5;n++){
      const chan=ch==="R"?"1 0 0":"0 1 0";
      html+=`<feColorMatrix in="SourceGraphic" values="0 0 0 0 1  0 0 0 0 1  0 0 0 0 1  ${chan} 0 0"/><feComponentTransfer result="${ch}${n}"><feFuncA type="table" tableValues="${tent(n)}"/></feComponentTransfer>`;
    }
    let previous="";
    for(let r=0;r<5;r++)for(let g=0;g<5;g++){
      const id=r+"_"+g;
      html+='<feComponentTransfer in="blue" result="colors'+id+'">';
      for(const [c,ch] of ["R","G","B"].entries()){
        const row=Array.from({length:33},(_,b)=>(tab[3*(r*8+33*g*8+1089*b)+c]/255).toFixed(4));
        html+=`<feFunc${ch} type="table" tableValues="${row.join(" ")}"/>`;
      }
      html+="</feComponentTransfer>";
      html+=`<feComposite in="colors${id}" in2="R${r}" operator="in"/><feComposite in2="G${g}" operator="in" result="slice${id}"/>`;
      if(previous)html+=`<feComposite in="${previous}" in2="slice${id}" operator="arithmetic" k2="1" k3="1" result="sum${id}"/>`;
      previous=(previous?"sum":"slice")+id;
    }
    for(const [k,step] of [["sharpen",1],["detail",2]]){
      if(!value[k])continue;
      const a=value[k]/400;
      html+=`<feConvolveMatrix in="${previous}" order="3" kernelMatrix="0 ${-a} 0 ${-a} ${1+4*a} ${-a} 0 ${-a} 0" kernelUnitLength="${step}" preserveAlpha="true" result="${k}"/>`;
      previous=k;
    }
    if(value.vignette){
      const side=128,mask=document.createElement("canvas");mask.width=mask.height=side;
      const ctx=mask.getContext("2d"),ramp=ctx.createRadialGradient(side/2,side/2,0,side/2,side/2,side/Math.SQRT2);
      for(let i=0;i<=16;i++){
        const light=Math.round(255*Math.cos(value.vignette*.009*i/16)**4);
        ramp.addColorStop(i/16,"rgb("+[light,light,light].join(",")+")");
      }
      ctx.fillStyle=ramp;ctx.fillRect(0,0,side,side);
      html+='<feImage href="'+mask.toDataURL()+'" x="0%" y="0%" width="100%" height="100%" preserveAspectRatio="none" result="shade"/><feBlend in="'+previous+'" in2="shade" mode="multiply" result="vignette"/>';
      previous="vignette";
    }
    f.innerHTML=html+`<feComposite in="${previous}" in2="SourceAlpha" operator="in"/>`;
    cache.set(key,{signature,filter:f});return "url(#"+f.id+")";
  };
})();
