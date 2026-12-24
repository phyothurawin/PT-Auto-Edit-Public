// Both local servers expose the same preferences and native folder picker.
const ExportSettings=(()=>{
  const overrides=new Map();
  let getContext=()=>({});
  function bind(fn){getContext=fn;}
  async function request(action,context={},extra={}){
    const res=await fetch("/api/export-settings",{method:"POST",headers:{"Content-Type":"application/json"},
      body:JSON.stringify({...context,...extra,action})});
    const data=await res.json();if(!res.ok||data.error)throw Error(data.error||"Could not read Export Settings.");return data;
  }
  const key=ctx=>JSON.stringify(ctx);
  function selected(ctx,r){
    const o=overrides.get(key(ctx));
    if(o && o.signature===JSON.stringify(r.config))return {...r,state:"override",folder:o.folder,exists:true,usable:true,reason:"Folder chosen for this export"};
    return r;
  }
  async function preview(ctx=getContext()){return selected(ctx,await request("preview",ctx));}
  async function refresh(){
    const node=document.querySelector("[data-export-path]");if(!node)return;
    const ctx=getContext();
    try{const r=await preview(ctx);if(node.isConnected && key(ctx)===key(getContext()))report(node,r);}
    catch(e){if(node.isConnected)node.textContent=e.message;}
  }
  async function choose(ctx=getContext()){
    const {picked}=await request("choose",ctx);
    if(picked){
      const {config}=await request("preview",ctx);
      if(config.mode==="auto")overrides.set(key(ctx),{folder:picked,signature:JSON.stringify(config)});
      await refresh();
    }
    return picked;
  }
  async function destination(ctx=getContext()){
    const r=await preview(ctx);
    if(r.folder){
      const x=await request("check",ctx,{folder:r.folder,manual:r.config.mode==="manual"||r.reason==="Folder chosen for this export"});
      if(x.usable)return r.folder;
    }
    return choose(ctx);
  }
  function element(tag,text){const el=document.createElement(tag);if(text!==undefined)el.textContent=text;return el;}
  function button(name,fn){
    const el=element("button",name);el.type="button";el.onclick=async()=>{try{await fn();}catch(e){const status=el.closest("dialog")?.querySelector("[role=status]");if(status)status.textContent=e.message;else alert(e.message);}};return el;
  }
  function select(items,value,update){
    const el=element("select");for(const item of items)el.add(new Option(item,item));
    el.value=value;el.onchange=()=>update(el.value);return el;
  }
  function input(value,update,placeholder=""){
    const el=element("input");el.value=value;el.placeholder=placeholder;el.oninput=()=>update(el.value);return el;
  }
  function label(text,control){const el=element("label");el.append(element("span",text),control);return el;}
  function report(node,r){
    const detailsOpen=node.querySelector("details")?.open;
    const titles={matched:"Rule matched",fallback:"Using the Otherwise folder",missing:"Missing recording details",
      unmatched:"No matching rule",no_project:"Choose a recording",manual:"Export location",override:"Manual override"};
    const title=element("strong",titles[r.state]||"Export location"),reason=element("span",r.reason);
    node.classList.add("pt-routing-preview");node.replaceChildren(title,reason);
    if(r.folder){
      const path=element("code",r.folder),actions=element("span");actions.className="pt-routing-actions";
      actions.append(button("Copy path",()=>navigator.clipboard.writeText(r.folder)));
      if(r.exists)actions.append(button("Open folder",async()=>{
        const response=await fetch("/api/opendest",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({path:r.folder})});
        if(!response.ok)throw Error((await response.json()).error||"Could not open folder.");
      }));
      node.append(path,actions);
      if(r.usable===false)node.append(element("span","This location is unavailable for writing. Export will ask you to choose a folder."));
      if(r.fields?.Tool==="Batch Edit")node.append(element("small","Each batch gets a dated folder inside this location."));
    }
    if(r.missing?.length)node.append(element("span","Set "+r.missing.join(", ")+" in recording details or choose an export folder."));
    if(r.checks?.length){
      const details=element("details");details.open=!!detailsOpen;details.append(element("summary","Why this destination?"));
      for(const row of r.checks){
        details.append(element("strong",row.rule+" · "+(row.matched?"matched":"skipped")));
        for(const c of row.conditions){
          const condition=c.field+" "+c.op+(c.op==="has a value"?"":" “"+c.value+"”");
          details.append(element("small",(c.matched?"✓ ":"× ")+condition+" · Actual: "+(c.actual||"(empty)")));
        }
      }
      if(r.fields?.["Recording date"])details.append(element("small","Recording date · "+r.fields["Recording date"]));
      node.append(details);
    }
  }
  async function open(ctx=getContext()){
    const initial=await request("preview",ctx),cfg=structuredClone(initial.config);
    const dialog=element("dialog");dialog.className="pt-export-settings";dialog.setAttribute("aria-label","Export Settings");
    const header=element("header");header.append(element("h2","Export Settings"),button("Close",()=>dialog.close()));
    const status=element("div");status.setAttribute("role","status");
    const form=element("div"),foot=element("footer");let revision=0,timer;const sample={source:"",mode:"Shorts",plan:""};
    async function test(){
      const n=++revision;
      try{const r=await request("test",ctx,{config:cfg,sample:sample.source.trim()?sample:undefined});
        if(dialog.open&&n===revision)report(status,r);
      }catch(e){if(n===revision)status.textContent=e.message;}
    }
    function pending(){revision++;clearTimeout(timer);timer=setTimeout(test,200);}
    function change(fn){fn();draw();pending();}
    function folderField(owner,field,title){
      const row=element("div");row.className="pt-path-row";
      const box=input(owner[field],v=>{owner[field]=v;pending();},"Choose folder…");
      row.append(label(title,box),button("Browse…",async()=>{const r=await request("browse",ctx,{start:box.value});
        if(r.picked){owner[field]=box.value=r.picked;pending();}}));return row;
    }
    function draw(){
      form.replaceChildren();
      const modes=element("fieldset");modes.append(element("legend","Default for "+initial.fields.Tool));
      for(const [value,name] of [["manual","Use export location"],["auto","Use automation"]]){
        const radio=element("input");radio.type="radio";radio.name="export-mode";radio.checked=cfg.mode===value;
        radio.onchange=()=>change(()=>cfg.mode=value);const l=element("label");l.append(radio,document.createTextNode(name));modes.append(l);
      }form.append(modes);
      if(cfg.mode==="manual"){
        form.append(element("p",cfg.folder||"Choose a folder here or when you export."),button("Export folder location",async()=>{
          const r=await request("choose",ctx);if(r.picked){cfg.folder=r.picked;draw();pending();await refresh();}
        }));return;
      }
      form.append(element("p","Rules run from top to bottom. The first match chooses the output folder."),
        label("Date format",select(initial.formats,cfg.format,v=>{cfg.format=v;pending();})));
      if(!initial.fields["Video name"]){
        const preview=element("fieldset");
        preview.append(element("legend","Try a recording"),label("Video path",input(sample.source,v=>{sample.source=v;pending();},"Paste a video path")),
          label("Output type",select(["Shorts","Clips"],sample.mode,v=>{sample.mode=v;pending();})),
          label("Plan filename",input(sample.plan,v=>{sample.plan=v;pending();},"Optional")));
        form.append(preview);
      }
      cfg.rules.forEach((r,i)=>{
        const card=element("fieldset"),legend=element("legend","Rule "+(i+1));card.append(legend,label("Name",input(r.name,v=>{r.name=v;pending();})));
        r.conditions.forEach((c,j)=>{
          const row=element("div");row.className="pt-condition";row.append(element("span",j?"And":"If"),
            select(initial.variables,c.field,v=>{c.field=v;pending();}),select(initial.operators,c.op,v=>change(()=>c.op=v)));
          if(c.op!=="has a value")row.append(input(c.value,v=>{c.value=v;pending();},"Value"));
          if(r.conditions.length>1)row.append(button("Remove condition",()=>change(()=>r.conditions.splice(j,1))));
          card.append(row);
        });
        card.append(button("+ Condition",()=>change(()=>r.conditions.push({field:"Output type",op:"equals",value:"Shorts"}))),folderField(r,"root","Save in"));
        const pattern=input(r.sub,v=>{r.sub=v;pending();},"Optional");
        const chips=select(["Insert variable…",...initial.variables],"Insert variable…",v=>{
          if(initial.variables.includes(v)){pattern.setRangeText("["+v+"]",pattern.selectionStart,pattern.selectionEnd,"end");r.sub=pattern.value;chips.selectedIndex=0;pending();pattern.focus();}
        });
        card.append(label("Subfolder",pattern),chips);
        const actions=element("div");actions.className="pt-condition";
        const move=delta=>change(()=>{const row=cfg.rules.splice(i,1)[0];cfg.rules.splice(i+delta,0,row);});
        if(i)actions.append(button("Move up",()=>move(-1)));
        if(i<cfg.rules.length-1)actions.append(button("Move down",()=>move(1)));
        actions.append(button("Remove rule",()=>change(()=>cfg.rules.splice(i,1))));card.append(actions);form.append(card);
      });
      form.append(button("+ Rule",()=>change(()=>cfg.rules.push({name:"New rule",conditions:[{field:"Source folder",op:"contains",value:""}],root:"",sub:""}))),
        folderField(cfg,"otherwise","Otherwise save in (empty asks at export)"));
      if(initial.fields["Video name"]){
        const meta=element("details");meta.append(element("summary","Values for this recording"));
        for(const f of initial.variables)meta.append(element("small",f+" · "+(initial.fields[f]||"Unavailable")));
        const dt=input(initial.override.date||"",()=>{});dt.type="date";const pl=input(initial.override.platform||"",()=>{});
        meta.append(label("Recording date override",dt),label("Platform override",pl),button("Save recording details",async()=>{
          const r=await request("metadata",ctx,{date:dt.value,platform:pl.value});initial.fields=r.fields;initial.override=r.override;draw();pending();
        }));form.append(meta);
      }
    }
    foot.append(button("Cancel",()=>dialog.close()),button("Save as default",async()=>{
      await request("save",ctx,{config:cfg});overrides.clear();dialog.close();await refresh();
    }));
    dialog.append(header,form,status,foot);document.body.append(dialog);dialog.addEventListener("close",()=>{clearTimeout(timer);dialog.remove();},{once:true});
    dialog.addEventListener("keydown",e=>e.stopPropagation());draw();dialog.showModal();await test();
  }
  function mount(node,ctx){
    if(ctx)bind(ctx);
    node.replaceChildren(button("Export folder location",()=>choose()),button("Export Settings",()=>open()));
    const path=element("small");path.dataset.exportPath="";path.style.cssText="display:block;overflow-wrap:anywhere";node.append(path);refresh();
  }
  window.addEventListener("focus",refresh);
  return {open,choose,preview,report,destination,mount,bind,refresh,current:()=>getContext()};
})();
