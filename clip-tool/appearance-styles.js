// One library for whole-clip appearance. The existing per-section presets remain independent.
const AppearanceStyles=(()=>{
  let selected="",busy=false,lastClip="",notice="";
  const lockIcon=locked=>svg('<rect x="3" y="7" width="10" height="7" rx="1.5"/>'+
    (locked?'<path d="M5 7V5a3 3 0 0 1 6 0v2"/>':'<path d="M5 7V5a3 3 0 0 1 6 0"/>'));
  function draw(){
    const panel=$("#appearance-presets");
    if(!panel)return;
    panel.hidden=!CUR || !D;
    if(panel.hidden)return;
    const context=JSON.stringify([OUT,CUR]);
    if(context!==lastClip){lastClip=context;notice="";panel.querySelector("[data-full-layout]").checked=false;}
    const styles=D.appearance_styles||{},menu=panel.querySelector("select");
    if(!Object.hasOwn(styles,selected))selected="";
    const names=Object.keys(styles).sort((a,b)=>a.localeCompare(b));
    if(menu.dataset.names!==JSON.stringify(names)){
      menu.replaceChildren(new Option("Current clip appearance",""));
      names.forEach(name=>menu.add(new Option(name,name)));menu.dataset.names=JSON.stringify(names);
    }
    menu.value=selected;
    menu.onchange=()=>{selected=menu.value;notice="";draw();};
    const locked=!!D.p.decisions[CUR]?.appearance_locked,lock=panel.querySelector("[data-lock]");
    lock.innerHTML=lockIcon(locked)+(locked?"Locked":"Lock clip");
    lock.setAttribute("aria-pressed",String(locked));
    lock.title=locked?"Unlock this clip for bulk appearance changes":"Protect this clip from bulk appearance changes";
    const count=D.p.batch ? window.parent.batchAppearanceCount() : Object.keys(D.p.resolved).filter(c=>c!==CUR&&!D.p.decisions[c]?.appearance_locked).length;
    panel.querySelector("[data-all]").title="Copy style and on-screen positions to "+count+" unlocked "+(count===1?"clip":"clips");
    panel.querySelector("[data-status]").textContent=notice;
    for(const el of panel.querySelectorAll("button,select"))el.disabled=busy;
    panel.querySelector("[data-apply]").disabled=busy||!selected;
    panel.querySelector("[data-update]").disabled=busy||!selected;
    panel.querySelector("[data-all]").disabled=busy||!count;
    panel.onclick=e=>{
      const b=e.target.closest("button");if(!b||busy)return;
      const act=Object.keys(b.dataset)[0];run(act);
    };
  }
  async function run(act){
    const project=OUT,c=CUR,style=selected,revision=D.appearance_styles?.[style];
    const include_layout=act==="all" && !!document.querySelector("#appearance-presets [data-full-layout]")?.checked;
    if(include_layout && !confirm("Replace layouts, positions and audio settings on all unlocked clips?"))return;
    let name=style;
    if(act==="save"){
      name=prompt("Save this clip’s appearance as")?.trim();if(!name)return;
    }
    if(act==="update" && !confirm('Update “'+style+'” with the current clip’s appearance?'))return;
    if(act==="all")document.querySelector("#appearance-presets [data-full-layout]").checked=false;
    busy=true;notice="";draw();
    try{
      document.activeElement?.blur();
      await window.prepareToolSwitch();await LocalMusic.settled();await Promise.all([...batchWrites]);
      if(OUT!==project || CUR!==c)return;
      const crop_draft=SourceViews.cropDraft();
      if(act==="lock"){
        await decide("appearancelock",{locked:!D.p.decisions[c]?.appearance_locked});
      }else if(act==="save"||act==="update"){
        const result=await api("/api/appearance-style",{clip:c,name,crop_draft,revision:act==="update"?revision:null});
        if(OUT===project){D.appearance_styles=result.styles;selected=result.name;notice=act==="save"?"Style saved for future projects.":"Saved style updated.";}
      }else{
        const result=D.p.batch && act==="all"
          ? {undone:await window.parent.applyBatchAppearance(include_layout,crop_draft)}
          : await decide("appearanceapply",act==="all"?{all:true,crop_draft,include_layout}:{name:style,revision});
        if(OUT===project && CUR===c){const info=result.undone;notice="Applied to "+info.applied+" "+(info.applied===1?"clip":"clips")+(info.locked?" · "+info.locked+" locked":"")+"."; }
      }
    }catch(e){if(OUT===project && CUR===c){notice=e.message;try{D.appearance_styles=(await api("/api/appearance-styles")).styles;}catch{}}}
    finally{busy=false;draw();}
  }
  return {draw};
})();
