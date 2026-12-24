(() => {
  const $=id=>document.getElementById(id), route="/api/ed/auto/", agentRoute="/api/ed/storyboard/";
  let id=new URLSearchParams(location.search).get("id"), timer, hook="story", picked=false, prefs={}, busy=false, version=0;
  const msg=s=>{$("message").textContent=s||"";};
  async function api(action,body,prefix=route){
    const r=await fetch(prefix+action,body===undefined?{}:{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
    const d=await r.json();if(!r.ok)throw Error(d.error||"Request failed.");return d;
  }
  const useHook=k=>{hook=k;document.querySelectorAll("[data-hook]").forEach(el=>el.setAttribute("aria-pressed",el.dataset.hook===k));};
  const config=()=>({direct:$("direct").checked,autoCards:$("autoCards").checked,director:$("director").value,hook,opening:$("opening").checked,inserts:$("inserts").checked,hold:Number($("hold").value),animation:$("animation").value,trim:$("trim").checked,grade:$("grade").checked,level:$("level").checked});
  const setConfig=c=>{$("direct").checked=c.direct??true;$("autoCards").checked=!!c.autoCards;$("director").value=c.director||"glm";useHook(c.hook);$("animation").value=c.animation;for(const k of ["trim","grade","level","opening","inserts"])$(k).checked=c[k]??["trim","opening","inserts"].includes(k);$("hold").value=c.hold??3.6;picked=true;};
  function showPrefs(data){
    prefs=data;$("folderValue").textContent=data.folder||"Using the existing B-roll library";
    $("recipes").replaceChildren(new Option("Saved recipes",""),...Object.keys(data.recipes||{}).map(k=>new Option(k,k)));
  }
  function result(d){
    AutoTimeline.open(id,d).catch(e=>msg(e.message));
    $("summary").textContent=d.title+" · "+d.seconds.toFixed(1)+" s · "+d.cuts+" kept section"+(d.cuts===1?"":"s")+
        (d.director?" · "+d.director:"")+(d.fallback?" · Timed text used because the animation renderer is unavailable.":"");
    const div=$("review");div.replaceChildren();
    if(d.review.length){
      const h=document.createElement("h3");h.textContent="Needs review ("+d.review.length+")";div.append(h);
      for(const issue of d.review){const a=document.createElement("button");a.className="issue";a.style.display="block";
        a.onclick=()=>AutoTimeline.seek(issue.at);a.textContent=issue.at.toFixed(1)+" s · "+issue.reason;div.append(a);
        if(issue.words?.length){const b=document.createElement("button");b.textContent="Choose footage";b.onclick=run(async()=>{
          b.disabled=true;try{result(await api("footage",{id,...config(),word:issue.words[0]}));}finally{b.disabled=false;}
        });div.append(b);}
      }
    }
  }
  let recordingDuration=0;
  function showCards(items){
    const list=$("sessionCards");list.replaceChildren();
    for(const card of items){const b=document.createElement("button");b.textContent=card.name;b.onclick=()=>designCard(card);list.append(b);}
  }
  function designCard(item){
    const session=id,v=document.createElement("video");
    v.preload="auto";v.muted=true;v.src=route+"source?"+new URLSearchParams({id});
    if(item)v.currentTime=item.start;
    const d=AIStudio.compose({context:{session},item,video:v,now:()=>item?.start||0,size:[9,16],max:recordingDuration,
      apply:async result=>{if(id!==session)throw Error("Reopen the original session.");showCards((await api("cards",{id,cardId:item?.id,result})).cards);},
      remove:async()=>showCards((await api("cards",{id,cardId:item.id,remove:true})).cards)
    });
    d.then(dialog=>dialog?.addEventListener("close",()=>{v.removeAttribute("src");v.load();},{once:true}));
  }
  $("designCard").onclick=()=>designCard();$("cardKey").onclick=()=>AIStudio.settings("card");$("aiFallback").onclick=()=>AIStudio.settings();
  async function poll(){
    clearTimeout(timer);const curr=version;
    try{
      const d=await api("status?"+new URLSearchParams({id}));if(curr!==version)return;
      recordingDuration=d.duration;showCards(d.cards||[]);$("selected").hidden=false;$("drop").hidden=true;$("source").textContent=d.file+" · "+d.duration.toFixed(1)+" s";
      const done=d.job.state==="done",error=d.job.state==="error";
      $("working").hidden=done;$("progress").value=d.job.pct||0;$("progress").hidden=error;
      $("step").textContent=error?d.job.error:d.job.step||"Preparing…";$("recovery").hidden=!error;
      $("styles").hidden=!done;
      if(done){if(!picked)useHook(d.recommended);$("recommend").textContent=(d.recommended==="split"?"Split-screen explainer":"Story hook")+" recommended. "+d.reason+" "+d.words+" timed words.";if(d.last)result(d.last);}
      else if(!error)timer=setTimeout(poll,800);
    }catch(e){if(curr===version){msg(e.message);$("recovery").hidden=false;}}
  }
  function start(d){if(!d.id)return;id=d.id;version++;picked=false;history.replaceState(null,"",location.pathname+"?"+new URLSearchParams({id}));return poll();}
  async function fileUpload(file){
    if(!file)return;
    $("drop").hidden=true;$("working").hidden=false;$("step").textContent="Importing "+file.name;$("progress").removeAttribute("value");
    const reply=await new Promise((resolve,reject)=>{
      const xhr=new XMLHttpRequest();xhr.open("POST",route+"upload?"+new URLSearchParams({name:file.name}));
      xhr.upload.onprogress=e=>{if(e.lengthComputable)$("progress").value=100*e.loaded/e.total;};
      xhr.onerror=()=>reject(Error("The video upload was interrupted."));
      xhr.onload=()=>{try{const r=JSON.parse(xhr.responseText);if(xhr.status!==200)throw Error(r.error||"Import failed.");resolve(r);}catch(e){reject(e);}};xhr.send(file);
    }).catch(e=>{$("drop").hidden=false;$("working").hidden=true;throw e;});await start(reply);
  }
  const run=fn=>async(...args)=>{try{msg("");await fn(...args);}catch(e){msg(e.message);}};
  $("pick").onclick=run(async()=>{try{await start(await api("pick",{}));}catch{$("video").click();}});
  $("video").onchange=run(e=>fileUpload(e.target.files[0]));
  $("drop").ondragover=e=>{e.preventDefault();$("drop").classList.add("over");};
  $("drop").ondragleave=()=>$("drop").classList.remove("over");
  $("drop").ondrop=run(e=>{e.preventDefault();$("drop").classList.remove("over");return fileUpload(e.dataTransfer.files[0]);});
  $("change").onclick=()=>location.assign(location.pathname);
  $("retry").onclick=run(async()=>{await api("retry",{id});await poll();});
  $("importWords").onclick=()=>$("words").click();$("words").onchange=run(async e=>{const f=e.target.files[0];if(f){const words=JSON.parse(await f.text());await api("words",{id,words});await poll();}});
  document.querySelectorAll("[data-hook]").forEach(b=>b.onclick=()=>{picked=true;useHook(b.dataset.hook);});
  $("folder").onclick=run(async()=>showPrefs(await api("folder",{})));
  $("saveRecipe").onclick=run(async()=>{showPrefs(await api("recipe",{...config(),name:$("recipeName").value}));msg("Recipe saved.");});
  $("recipes").onchange=e=>{if(e.target.value)setConfig(prefs.recipes[e.target.value]);};
  $("build").onclick=run(async()=>{if(busy)return;busy=true;$("buildProgress").hidden=false;$("build").disabled=true;$("build").textContent="Building timeline…";
    try{result(await api("build",{id,...config()}));$("result").scrollIntoView({block:"nearest"});}finally{busy=false;$("buildProgress").hidden=true;$("build").disabled=false;$("build").textContent="Create editable timeline";}});
  $("suggest").onclick=run(async()=>{const b=$("suggest");b.disabled=true;b.textContent="Checking with director…";
    try{const r=await api("director",{id,mode:$("director").value});useHook(r.hook);picked=true;$("animation").value=r.animation;msg(r.reason+(r.model?" · "+r.model:""));}finally{b.disabled=false;b.textContent="Suggest a hook";}});
  const conn=()=>({base:$("base").value.trim(),protocol:$("protocol").value,model:$("model").value.trim(),key:$("key").value});
  $("models").onclick=run(async()=>{const r=await api("models",conn(),agentRoute);$("modelList").replaceChildren(...r.models.map(n=>new Option(n,n)));$("modelList").hidden=!r.models.length;if(r.models.length){$("model").value=r.models[0];$("modelList").focus();}msg(r.models.length+" models loaded.");});
  $("modelList").onchange=e=>$("model").value=e.target.value;
  $("saveKey").onclick=run(async()=>{const b=conn();await api("keys",{...b,provider:"agent",value:b.key||undefined},agentRoute);$("key").value="";msg("Connection saved.");});
  $("connect").onclick=run(async()=>{msg("Testing connection…");const r=await api("test-key",{...conn(),provider:$("director").value==="codex"?"codex":"agent"},agentRoute);msg(r.message);});
  api("keys",{},agentRoute).then(r=>{const c=r.connection||r.agent||{};$("base").value=c.base||"";$("model").value=c.model||"";$("protocol").value=c.protocol||"openai";}).catch(()=>{});
  api("prefs").then(showPrefs).catch(e=>msg(e.message));if(id)poll();
})();
