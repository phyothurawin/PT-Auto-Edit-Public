// The picker is shared by Clip Tool and Livestream Review's connection settings.
const StockBroll = (() => {
  function open(onPick) {
    const dialog=document.createElement("dialog"), abort=new AbortController();
    dialog.className="stock-picker";
    dialog.setAttribute("aria-label",onPick?"Find stock B-roll":"Coverr connection");
    dialog.innerHTML=`<header><h2></h2><button type="button" data-close aria-label="Close stock footage">Close</button></header>
      <form data-search><label>Describe the shot<input name="query" type="search" required maxlength="120" placeholder="Hands packing a customer order"></label>
        <button class="go" type="submit">Search Coverr</button></form>
      <section class="stock-results" aria-label="Stock footage results"></section>
      <details><summary>Coverr connection</summary><form data-connect>
        <p data-key-state></p><label>API key<input type="password" name="key" maxlength="4096" autocomplete="off" spellcheck="false"></label>
        <button type="submit">Test &amp; save key</button></form></details>
      <p role="status"></p><footer><a href="https://coverr.co" target="_blank" rel="noreferrer">
        <img src="https://storage.googleapis.com/coverr-public/logos/logo-white.svg" alt="Coverr" width="64" height="20"> Stock footage by Coverr</a></footer>`;
    const q=s=>dialog.querySelector(s), search=q("[data-search]"), connect=q("[data-connect]"), results=q(".stock-results"), status=q("[role=status]");
    q("h2").textContent=onPick?"Find stock B-roll":"Coverr connection";
    search.hidden=!onPick;
    q("details").open=!onPick;
    function locked(busy) {
      dialog.setAttribute("aria-busy",String(busy));
      for(const el of dialog.querySelectorAll("button:not([data-close]),input"))el.disabled=busy;
    }
    async function api(action,data={}) {
      const res=await fetch("/api/stock-broll",{method:"POST",headers:{"Content-Type":"application/json"},signal:abort.signal,body:JSON.stringify({action,...data})});
      const value=await res.json();
      if(!res.ok)throw Error(value.error||"Coverr request failed.");
      return value;
    }
    async function run(fn) {
      if(dialog.getAttribute("aria-busy")==="true")return;
      locked(true);
      try{await fn();}catch(e){if(!abort.signal.aborted)status.textContent=e.message;}
      finally{if(dialog.open)locked(false);}
    }
    function state(data) {
      const missing=data.status==="No key configured";
      q("[data-key-state]").textContent=missing?"Enter the Coverr API key for this computer.":data.status+" · Leave the field empty to test the saved key.";
      if(missing)q("details").open=true;
    }
    function card(shot) {
      const article=document.createElement("article");
      const media=document.createElement(shot.preview?"video":"img");
      if(shot.preview){
        media.controls=true;media.playsInline=true;media.muted=true;media.preload="none";media.poster=shot.image;media.src=shot.preview;
        media.setAttribute("aria-label","Preview "+shot.title);
      }else if(shot.image){media.alt=shot.title;media.src=shot.image;}
      if(shot.image||shot.preview)article.append(media);
      const title=document.createElement("strong");title.textContent=shot.title;
      const credit=document.createElement("a");credit.href=shot.page;credit.target="_blank";credit.rel="noreferrer";
      credit.textContent=shot.author?shot.author+" on Coverr":"View on Coverr";
      const button=document.createElement("button");button.type="button";button.textContent="Add at playhead";
      button.onclick=()=>run(async()=>{
        for(const v of results.querySelectorAll("video"))v.pause();
        status.textContent="Preparing footage…";
        const asset=await api("save",{id:shot.id});
        if(dialog.open && await onPick(asset))dialog.close();
        else if(dialog.open)status.textContent="Footage saved to your library. Check the clip and playhead before adding it.";
      });
      article.append(title,credit,button);return article;
    }
    search.onsubmit=e=>{
      e.preventDefault();const query=search.elements.query.value.trim();
      if(!query)return;
      run(async()=>{
        results.replaceChildren();status.textContent="Searching Coverr…";
        const {shots}=await api("search",{query});
        if(!dialog.open)return;
        results.replaceChildren(...shots.map(card));
        status.textContent=shots.length?"":"No free shots found. Try describing the action in fewer words.";
      });
    };
    connect.onsubmit=e=>{
      e.preventDefault();
      const key=connect.elements.key.value;
      run(async()=>{
        status.textContent="Testing Coverr connection…";
        const data=await api("connect",{key});
        if(!dialog.open)return;
        connect.elements.key.value="";state(data);q("details").open=!onPick;status.textContent="Connected to Coverr.";
      });
    };
    q("[data-close]").onclick=()=>dialog.close();
    dialog.addEventListener("keydown",e=>e.stopPropagation());
    dialog.addEventListener("close",()=>{abort.abort();connect.reset();dialog.remove();},{once:true});
    document.body.append(dialog);dialog.showModal();
    run(async()=>state(await api("status")));
  }
  return {open};
})();
