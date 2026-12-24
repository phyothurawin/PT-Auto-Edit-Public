const WebRecorder = (() => {
  const root=document.querySelector("#web-recorder");
  const field=k=>root.querySelector("[data-"+k+"]");
  let id="", owner="", active=false, recording=false, scrolling=false, take=null, poll=0, busy=false, revision=-1, lastAddress="";
  let personal=false, epoch=0;
  const current=()=>JSON.stringify([OUT,CUR]);
  const status=s=>field("status").textContent=s;
  async function request(action,data={}){
    const res=await fetch("/api/web-recorder",{method:"POST",headers:{"Content-Type":"application/json"},
      body:JSON.stringify({action,id,...data})});
    const json=await res.json();
    if(!res.ok || json.error)throw Error(json.error || "Recorder unavailable.");
    return json;
  }
  function toggle(activeTab){
    document.querySelector("#C").classList.toggle("recorder-open",activeTab);
    root.hidden=!activeTab;
    document.querySelector("#show-preview").setAttribute("aria-pressed",String(!activeTab));
    document.querySelector("#show-recorder").setAttribute("aria-pressed",String(activeTab));
  }
  function controls(){
    field("builtin").disabled=field("personal").disabled=recording||busy;
    field("builtin").setAttribute("aria-pressed",String(!personal));
    field("personal").setAttribute("aria-pressed",String(personal));
    field("launch").hidden=field("tabhelp").hidden=!personal;
    for(const k of ["scroll","dir","install"])field(k).hidden=personal;
    field("speed").closest("label").hidden=personal;
    field("address").querySelector("button").hidden=personal;
    field("mode").disabled=busy||recording;
    field("launch").textContent=field("mode").value==="mobile"?"Open mobile window ↗":"Open desktop tab ↗";
    field("address").querySelector("button").disabled=busy||recording;
    field("record").disabled=busy||(!personal&&!id)||!!take;
    field("record").textContent=recording?"■ Stop and save":personal?(TabRecorder.hasTake()?"Retry save":"● Record tab"):"● Record";
    field("record").classList.toggle("recording",recording);
    field("scroll").disabled=busy||!id||!!take;
    field("scroll").setAttribute("aria-pressed",String(scrolling));
    field("choose").disabled=recording||busy;
    field("add").disabled=busy;field("retake").disabled=busy;
  }
  async function action(job){
    if(busy)return;
    busy=true;controls();
    try{await job();}catch(e){status(e.message);}
    finally{busy=false;controls();}
  }
  function showOptions(on){
    field("options").hidden=!on;field("settings").setAttribute("aria-expanded",String(on));
  }
  function showTake(result){
    take=result;
    field("result").hidden=!take;field("take").hidden=!take;field("page").hidden=personal||!!take||!id;
    field("empty").hidden=!!take||!!id;
    field("empty").textContent=personal?"Choose the website tab when prompted.":"Open the website you want to film.";
    if(take){
      field("take").src="/api/web-recorder-take?id="+encodeURIComponent(take.take);
      const dst=field("target");
      dst.replaceChildren(new Option("Add at playhead · Canvas","canvas"),new Option("Add at playhead · Screen","screen"));
      for(const r of (dec(CUR).footage||[]).filter(r=>!r.aiCard)){
        dst.add(new Option("Replace "+r.name+" · "+(r.target==="screen"?"Screen":"Canvas"),r.id));
      }
    }else{
      field("take").pause();field("take").removeAttribute("src");field("take").load();
    }
    controls();
  }
  async function frames(ticket){
    if(ticket!==poll||!active||!id||take||personal)return;
    try{
      const f=await request("frame",{revision});
      if(ticket!==poll)return;
      revision=f.revision;
      if(f.image){field("page").src="data:image/jpeg;base64,"+f.image;field("page").hidden=false;field("empty").hidden=true;}
      if(f.url && f.url!==lastAddress){
        if(field("url").value===lastAddress && document.activeElement!==field("url"))field("url").value=f.url;
        lastAddress=f.url;
      }
      const t=Math.floor(f.seconds);field("time").textContent=String(Math.floor(t/60)).padStart(2,"0")+":"+String(t%60).padStart(2,"0");
    }catch(e){if(ticket===poll){status(e.message);id="";recording=scrolling=false;controls();}return;}
    if(ticket===poll)setTimeout(()=>frames(ticket),140);
  }
  async function open(url){
    if(!D||!CUR)return;
    if(url)field("url").value=url;
    if(!active){V().pause();active=true;owner=current();toggle(true);
      field("mode").value=D.p.mode==="vertical"?"mobile":"desktop";
      try{const cfg=await request("settings");field("folder").textContent=cfg.folder;
        if(!cfg.installed&&!personal){status("Set up the built-in recorder in Settings, or choose My browser tab.");}}
      catch(e){status(e.message);}
    }
    updateLaunch();field("url").focus();controls();
  }
  async function close(force=false){
    if(!active)return;
    if(!force&&(recording||busy)){status("Finish the current operation before returning to the clip.");return;}
    epoch++;TabRecorder.clear();const session=id;active=false;id="";poll++;recording=scrolling=false;
    showTake(null);toggle(false);status("");
    if(session)try{await request("close",{id:session});}catch{}
  }
  async function go(){
    const u=field("url").value.trim();if(!u)return field("url").focus();
    status("Opening website…");
    const mode=field("mode").value, token=owner;
    const result=await request("go",{url:u,mode});
    if(!active||owner!==token){await request("close",{id:result.id});return;}
    revision=-1;id=result.id;lastAddress=result.url;field("url").value=result.url;showTake(null);
    status("Click inside the page to interact. If verification blocks this view, choose My browser tab.");frames(++poll);
  }
  function updateLaunch(){
    const raw=field("url").value.trim(),link=field("launch");link.removeAttribute("href");
    try{
      if(!raw)return;
      const u=new URL(/^[a-z][a-z0-9+.-]*:/i.test(raw)?raw:"https://"+raw);
      if(["https:","http:"].includes(u.protocol)&&u.hostname&&!u.username&&!u.password)link.href=u.href;
    }catch{}
  }
  field("url").oninput=updateLaunch;
  field("launch").onclick=e=>{
    const url=e.currentTarget.href;
    if(!e.currentTarget.hasAttribute("href")){e.preventDefault();status("Enter a website address first.");field("url").focus();return;}
    if(field("mode").value!=="mobile")return;
    e.preventDefault();
    if(recording||busy)return;
    // Size the new, same-profile window before any website scripts choose their layout.
    const height=Math.min(720,Math.max(240,screen.availHeight-112));
    const width=Math.min(screen.availWidth-24,405,Math.max(360,Math.round(height*9/16)));
    const win=window.open("about:blank","_blank",`popup=yes,width=${width},height=${height}`);
    if(!win){status("Allow pop-ups for Clip Tool, then click Open mobile window again.");return;}
    win.opener=null;
    win.location.replace(url);
    status("Return here and choose Record tab. Select the portrait website in the share dialog.");
  };
  async function switchBrowser(usePersonal){
    if(personal===usePersonal)return;
    const old=id;id="";poll++;epoch++;TabRecorder.clear();personal=usePersonal;scrolling=false;
    showTake(null);field("time").textContent="00:00";updateLaunch();
    status(personal?"You can also record a tab you already have open.":"Open the website you want to film.");
    if(old)await request("close",{id:old});
  }
  field("builtin").onclick=()=>action(()=>switchBrowser(false));
  field("personal").onclick=()=>action(()=>switchBrowser(true));
  field("address").onsubmit=e=>{e.preventDefault();if(personal)field("launch").click();else action(go);};
  field("mode").onchange=()=>{controls();if(id&&!personal)action(go);};
  field("settings").onclick=()=>showOptions(field("options").hidden);
  field("choose").onclick=()=>action(async()=>{field("folder").textContent=(await request("folder")).folder;});
  field("install").onclick=()=>action(async()=>{status("Setting up the local recorder…");await request("setup");status("Recorder ready. Open a website.");});
  field("full").onclick=async()=>{try{if(document.fullscreenElement===root)await document.exitFullscreen();else await root.requestFullscreen();}catch(e){status(e.message);}};
  async function saveShared(token){
    status("Saving browser recording…");
    try{const result=await TabRecorder.save();if(active&&token===epoch){showTake(result);status("Saved to "+result.file);}}
    catch(e){if(active&&token===epoch)status(e.message+" Click Retry save.");}
  }
  field("record").onclick=()=>action(async()=>{
    if(personal){
      const token=epoch;
      if(recording){TabRecorder.stop();return;}
      if(TabRecorder.hasTake()){await saveShared(token);return;}
      await TabRecorder.start(async message=>{
        if(!active||token!==epoch)return;
        recording=false;busy=true;controls();
        try{if(message)status(message);else await saveShared(token);}
        finally{busy=false;controls();}
      },seconds=>{const t=Math.floor(seconds);field("time").textContent=[Math.floor(t/60),t%60].map(n=>String(n).padStart(2,"0")).join(":");});
      if(!active||token!==epoch){TabRecorder.clear();return;}
      recording=true;status("Recording the shared tab. Scroll there, then return here to stop.");return;
    }
    if(recording){status("Saving recording…");let result;
      try{result=await request("stop");}finally{recording=scrolling=false;}poll++;
      showTake(result);status("Saved to "+result.file);}
    else{await request("start");recording=true;status("Recording the website.");}
  });
  field("retake").onclick=()=>action(async()=>{showTake(null);if(id)frames(++poll);else if(!personal)await go();field("time").textContent="00:00";status("Ready for another take.");});
  field("add").onclick=()=>action(async()=>{
    if(current()!==owner)throw Error("Reopen Web Recorder on the destination clip.");
    const dest=field("target").value;
    const attached=["canvas","screen"].includes(dest)?await Footage.add(dest,take.file):await Footage.replaceSelected(dest,take.file);
    if(attached){if(document.fullscreenElement===root)await document.exitFullscreen();await close(true);}
    else status("The recording is saved. Choose a destination or place the playhead inside a locked Screen view.");
  });
  async function auto(on){
    const speed=Math.round(Number(field("speed").value)||120)*Number(field("dir").value);
    await request("auto",{speed:on?speed:0});scrolling=on;controls();
  }
  field("scroll").onclick=()=>action(()=>auto(!scrolling));
  for(const k of ["dir","speed"])field(k).onchange=()=>{if(scrolling)action(()=>auto(true));};
  const img=field("page");
  function input(kind,data){if(id&&!take)request(kind,data).catch(e=>status(e.message));}
  function point(e){const b=img.getBoundingClientRect();return {x:(e.clientX-b.left)/b.width,y:(e.clientY-b.top)/b.height};}
  img.onclick=e=>{img.focus();input("click",point(e));};
  img.onwheel=e=>{e.preventDefault();input("wheel",{...point(e),delta:e.deltaY*(e.deltaMode===1?16:1)});};
  img.onpaste=e=>{e.preventDefault();input("text",{text:e.clipboardData.getData("text")});};
  root.addEventListener("keydown",e=>{
    if(!active||!root.contains(e.target))return;
    if(e.target===img&&!e.ctrlKey&&!e.metaKey&&!e.altKey){e.preventDefault();e.stopImmediatePropagation();input("key",{key:e.key});}
    else e.stopPropagation();
  });
  document.querySelector("#show-recorder").onclick=()=>open();
  document.querySelector("#show-preview").onclick=()=>close();
  const observer=new MutationObserver(()=>{if(active&&(current()!==owner||document.querySelector("#C").classList.contains("setup")))close(true);});
  observer.observe(document.querySelector("#C"),{attributes:true,attributeFilter:["class"]});
  observer.observe(document.querySelector("#head"),{childList:true});
  window.addEventListener("pagehide",()=>{TabRecorder.clear();if(id)navigator.sendBeacon("/api/web-recorder",JSON.stringify({action:"close",id}));});
  return {open};
})();
