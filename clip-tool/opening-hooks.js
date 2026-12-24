/* Shared original hook controls. The live preview uses the same artwork as the MP4. */
window.OpeningHooks = (() => {
  const defaults = {style:"off", wording:"opening", text:"", seconds:2.5, accent:"#A9EFCD",
                    position:"upper", hide_captions:true, sound:false, zoom:true};

  function art(style,text,accent) {
    return "/api/hook-art?" + new URLSearchParams({style,text,accent});
  }

  function controls(host, config={}, samples={}) {
    const value = {...defaults,...config};
    host.innerHTML = `<div class="hook-controls">
      <label>Style <select data-hook="style">
        <option value="off">Off</option><option value="studio">Studio line</option>
        <option value="punch">Punch type</option><option value="margin">Margin note</option>
      </select></label>
      <div data-options>
        <label>Hook wording <select data-hook="wording"><option value="opening">Opening words</option>
          <option value="headline">Clip headline</option><option value="custom">Write my own</option></select></label>
        <label data-custom>Text <input data-hook="text" maxlength="120" type="text"></label>
        <label>Position <select data-hook="position"><option value="upper">Upper</option>
          <option value="middle">Center</option><option value="lower">Lower</option></select></label>
        <label>Seconds <input data-hook="seconds" type="number" step=".1" min="1" max="5"></label>
        <label>Accent <input data-hook="accent" type="color"></label>
        <label><input data-hook="hide_captions" type="checkbox"> Hide captions during hook</label>
        <label><input data-hook="zoom" type="checkbox"> Centered hook zoom</label>
        <label><input data-hook="sound" type="checkbox"> Opening sound</label>
        <img data-sample alt="Hook style preview" style="display:block;max-width:100%;width:260px;margin:8px 0">
      </div></div>`;
    const fields = [...host.querySelectorAll("[data-hook]")];
    for (const input of fields) {
      const k = input.dataset.hook;
      if (input.type==="checkbox") input.checked = value[k];
      else input.value = value[k];
    }
    function read() {
      return Object.fromEntries(fields.map(input=>[input.dataset.hook,
        input.type==="checkbox" ? input.checked : input.type==="number" ? input.valueAsNumber : input.value]));
    }
    function paint() {
      const h = read();
      host.querySelector("[data-options]").hidden = h.style==="off";
      host.querySelector("[data-custom]").hidden = h.wording!=="custom";
      const preview = host.querySelector("[data-sample]");
      const text = (h.wording==="custom" ? h.text : samples[h.wording]) || "Build your first workflow";
      if (h.style!=="off") preview.src = art(h.style,text.slice(0,120),h.accent);
    }
    host.oninput=paint;
    paint();
    return read;
  }

  function paintFrame(img, h, time, frame) {
    img.hidden = !(h && time>=0 && time<h.duration);
    if (img.hidden) return;
    const url = art(h.style,h.display,h.accent);
    if (img.getAttribute("src")!==url) img.src=url;
    const progress = Math.pow(Math.max(0,1-time/.20),2);
    const offset = Math.round(frame.width*(h.style==="punch" ? .05 : .021))*progress;
    const x = frame.x + frame.width/2 - (h.style==="margin" ? offset : 0);
    const y = frame.y + frame.height*({upper:.20,middle:.50,lower:.75}[h.position]) + (h.style==="margin" ? 0 : offset);
    Object.assign(img.style,{width:(frame.width*.84)+"px",left:x+"px",top:y+"px",
      opacity:String(Math.max(0,Math.min(1,time/.13,(h.duration-time)/.16)))});
  }
  return {controls,paintFrame};
})();
