// Shared project-bound graphic composer. Provider output is rendered to media on the server.
const AIStudio=(()=>{
  const editHost=location.pathname==="/editor" || location.pathname.startsWith("/api/ed/") || location.pathname.startsWith("/auto-edit");
  const route=()=>document.body.dataset.aiHost==="edit" || editHost ? "/api/ed/ai-studio" : "/api/ai-studio";
  const media=(ctx,file)=>route().replace("ai-studio","ai-card-media")+"?"+new URLSearchParams({...ctx,key:file.split(/[\\/]/).pop().split(".")[0]});
  async function request(body){
    const r=await fetch(route(),{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
    const j=await r.json();if(!r.ok||j.error)throw Error(j.error||"Request failed.");return j;
  }
  function dialog(name){
    const d=document.createElement("dialog");d.className="ptai-dialog";d.setAttribute("aria-label",name);
    d.innerHTML='<header><strong></strong><button type="button" aria-label="Close">×</button></header><main></main><footer></footer>';
    d.querySelector("strong").textContent=name;d.querySelector("button").onclick=()=>d.close();
    d.onclose=()=>{for(const v of d.querySelectorAll("video")){v.pause();v.removeAttribute("src");v.load();}d.remove();};
    document.body.append(d);d.showModal();return d;
  }
  const names={main:"Main AI connection",card:"Graphic Design connection",flashx:"GLM-4.7-FlashX",qwen:"Qwen3.5-Flash",luna:"GPT-6 Luna"};
  async function settings(initial="main",onClose){
    const d=dialog("AI settings"),body=d.querySelector("main"),foot=d.querySelector("footer");
    if(onClose)d.addEventListener("close",onClose,{once:true});
    body.innerHTML='<div class="ptai-profile"><label>Connection<select data-slot></select></label><label class="tick"><input type="checkbox" data-own> Use a separate API key for Graphic Design</label><label class="tick"><input type="checkbox" data-enable> Enable this Auto Edit fallback</label><label>Base URL<input type="url" data-base></label><label>API format<select data-protocol><option value="openai">OpenAI-compatible chat</option><option value="responses">OpenAI Responses</option><option value="anthropic">Anthropic Messages</option></select></label><label>Model ID<input data-model></label><label>Replace API key<input data-key type="password" autocomplete="new-password"></label><p data-info></p><small data-keyfile></small><p class="status" role="status"></p></div>';
    foot.innerHTML='<button data-glm>Use Z.AI Flash settings</button><button data-test>Test connection</button><button class="primary" data-save>Save settings</button>';
    const el=k=>d.querySelector("[data-"+k+"]"),msg=s=>d.querySelector(".status").textContent=s;
    for(const [k,v] of Object.entries(names))el("slot").append(new Option(v,k));
    el("slot").value=initial;
    let state;
    const show=()=>{
      const n=el("slot").value;el("own").checked=state.own;
      const v=n==="card"&&!state.own?state.profiles.main:state.profiles[n];el("keyfile").textContent="Key file · "+state.keyFile;
      for(const k of ["model","base","protocol"])el(k).value=v[k];
      el("key").value="";el("key").placeholder=v.configured?"Key saved · leave blank to keep":"Enter provider key";
      el("own").checked=state.own;el("enable").checked=!!v.enabled;
      el("own").parentElement.hidden=n!=="card";el("enable").parentElement.hidden=["main","card"].includes(n);
      el("glm").hidden=n!=="main" && n!=="card";
      el("info").textContent=n==="main"?"Shared with the graphic prompt writer, cut review and Auto Edit.":n==="card"?"Leave the separate key option off to reuse Main AI.":"Fallback order: FlashX → Qwen → Luna. Enabled models may incur provider charges.";
    };
    function effectiveFields(){
      const shared=el("slot").value==="card"&&!el("own").checked;
      for(const k of ["base","model","protocol","key","glm"])el(k).disabled=shared;
    }
    el("own").onchange=()=>{
      const v=state.profiles[el("own").checked?"card":"main"];
      for(const k of ["base","model","protocol"])el(k).value=v[k];
      el("key").value="";el("key").placeholder=v.configured?"Saved key":"Enter provider key";effectiveFields();
    };
    const busy=value=>{for(const e of d.querySelectorAll("input,select,footer button"))e.disabled=value;if(!value)effectiveFields();};
    async function act(action){
      busy(true);msg(action==="test"?"Testing connection…":"Saving…");
      try{
        const b={action,slot:el("slot").value,enabled:el("enable").checked};
        for(const k of ["model","protocol","base","key"])b[k]=el(k).value;
        if(action==="test" && b.slot==="card" && !el("own").checked){
          const r=await request({action,slot:"main",...state.profiles.main});msg(r.message);return;
        }
        if(action==="save" && b.slot==="card" && !el("own").checked){
          state=await request({action:"preferences",own:false});
        }else{
          const r=await request(b);
          if(action==="test"){msg(r.message);return;}
          state=b.slot==="card"?await request({action:"preferences",own:true}):r;
        }
        show();msg("Settings saved.");
      }catch(e){msg(e.message);}finally{busy(false);}
    }
    el("glm").onclick=()=>{el("model").value="glm-4.7-flash";el("base").value="https://api.z.ai/api/paas/v4";el("protocol").value="openai";};
    el("test").onclick=()=>act("test");el("save").onclick=()=>act("save");el("slot").onchange=()=>{show();effectiveFields();msg("");};
    busy(true);
    try{state=await request({action:"status"});show();busy(false);}catch(e){msg(e.message);}
  }
  async function writerSettings(){
    const d=dialog("Prompt writer settings"),body=d.querySelector("main"),foot=d.querySelector("footer");
    body.innerHTML='<label>Generate graphic prompts with<select data-provider><option value="api">Main AI API</option><option value="codex">Codex CLI</option><option value="opencode">OpenCode</option><option value="local">Local AI · llama.cpp</option></select></label><div data-api><button data-main>Configure main API</button></div><div data-local hidden><label>Local GGUF file<input data-gguf></label><label class="tick"><input type="checkbox" data-cpu> Reserve GPU for video editing</label></div><button data-rules>Prompt writer instructions</button><p role="status"></p>';
    foot.innerHTML='<button data-test>Test prompt writer</button><button class="primary" data-save>Save prompt writer</button>';
    const el=k=>d.querySelector("[data-"+k+"]"),status=d.querySelector("[role=status]");
    const update=()=>{el("api").hidden=el("provider").value!=="api";el("local").hidden=el("provider").value!=="local";};
    const busy=v=>{for(const b of d.querySelectorAll("main button,footer button,input,select"))b.disabled=v;};
    el("main").onclick=()=>settings("main");el("rules").onclick=()=>instructions("brief");el("provider").onchange=update;
    async function act(test){
      const writer={provider:el("provider").value,gguf:el("gguf").value.trim(),reserve_gpu:el("cpu").checked};
      busy(true);status.textContent=test?"Testing the prompt writer…":"Saving…";
      try{
        if(test){const result=await request({action:"test-writer",...writer});status.textContent=result.message;}
        else{await request({action:"preferences",writer});d.close();}
      }catch(e){status.textContent=e.message;}finally{busy(false);}
    }
    el("test").onclick=()=>act(true);el("save").onclick=()=>act(false);busy(true);
    try{
      const {writer}=await request({action:"status"});el("provider").value=writer.provider;
      el("gguf").value=writer.gguf;el("cpu").checked=writer.reserve_gpu;update();busy(false);
    }catch(e){status.textContent=e.message;}
  }
  async function importIcon(file){
    const d=dialog("Add icon"),m=d.querySelector("main"),foot=d.querySelector("footer");
    m.innerHTML='<label>Icon name<input data-name maxlength="80"></label><label>What it represents<input data-meaning maxlength="300" placeholder="Product, task or concept"></label><p role="status"></p>';
    foot.innerHTML='<button class="primary">Save icon</button>';
    const name=m.querySelector("[data-name]"),meaning=m.querySelector("[data-meaning]"),status=m.querySelector("[role=status]");
    name.value=file.name.replace(/\.[^.]+$/,"").replace(/[_-]+/g," ");
    return new Promise(resolve=>{
      let saved=null;
      d.addEventListener("close",()=>resolve(saved),{once:true});
      foot.querySelector("button").onclick=async()=>{
        if(!name.value.trim()){status.textContent="Enter the icon name the AI should recognize.";return;}
        foot.querySelector("button").disabled=true;
        try{
          const encoded=await new Promise((ok,fail)=>{const r=new FileReader();r.onload=()=>ok(r.result.split(",")[1]);r.onerror=()=>fail(Error("Unable to read the image."));r.readAsDataURL(file);});
          saved=await request({action:"import-graphic-icon",name:name.value,meaning:meaning.value,data:encoded});
          d.close();
        }catch(e){status.textContent=e.message;foot.querySelector("button").disabled=false;}
      };
    });
  }
  async function instructions(task){
    const d=dialog("AI instructions"),main=d.querySelector("main"),foot=d.querySelector("footer");
    main.innerHTML='<p data-context></p><label>Editing instructions<textarea rows="10" maxlength="20000" spellcheck="true" disabled></textarea></label><details><summary>Required output</summary><p data-contract></p></details><p role="status" aria-live="polite">Loading instructions…</p>';
    foot.innerHTML='<button data-reset disabled>Restore original</button><button class="primary" data-save disabled>Save instructions</button>';
    const field=main.querySelector("textarea"),status=main.querySelector("[role=status]"),
      save=foot.querySelector("[data-save]"),reset=foot.querySelector("[data-reset]");
    d.addEventListener("keydown",e=>e.stopPropagation());
    try{
      const state=await request({action:"instructions",task});
      const name=state.name+" instructions";
      d.setAttribute("aria-label",name);d.querySelector("strong").textContent=name;
      main.querySelector("[data-context]").textContent=state.context;
      main.querySelector("[data-contract]").textContent=state.contract;
      field.value=state.text;field.disabled=false;reset.disabled=false;
      status.textContent="Saved instructions apply to future requests across projects on this computer.";
      field.oninput=()=>{save.disabled=!field.value.trim()||field.value.trim()===state.text;};
      reset.onclick=()=>{field.value=state.default;field.oninput();field.focus();};
      save.onclick=async()=>{
        field.disabled=save.disabled=reset.disabled=true;
        try{
          await request({action:"save-instructions",task,text:field.value,revision:state.revision});
          d.close();
        }catch(e){
          status.textContent=e.message;field.disabled=reset.disabled=false;field.oninput();
        }
      };
    }catch(e){status.textContent=e.message;}
  }
  function scrub(input,changed){
    input.addEventListener("pointerdown",e=>{
      if(e.button!==0)return;
      const x=e.clientX,initial=input.valueAsNumber||0;
      let moved=false;
      const move=ev=>{
        if(Math.abs(ev.clientX-x)<3&&!moved)return;
        moved=true;const val=initial+(ev.clientX-x)*Number(input.dataset.scrubStep||1)*(ev.shiftKey?.1:1);
        input.value=Number(Math.max(Number(input.min),Math.min(Number(input.max),val)).toFixed(3));
        changed();
      };
      const end=()=>{window.removeEventListener("pointermove",move);window.removeEventListener("pointerup",end);window.removeEventListener("pointercancel",end);};
      window.addEventListener("pointermove",move);window.addEventListener("pointerup",end);window.addEventListener("pointercancel",end);
    });
  }
  async function compose(opt){
    const d=dialog(opt.settings?"Motion Graphic":"Graphic Design"),m=d.querySelector("main"),footer=d.querySelector("footer");
    const $=s=>d.querySelector(s),v=opt.video, size=opt.size;
    const original=opt.item,recipe=original?.recipe||{},base={
      x:.5,y:.28,w:.86,h:.36,scale:1,zoom:1.10,captions:false,font:"Arial",artFont:"Default",captionX:.5,captionY:.85,captionScale:1,color:"#171717",shadow:1,...recipe.style};
    let spec=recipe.design,rendered=null,changedDesign=false,playhead=opt.now(),working=false;
    m.innerHTML='<div class="ptai-grid"><div><div class="ptai-monitor" aria-label="Draw illustration area"><canvas></canvas><div class="ptai-box"></div></div><p>Drag across the frame to place the card.</p><label>Timeline playhead<input data-play type="number" class="ptai-scrub" min="0" step=".05"></label><div class="ptai-actions"><button data-in>Mark start</button><button data-out>Mark end</button></div><div class="ptai-fields range"></div></div><div><label>Graphic font<select data-artfont></select></label><div class="ptai-icon-tools"><label>Icon<select data-icon></select></label><button data-import>Choose icon…</button><input data-icon-file type="file" accept="image/png,image/jpeg,image/webp" hidden></div><small data-icon-note></small><label>Design brief<textarea data-brief maxlength="1200" rows="3" placeholder="Describe what to draw and how the objects connect"></textarea></label><label>On-screen text<select data-text-mode><option value="labels">Short labels</option><option value="none">No labels</option><option value="exact">Written card · my exact words</option></select></label><label data-copy-field hidden>Exact words on the card<textarea data-copy maxlength="180" rows="2"></textarea></label><div class="ptai-actions"><button data-generate>Generate prompt</button><button data-writer>Prompt writer settings</button></div><label class="tick"><input type="checkbox" data-fresh> Request a new design</label><details open><summary>Placement and zoom</summary><div class="ptai-fields place"></div></details><details><summary>Card captions</summary><label class="tick"><input type="checkbox" data-captions> Show captions inside this card</label><label>Caption font<select data-font></select></label><div class="ptai-fields cap"></div><label>Caption color<input type="color" data-color></label></details><div class="ptai-actions"><button data-settings>Design AI settings</button><button data-direction>Graphic Design instructions</button></div></div></div><progress hidden></progress><p class="status" role="status"></p>';
    footer.innerHTML=(original && opt.remove?'<button data-remove>Remove card</button>':'')+'<button data-preview>Preview</button><button class="primary" data-apply>Apply to timeline</button>';
    const field=(slot,key,label,value,min,max,step)=>{
      const l=document.createElement("label");l.textContent=label;const i=document.createElement("input");
      i.dataset.scrubStep=step;Object.assign(i,{type:"number",min,max,step:"any",value:Number(value.toFixed(3)),className:"ptai-scrub"});i.dataset.field=key;l.append(i);$(slot).append(l);
    };
    const low=opt.min??0,high=opt.max;
    field(".range","start","Start (s)",original?.start??opt.start??Math.max(low,Math.min(playhead,high-.1)),low,high,.05);
    field(".range","end","End (s)",original?.end??opt.end??Math.min(high,Math.max(low,playhead)+3),low,high,.05);
    for(const [key,label,min,max] of [["x","Center X %",-200,300],["y","Center Y %",-200,300],["w","Width %",2.5,100],["h","Height %",2.5,100],["scale","Layer scale %",5,400],["zoom","End zoom %",100,300]])
      field(".place",key,label,base[key]*100,min,max,1);
    for(const [key,label,max] of [["captionX","Caption X %",100],["captionY","Caption Y %",100],["captionScale","Text scale %",500],["shadow","Shadow",12]])
      field(".cap",key,label,key==="shadow"?base[key]:base[key]*100,key==="captionScale"?15:0,max,key==="shadow"?.25:1);
    const input=k=>$('[data-field="'+k+'"]'),val=k=>input(k).valueAsNumber;
    const message=s=>$(".status").textContent=s;
    const monitor=$(".ptai-monitor"),box=$(".ptai-box"),cv=$("canvas"),play=$("[data-play]");
    monitor.style.aspectRatio=size[0]+"/"+size[1];
    monitor.style.maxWidth="min(100%, "+(46*size[0]/size[1])+"vh)";
    cv.width=400;cv.height=Math.max(1,Math.round(400*size[1]/size[0]));
    function frame(){
      const c=cv.getContext("2d");if(!v?.videoWidth)return;
      const k=Math.min(cv.width/v.videoWidth,cv.height/v.videoHeight);
      const w=v.videoWidth*k,h=v.videoHeight*k;c.clearRect(0,0,cv.width,cv.height);
      c.drawImage(v,(cv.width-w)/2,(cv.height-h)/2,w,h);
    }
    v?.pause();v?.addEventListener("seeked",frame);v?.addEventListener("loadeddata",frame);
    d.addEventListener("close",()=>{v?.removeEventListener("seeked",frame);v?.removeEventListener("loadeddata",frame);},{once:true});
    const layout=()=>{
      const w=val("w")*val("scale")/100,h=val("h")*val("scale")/100;
      Object.assign(box.style,{left:val("x")-w/2+"%",top:val("y")-h/2+"%",width:w+"%",height:h+"%"});
    };
    function dirty(){rendered=null;layout();}
    play.dataset.scrubStep=".05";Object.assign(play,{min:low,max:high,step:"any",value:Number(playhead.toFixed(3))});
    const seek=()=>{if(Number.isFinite(play.valueAsNumber)){playhead=Math.max(low,Math.min(high,play.valueAsNumber));if(v)v.currentTime=playhead;}};
    play.oninput=seek;scrub(play,seek);
    for(const [btn,key] of [["in","start"],["out","end"]])$("[data-"+btn+"]").onclick=()=>{input(key).value=playhead.toFixed(3);dirty();};
    function point(e){const r=monitor.getBoundingClientRect();return [Math.max(0,Math.min(100,(e.clientX-r.left)/r.width*100)),Math.max(0,Math.min(100,(e.clientY-r.top)/r.height*100))];}
    monitor.onpointerdown=e=>{
      const [x,y]=point(e);monitor.setPointerCapture(e.pointerId);
      monitor.onpointermove=ev=>{const [a,b]=point(ev);
        for(const [k,n] of Object.entries({x:(x+a)/2,y:(y+b)/2,w:Math.max(2.5,Math.abs(x-a)),h:Math.max(2.5,Math.abs(y-b)),scale:100}))input(k).value=n.toFixed(2);
        dirty();
      };
      monitor.onpointerup=monitor.onpointercancel=()=>monitor.onpointermove=null;
    };
    let assets={fonts:[],icons:[]};
    const preferredIcon=recipe.icon??(original?"none":"auto");
    function fonts(select,wanted){
      const names=Array.from(new Set([wanted,...assets.fonts])).filter(Boolean);
      select.replaceChildren(...names.map(n=>new Option(n,n)));select.value=wanted;
    }
    function icons(selected){
      const choices=[new Option("Auto · match narration","auto"),new Option("No icon","none"),
        ...assets.icons.map(i=>new Option(i.name,i.id))];
      if(!choices.some(i=>i.value===selected))choices.push(new Option("Previously selected icon (unavailable)",selected));
      $("[data-icon]").replaceChildren(...choices);$("[data-icon]").value=selected;
      iconNote();
    }
    function iconNote(){
      const id=$("[data-icon]").value,entry=assets.icons.find(i=>i.id===id);
      $("[data-icon-note]").textContent=entry?.meaning||(id==="auto"?"Matches an icon to the selected speech.":"");
    }
    fonts($("[data-artfont]"),base.artFont);fonts($("[data-font]"),base.font);icons(preferredIcon);
    request({action:"graphic-options"}).then(result=>{
      assets=result;fonts($("[data-artfont]"),$("[data-artfont]").value);fonts($("[data-font]"),$("[data-font]").value);
      icons($("[data-icon]").value);
    }).catch(e=>message(e.message));
    $("[data-icon]").onchange=()=>{iconNote();dirty();};
    $("[data-import]").onclick=()=>$("[data-icon-file]").click();
    $("[data-icon-file]").onchange=async e=>{
      const file=e.target.files[0];e.target.value="";if(!file)return;
      if(file.size>4*1024*1024){message("Choose an icon under 4 MB.");return;}
      try{
        const item=await importIcon(file);if(!item)return;
        assets=await request({action:"graphic-options"});icons(item.id);dirty();
      }catch(error){message(error.message);}
    };
    const mode=$("[data-text-mode]"),copy=$("[data-copy]");
    if(spec && !["illustration","literal"].includes(spec.layout))mode.add(new Option("Keep saved card","legacy"));
    mode.value=recipe.textMode || (spec && !["illustration","literal"].includes(spec.layout)?"legacy":"labels");
    copy.value=recipe.copy || "";
    const showCopy=()=>{$("[data-copy-field]").hidden=mode.value!=="exact";};
    mode.onchange=()=>{showCopy();dirty();};
    showCopy();
    $("[data-brief]").value=recipe.brief||"";$("[data-color]").value=base.color;$("[data-captions]").checked=base.captions;
    $("[data-fresh]").parentElement.hidden=!spec;
    m.oninput=e=>{if(e.target===play)return;if(e.target===$("[data-brief]")){if(mode.value==="legacy")mode.value="labels";changedDesign=true;$("[data-fresh]").checked=true;}dirty();};
    for(const i of m.querySelectorAll("[data-field]"))scrub(i,dirty);
    $("[data-settings]").onclick=opt.settings||(()=>settings("card"));
    $("[data-direction]").onclick=()=>instructions("graphic");
    function data(){
      const s={};for(const key of Object.keys(base))if(input(key))s[key]=val(key)/(key==="shadow"?1:100);
      Object.assign(s,{artFont:$("[data-artfont]").value,font:$("[data-font]").value,color:$("[data-color]").value,captions:$("[data-captions]").checked});
      return {...opt.context,action:"render",icon:$("[data-icon]").value,start:val("start"),end:val("end"),brief:$("[data-brief]").value,textMode:mode.value==="legacy" && $("[data-fresh]").checked?"labels":mode.value,copy:mode.value==="exact"?copy.value:"",style:s,
              design:$("[data-fresh]").checked||changedDesign?null:spec};
    }
    $("[data-writer]").hidden=!!opt.settings;
    if(opt.settings){
      $("[data-settings]").textContent="MCP connection";
      $("[data-direction]").textContent="Motion Graphic instructions";
    }
    $("[data-writer]").onclick=()=>writerSettings();
    $("[data-generate]").onclick=async()=>{
      if(working)return;
      if(!(val("end")>val("start"))){message("Set the end after the start.");return;}
      const payload={...data(),action:"generate-brief"};
      working=true;monitor.inert=true;
      const controls=[...d.querySelectorAll("input,textarea,button,select")];controls.forEach(c=>c.disabled=true);
      $("progress").hidden=false;message("Reading the transcript and writing a design brief…");
      try{
        const answer=await request(payload);$("[data-brief]").value=answer.brief;if(mode.value==="legacy")mode.value="labels";
        changedDesign=true;$("[data-fresh]").checked=true;dirty();
        message("Prompt from "+answer.provider+". Edit it or choose Preview to generate the design.");
      }catch(e){message(e.message);}finally{
        working=false;monitor.inert=false;$("progress").hidden=true;controls.forEach(c=>c.disabled=false);
      }
    };
    function showVideo(file){
      const el=document.createElement("video");el.muted=true;el.loop=true;el.playsInline=true;el.autoplay=true;el.src=media(opt.context,file);box.replaceChildren(el);
    }
    async function go(apply){
      if(working)return;
      if(!(val("end")>val("start"))){message("Set the end after the start.");return;}
      const invalid=[...d.querySelectorAll("input")].find(el=>!el.checkValidity());
      if(invalid){message(invalid.parentElement.textContent.trim()+": "+invalid.validationMessage);invalid.reportValidity();return;}
      working=true;const controls=d.querySelectorAll("input,textarea,button,select");controls.forEach(x=>x.disabled=true);monitor.inert=true;
      $("progress").hidden=false;message(rendered?"Adding card…":spec&&!$("[data-fresh]").checked?"Rendering your adjustments…":"Designing and rendering the selected passage…");
      try{
        if(!rendered){
          try{rendered=await request(data())}finally{opt.onRequest?.()}
          spec=rendered.recipe.design;mode.value=rendered.recipe.textMode;showCopy();
          if(mode.value!=="legacy")mode.querySelector('option[value="legacy"]')?.remove();
          changedDesign=false;$("[data-fresh]").checked=false;$("[data-fresh]").parentElement.hidden=false;
          showVideo(rendered.file);
        }
        if(apply){await opt.apply(rendered);d.close();}else message("Preview ready. Apply to add it to the timeline.");
      }catch(e){message(e.message);}finally{working=false;controls.forEach(x=>x.disabled=false);monitor.inert=false;$("progress").hidden=true;}
    }
    d.oncancel=e=>{if(working)e.preventDefault();};
    $("[data-preview]").onclick=()=>go(false);$("[data-apply]").onclick=()=>go(true);
    if($("[data-remove]"))$("[data-remove]").onclick=async()=>{try{await opt.remove();d.close();}catch(e){message(e.message);}};
    frame();layout();if(original?.file)showVideo(original.file);return d;
  }
  return {request,settings,compose,instructions,writerSettings};
})();
