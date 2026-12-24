// The server remembers the order of the last successful copy in each project.
const TitleBatch = (() => {
  const call = (project, action, data = {}) => api("/api/title-batch", {out:project, action, ...data});
  const message = e => e.message.replace(/^(?:ValueError|Error): /, "");
  const countText = (n, word) => n.toLocaleString() + " " + word + (n === 1 ? "" : "s");

  function dialog(title, content) {
    const box = document.createElement("dialog");
    box.className = "title-batch-dialog";
    box.setAttribute("aria-label", title);
    box.innerHTML = '<div class="row"><h2></h2><span class="sp"></span><button type="button" data-close>Close</button></div>' +
      content + '<p data-status role="status" aria-live="polite"></p>';
    box.querySelector("h2").textContent = title;
    box.querySelector("[data-close]").onclick = () => box.close();
    box.addEventListener("keydown", e => e.stopPropagation());
    box.addEventListener("close", () => box.remove(), {once:true});
    document.body.append(box);
    box.showModal();
    return box;
  }

  async function copy(button) {
    const project = OUT, keys = typeof window !== "undefined" && window.parent.batchSelectedItems ? window.parent.batchSelectedItems() : names().filter(inc);
    button.disabled = true;
    const label = button.textContent;
    button.textContent = "Preparing transcripts…";
    try {
      if(typeof window!=="undefined" && window.parent.batchSelectedItems)await window.flushBatchEdits();
      const packet = await call(project, "prepare", {keys});
      if (OUT !== project) return;
      const summary = countText(keys.length, "video") + " · " + countText([...packet.text].length, "character");
      const remember = async () => {
        await call(project, "remember", {keys:packet.keys, stamp:packet.stamp});
        say("Copied " + summary + ". Paste into ChatGPT.");
      };
      try {
        await navigator.clipboard.writeText(packet.text);
      } catch {
        const box = dialog("Copy All Captions", '<p data-summary></p><textarea rows="12" aria-label="Transcript packet" readonly></textarea>' +
          '<div class="row"><button type="button" class="go" data-done>I’ve copied the text</button></div>');
        box.querySelector("[data-summary]").textContent = summary + ". Press Ctrl+C to copy the selected text.";
        const area = box.querySelector("textarea");
        area.value = packet.text;
        area.focus();
        area.select();
        const done = box.querySelector("[data-done]");
        done.onclick = async () => {
          done.disabled = true;
          try { await remember(); box.close(); }
          catch (e) { box.querySelector("[data-status]").textContent = message(e); done.disabled = false; }
        };
        return;
      }
      await remember();
    } catch (e) { say(message(e)); }
    finally { button.disabled = false; button.textContent = label; }
  }

  function lines(text) {
    return text.split(/\r\n|[\r\n]/).map(s => s.trim()).filter(Boolean);
  }

  async function paste() {
    if(typeof window!=="undefined" && window.parent.batchSelectedItems){
      try { await window.flushBatchEdits(); }catch(e){say(message(e));return;}
    }
    const project = OUT, selected = CUR;
    const box = dialog("Paste new titles", '<label>One title per line, in the order from Copy All Captions.' +
      '<textarea rows="5" spellcheck="false" aria-label="New titles"></textarea></label>' +
      '<div class="title-batch-preview"><table><thead><tr><th>Video</th><th>Current title</th><th>New title</th></tr></thead><tbody></tbody></table></div>' +
      '<div class="row"><button type="button" class="go" data-apply disabled>Apply titles</button></div>');
    const input = box.querySelector("textarea"), body = box.querySelector("tbody");
    const apply = box.querySelector("[data-apply]"), status = box.querySelector("[data-status]");
    input.focus();
    status.textContent = "Loading copied video order…";
    let targets;
    try { targets = await call(project, "targets"); }
    catch (e) { status.textContent = message(e); return; }
    if (!box.open) return;
    function preview() {
      const next = lines(input.value);
      const rows = targets.titles.map((title, i) => {
        const row = document.createElement("tr");
        for (const text of [String(i + 1), title, next[i] || "—"]) {
          const cell = document.createElement("td");
          cell.textContent = text;
          row.append(cell);
        }
        return row;
      });
      body.replaceChildren(...rows);
      apply.disabled = next.length !== targets.keys.length;
      status.textContent = countText(next.length, "title") + " for " + countText(targets.keys.length, "video") +
        (apply.disabled && next.length ? ". Check the number of lines." : ".");
    }
    input.oninput = preview;
    preview();
    apply.onclick = async () => {
      apply.disabled = input.disabled = true;
      const close = box.querySelector("[data-close]");
      close.disabled = true;
      const hold = e => e.preventDefault();
      box.addEventListener("cancel", hold);
      try {
        const result = await call(project, "apply", {clip:selected, stamp:targets.stamp, originals:targets.titles, titles:lines(input.value)});
        box.close();
        if (OUT === project && result.count) {
          const updated = await api("/api/project?out=" + encodeURIComponent(project));
          if (OUT === project) load(updated);
        }
        say(countText(result.count, "title") + " changed." + (result.warnings.length ? " " + result.warnings.join(" ") : ""));
      } catch (e) {
        status.textContent = message(e);
        if (!box.open) say(message(e));
      } finally {
        box.removeEventListener("cancel", hold);
        close.disabled = input.disabled = apply.disabled = false;
      }
    };
  }
  return {copy, paste};
})();


// PT_SUBTITLE_TOOLS_V1
