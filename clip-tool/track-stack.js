// Front to back. Old projects keep their insertion order for mixed canvas media until edited.
const TrackStack = (() => {
  const tracks = {
    graphic: {id: "graphic-track", name: "Motion Graphic", surface: "graphic-canvas"},
    footage: {id: "footage-track", name: "Footage", surface: "footage-canvas"},
    title: {id: "tstrip", name: "Titles", surface: "cardlay"},
    main: {id: "strip", name: "Main clip"}
  };
  const standard = Object.keys(tracks);
  let saving = false, paintKey = null;
  function custom() {
    const value = D && CUR && dec(CUR).track_order;
    return Array.isArray(value) && value.length === standard.length && standard.every(t => value.includes(t)) ? value : null;
  }
  const order = () => custom() || standard;
  const hidden = kind => Boolean(D && CUR && dec(CUR).hidden_tracks?.includes(kind));
  function front() {
    const stack = order().filter(kind => !hidden(kind));
    return stack.includes("main") ? stack.slice(0, stack.indexOf("main")) : stack;
  }
  async function toggleEye(kind) {
    if (saving || !CUR) return;
    const visible = hidden(kind);
    saving = true; refresh();
    try { await decide("trackvisibility", {track:kind, visible}); }
    catch (error) { say(error.message); }
    finally { saving = false; refresh(); }
  }
  const lane = kind => document.getElementById(tracks[kind].id);
  const showing = kind => lane(kind).getClientRects().length > 0;

  async function move(kind, step) {
    if (saving || !D || !CUR) return;
    const stack = order().slice(), visible = stack.filter(showing);
    const neighbor = visible[visible.indexOf(kind) + step];
    if (!neighbor) return;
    const a = stack.indexOf(kind), b = stack.indexOf(neighbor);
    [stack[a], stack[b]] = [stack[b], stack[a]];
    saving = true;
    refresh();
    try { await decide("trackorder", {order: stack}); }
    catch (error) { say(error.message); }
    finally { saving = false; refresh(); }
  }
  function install() {
    for (const [kind, track] of Object.entries(tracks)) {
      const label = lane(kind).previousElementSibling;
      const group = document.createElement("span");
      group.className = "track-arrows";
      for (const [step, icon, verb] of [[-1,"▴","forward"],[1,"▾","backward"]]) {
        const button = document.createElement("button");
        button.type = "button";
        button.dataset.step = step;
        button.textContent = icon;
        button.title = "Move " + track.name + " " + verb + " in preview and export";
        button.setAttribute("aria-label", button.title);
        button.onclick = () => move(kind, step);
        group.append(button);
      }
      const eye = document.createElement("button");
      eye.type = "button"; eye.className = "track-eye";
      eye.setAttribute("aria-label", "Show " + track.name + " in preview and export");
      eye.onclick = () => toggleEye(kind);
      group.append(eye);
      label.append(group);
    }
  }
  function refresh() {
    const stack = order(), visible = stack.filter(showing);
    for (const [i, kind] of stack.entries()) {
      const row = lane(kind), label = row.previousElementSibling;
      if (kind === "main") row.parentElement.style.order = i + 1;
      else row.style.order = label.style.order = i + 1;
      const at = visible.indexOf(kind);
      const eye = label.querySelector(".track-eye"), on = !hidden(kind);
      if (eye.getAttribute("aria-pressed") !== String(on)) {
        eye.setAttribute("aria-pressed", String(on));
        eye.innerHTML = eyeIcon(on);
        eye.title = (on ? "Hide " : "Show ") + tracks[kind].name + " in preview and export";
        row.classList.toggle("track-muted", !on);
      }
      eye.disabled = saving;
      for (const button of label.querySelectorAll("[data-step]")) {
        const disabled = saving || at < 0 || !visible[at + Number(button.dataset.step)];
        if (button.disabled !== disabled) button.disabled = disabled;
      }
    }
    const key = JSON.stringify([custom(), D && CUR && dec(CUR).hidden_tracks]);
    if (paintKey === key) return;
    paintKey = key;
    $("#composition").classList.toggle("main-picture-off", hidden("main"));
    const ahead = front(), anchor = document.getElementById("motion-overlay");
    // Reorder only lightweight overlay surfaces. Moving the source video would reset playback.
    for (const kind of stack.slice().reverse()) {
      if (kind === "main") continue;
      const el = document.getElementById(tracks[kind].surface);
      // Legacy footage and Motion Graphic share one canvas. Its painter filters each item.
      const sharedMedia = !custom() && kind === "footage";
      el.classList.toggle("behind-main-track", sharedMedia ? !ahead.some(k=>k==="graphic"||k==="footage") : !ahead.includes(kind));
      anchor.before(el);
    }
  }
  return {custom, front, hidden, install, refresh};
})();
