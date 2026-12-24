// One delegated hover handler also covers controls created after a page opens.
(()=>{
  if(document.getElementById("pt-page-guide"))return;
  const guides={
    "Audio Review":["Scan the current clip or all ticked clips locally. Flagged only shows possible problems.","Source includes the original audio around the edit. Compare As cut with Proposed for one edge. Hear proposed cut previews all suggestions for this clip.","Listen for the setup and a complete ending. A quiet pause can still be mid-sentence. Apply only the timing changes you like. Close this window to Undo.","Make review MP4 creates a small video of the current saved cut using source sound. It stays on your computer unless you share it."],
    Home:["Choose Clip Tool to cut a livestream from a plan.","Choose Batch to style finished videos, Auto Edit for a talking-head recording, or Edit Tool to build a timeline or template."],
    "Livestream setup":["Choose a plan beside the recording and check its titles, format and durations.","Cut the clip uses the plan timestamps. Adjust with AI prepares that same plan and checks the cuts against the transcript and audio.","Use the corner gear to see and edit the exact cut instructions. The toolbar Settings button opens provider, key and workspace preferences."],
    "Clip Tool":["In Transcript, drag over words to select them. Press Delete to cut or Enter to restore struck-through words. Click a word to jump to that point. The green buttons show a check mark when each local job finishes.","Under the preview timecode, Auto Play keeps a playing video moving after a timeline seek. In Selected Parts, Loop all cycles included clips, and Loop one repeats the current clip. Whole Video always plays through once.","Click the Timecode ruler below Audio to place the playhead over another clip and preview that moment. Drag the ruler to pan when zoomed in. Yellow marks show included clip ranges.","The Source time strip above the tracks shows the original livestream. Drag to measure duration. Press Esc to return to your editing position.","Click a white clip edge or the start transport button to inspect the first kept frame while paused. Drag an edge to trim. The arrows change track order. The eye beside them hides that picture in this clip’s preview and export. The Look eye compares Before and After in the preview.","Open an adjustment card to change appearance, captions, music or coverage. Graphic Design uses the marked time and screen area.","For an insert, select its timeline block. Place on preview lets you drag it or resize with the corner handle. Done saves and Escape cancels. Choose Entrance or Exit for fade, blur or zoom.","In a Short, open Appearance → Link Detection, then Check visible links. Click a red timeline marker to blur the address or remove the section. Adjust a saved blur under Blur private details."],
    "Clip export":["Select the clips and output folder. Enable the sidecar files you want, then start the export.","Check the export log for progress and the location of the finished files."],
    "Clip plan":["Choose or paste the plan and review the proposed titles and timestamps.","Use Cut the clip for plan timings or Adjust with AI for an additional review."],
    "Clip settings":["Use AI connections to change the provider, model, endpoint or key. Open AI cut instructions or Title AI instructions to edit their rules. More AI instructions contains B-Roll, Graphic Design and the other editorial tasks.","Use the keyboard shortcuts and editing preferences to personalize this installation."],
    "Batch Edit":["Choose the videos and style the first one.","Under the preview timecode, enable Auto Play to keep playing after scrubbing. Loop all plays checked batch videos in queue order. Loop one repeats the current video.","Apply the style to the batch, then use Next and Previous to check individual videos.","Select the finished videos and choose Export selected."],
    "Edit Tool":["Open a recording. Select a layer on the timeline to change its timing and appearance.","Use Graphic Design for a UI illustration, or open Creation to design a reusable motion template.","Use Export to render the saved timeline."],
    Creation:["Select or create a template. Add shapes, text, media or sound, then position them on the canvas.","Use the timeline and keyframes to time each layer. Save changes or save the template to My Templates."],
    "Auto Edit":["Choose a talking-head recording and wait for local word timings.","Choose a hook, then create an editable timeline. The gear opens the rulebook used by the director."],
    "Auto Edit timeline":["Scrub the ruler. Select a colored block to adjust it, or drag either end to trim. The bottom row contains the kept video.","Play edit builds a lightweight composite. Export video renders your saved changes at project resolution.","Use the gear to edit director rules or inspect the prompts from this build."],
    Storyboard:["Add a script and prepare or import the narration.","Generate the storyboard, review each scene and supply any missing footage. Approve the scenes before building the video."],
    "Graphic Design":["Mark the start and end on the source timeline. Drag across the preview to place the illustration.","Pick an icon and font. Generate prompt uses your prompt writer to draft the brief from the transcript. Edit the brief, then choose Preview to send it to the design AI."],
    "Shorts cover":["Choose a frame, then select title lines or icons in the preview to adjust their placement and style.","Confirm the cover. Enable Cover in Export to save a separate cover image."]
  };
  const style=document.createElement("style");style.textContent='#pt-page-guide{position:fixed;right:9px;bottom:9px;z-index:9500;width:28px;height:28px;padding:0;display:grid;place-items:center;border-radius:50%;border:1px solid #82938a;background:#28322f;color:#e9f1eb;font:bold 15px system-ui;cursor:pointer}#pt-hint{position:fixed;inset:auto;margin:0;z-index:2147483647;max-width:min(350px,90vw);background:#171d1bf5;color:#f0f5f2;border:1px solid #66756e;border-radius:5px;padding:5px 8px;font:12px/1.35 system-ui;pointer-events:none;box-shadow:0 2px 10px #0004}#pt-guide-dialog{max-width:min(430px,88vw);padding:19px;border:1px solid #63746b;border-radius:12px;background:#202723;color:#eef1ef;font:14px/1.5 system-ui}#pt-guide-dialog h2{margin:0;font-size:21px}#pt-guide-dialog li{margin:8px 0}#pt-guide-dialog::backdrop{background:#0008}.pt-dialog-help{height:25px;min-width:25px;border-radius:100%;padding:0;float:right;cursor:pointer}';document.head.append(style);
  const guide=document.createElement("button");guide.id="pt-page-guide";guide.type="button";guide.textContent="?";guide.setAttribute("aria-label","Page instructions");guide.dataset.hint="Read instructions for this page.";
  if(window===window.top)document.body.append(guide);
  function context(){
    const dialog=document.querySelector("dialog[open]:last-of-type");const title=dialog?.getAttribute("aria-label")||dialog?.querySelector("h2,h3")?.textContent||"";
    if(title==="Audio Review")return title;
    if(title==="Settings" || /instructions$|AI settings$|AI cut settings$/i.test(title))return "Clip settings";
    if(/Graphic Design/i.test(title))return "Graphic Design";if(/short.*cover|adjust cover/i.test(title))return "Shorts cover";
    if(location.pathname.includes("choose"))return "Home";
    if(location.pathname.includes("auto/"))return document.body.classList.contains("editing")?"Auto Edit timeline":"Auto Edit";
    if(location.pathname.includes("storyboard"))return "Storyboard";
    if(location.pathname.includes("batch"))return "Batch Edit";
    if(location.pathname==="/editor")return document.getElementById("create")?.offsetHeight?"Creation":"Edit Tool";
    if(document.querySelector(".clip-intake")||location.search.includes("setup=1"))return "Livestream setup";
    if(typeof PANEL!=="undefined"&&PANEL==="export")return "Clip export";
    if(typeof PANEL!=="undefined"&&PANEL==="settings")return "Clip settings";
    if(typeof PLANV!=="undefined"&&PLANV)return "Clip plan";
    return "Clip Tool";
  }
  const help=document.createElement("dialog");help.id="pt-guide-dialog";help.innerHTML='<h2></h2><ol></ol><button type="button">Done</button>';document.body.append(help);help.querySelector("button").onclick=()=>help.close();
  function showGuide(){const name=context();help.querySelector("h2").textContent=name;help.querySelector("ol").replaceChildren(...[...guides[name],"Drag the lower-right corner of a pop-up to resize it. Double-click the handle to reset its size."].map(s=>{const li=document.createElement("li");li.textContent=s;return li;}));help.showModal();}
  guide.onclick=showGuide;
  function wire(dialog){
    if(dialog===help||dialog.querySelector(".pt-dialog-help"))return;
    const b=document.createElement("button");b.type="button";b.className="pt-dialog-help";b.textContent="?";b.setAttribute("aria-label","Page instructions");b.onclick=showGuide;dialog.prepend(b);
  }
  new MutationObserver(mutations=>{for(const m of mutations)if(m.target.matches?.("dialog[open]"))wire(m.target);}).observe(document.body,{subtree:true,attributes:true,attributeFilter:["open"]});
  const named={"cut the clip":"Create clips using the selected plan timestamps.","adjust the clips with ai":"Check the proposed cuts against the transcript and audio.","ai cut settings":"Choose a cut reviewer and change or test its API key.","export":"Choose clips, files and an output folder.","play edit":"Build and play the saved composite.","place on preview":"Drag to reposition, then use the corner to scale.","reset placement":"Restore this footage layer’s starting position and size.","fade":"Change opacity across this transition.","blur":"Blur and dissolve this footage layer.","zoom in":"Grow the footage during this transition.","zoom out":"Shrink the footage during this transition.","save changes":"Save the current adjustments.","apply to all":"Copy this setting to every clip.","add layer":"Choose an element to add at the playhead.","?":"Read help for this page.","×":"Close this panel.","+":"Add an item.","−":"Decrease the current value.","▶":"Start playback.","‹":"Go to the previous item.","›":"Go to the next item."};
  const toolnames={clip:"Clip Tool",edit:"Edit Tool",batch:"Batch Edit",auto:"Auto Edit",home:"the tool chooser",storyboard:"Storyboard"};
  const hint=document.createElement("div");hint.id="pt-hint";hint.setAttribute("role","tooltip");hint.setAttribute("popover","manual");hint.hidden=true;document.body.append(hint);
  let active=null,timer=0,oldTitle="",description=null;
  const selector='button,[role=button],input[type=button],input[type=submit],summary,a.button,[data-pt-open],label[data-hint]';
  // Keep timeline names available to assistive technology without drawing tips over the tracks.
  function quietTitle(el){
    const title=el.getAttribute("title");
    if(!title)return;
    if(!el.hasAttribute("aria-label") && !el.textContent.trim().match(/[a-z0-9]/i))
      el.setAttribute("aria-label",title);
    else el.setAttribute("aria-description",title);
    el.removeAttribute("title");
  }
  function quietTree(root){
    if(root.nodeType!==1)return;
    quietTitle(root);
    root.querySelectorAll("[title]").forEach(quietTitle);
  }
  for(const region of document.querySelectorAll("[data-no-hover-tips]")){
    quietTree(region);
    new MutationObserver(changes=>{
      for(const change of changes){
        if(change.type==="attributes")quietTitle(change.target);
        else change.addedNodes.forEach(quietTree);
      }
    }).observe(region,{childList:true,subtree:true,attributes:true,attributeFilter:["title"]});
  }
  function phrase(el){
    const lab=el.getAttribute("aria-label")||"",txt=(el.innerText||el.value||"").replace(/\s+/g," ").trim();
    if(el.dataset.ptOpen)return "Open "+(toolnames[el.dataset.ptOpen]||el.dataset.ptOpen)+".";
    const explicit=el.dataset.hint||el.dataset.tip||oldTitle;
    if(explicit){const first=explicit.trim().split(/(?:\.\s+| · |\n)/)[0];return first.length>130?first.slice(0,127)+"…":first;}
    if(named[txt.toLowerCase()])return named[txt.toLowerCase()];
    if(el.tagName==="SUMMARY")return "Show or hide "+txt.toLowerCase()+".";
    if(lab)return lab;
    if(el.dataset.hook)return "Use "+txt.split(" ").slice(0,2).join(" ")+" for the opening.";
    const label=txt||el.querySelector("svg title")?.textContent||el.id.replace(/([a-z])([A-Z])/g,"$1 $2").replace(/[-_]/g," ");
    if(label){if(/^(add|apply|adjust|open|save|hide|show|choose|pick|test|import|export|load|remove|create|delete|copy|reset|lock|unlock|move|play|stop|cancel|start|check|edit|refresh|cut|undo|redo|close|select|clear|use|send|capture|mark|preview|generate|align|change|enable|disable|approve|trim|toggle|split|switch|replace|rebuild|restart)\b/i.test(label))return label.replace(/[….]+$/,"")+".";
      return "Select "+label.slice(0,90)+".";}
    return "Use this "+(el.closest("section,dialog,fieldset")?.querySelector("h2,h3,legend")?.textContent||"panel").toLowerCase()+" control.";
  }
  function hide(){clearTimeout(timer);if(active){if(oldTitle)active.setAttribute("title",oldTitle);if(description===null)active.removeAttribute("aria-describedby");else active.setAttribute("aria-describedby",description);}
    active=null;oldTitle="";if(hint.matches(":popover-open"))hint.hidePopover();hint.hidden=true;}
  function enter(el){if(el?.closest("[data-no-hover-tips]")){if(active)hide();return;}if(!el||el===active)return;hide();active=el;oldTitle=el.getAttribute("title")||"";if(oldTitle)el.removeAttribute("title");description=el.getAttribute("aria-describedby");
    timer=setTimeout(()=>{if(!el.isConnected){hide();return;}hint.textContent=phrase(el);hint.hidden=false;if(hint.showPopover)hint.showPopover();const r=el.getBoundingClientRect(),w=hint.offsetWidth,h=hint.offsetHeight;hint.style.left=Math.max(4,Math.min(innerWidth-w-4,r.left))+"px";hint.style.top=(r.bottom+h+7>innerHeight?Math.max(4,r.top-h-5):r.bottom+5)+"px";el.setAttribute("aria-describedby",[description,hint.id].filter(Boolean).join(" "));},1000);}
  document.addEventListener("pointerover",e=>enter(e.target.closest?.(selector)),true);
  document.addEventListener("pointerout",e=>{if(active&&!active.contains(e.relatedTarget))hide();},true);
  document.addEventListener("focusin",e=>enter(e.target.closest?.(selector)),true);
  for(const type of ["focusout","pointerdown","keydown","scroll"])document.addEventListener(type,hide,true);
})();
