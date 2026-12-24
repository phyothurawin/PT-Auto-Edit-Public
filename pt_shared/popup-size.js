// Shared by the desktop tools, including cards created after the page opens.
(() => {
  const selector = 'dialog:not(.cover-studio):not(.pt-ai-chat),[data-resizable-card],#segmenu,#helpcard,#pop > #card';
  const panels = new Map();
  const sheet = document.createElement('style');
  sheet.textContent = `
    .pt-sized-card {box-sizing:border-box!important;width:var(--pt-card-width)!important;height:var(--pt-card-height)!important;
      max-width:calc(100vw - 12px)!important;max-height:calc(100dvh - 12px)!important;min-width:0!important;min-height:0!important;overflow:auto!important;resize:none!important}
    .pt-frame-card {display:grid;place-items:center;min-width:0;min-height:0;max-width:100%;max-height:100%}
    #modal .pt-frame-card img {display:block;max-height:calc(100dvh - 40px)}
    #modal .pt-sized-card img {width:100%;height:100%;min-height:0;object-fit:contain}
    button[data-popup-grip] {position:fixed!important;z-index:2147483646;display:grid;place-items:center;box-sizing:border-box;
      width:20px!important;height:20px!important;min-width:0!important;min-height:0!important;margin:0!important;padding:0!important;
      border:0;border-radius:5px;color:var(--mu,#bebebe);background:var(--panel,#28292b);cursor:nwse-resize;touch-action:none;user-select:none}
    button[data-popup-grip]:is(:hover,:focus-visible) {color:var(--ac,#8edcc1);outline:1px solid currentColor;outline-offset:-2px}
    button[data-popup-grip][hidden] {display:none!important}
  `;
  document.head.append(sheet);
  function place(panel) {
    const grip = panels.get(panel);
    if (!grip) return;
    const box = panel.getBoundingClientRect();
    grip.hidden = box.width === 0 || box.height === 0;
    if (!grip.hidden) {
      grip.style.left = Math.floor(box.right - 23) + 'px';
      grip.style.top = Math.floor(box.bottom - 23) + 'px';
    }
  }
  const observer = new ResizeObserver(entries => entries.forEach(({target}) => place(target)));
  function resize(panel, width, height) {
    const box = panel.getBoundingClientRect(), anchored = panel.id === 'segmenu';
    const availableW = Math.max(1, innerWidth - (anchored ? box.left + 6 : 12));
    const availableH = Math.max(1, innerHeight - (anchored ? box.top + 6 : 12));
    panel.style.setProperty('--pt-card-width', Math.min(availableW, Math.max(225, width)) + 'px');
    panel.style.setProperty('--pt-card-height', Math.min(availableH, Math.max(100, height)) + 'px');
    panel.classList.add('pt-sized-card');
    place(panel);
  }
  function attach(panel) {
    const existing = panels.get(panel);
    if (existing) {
      if (existing.parentNode !== panel) panel.append(existing);
      return;
    }
    const grip = document.createElement('button');
    grip.type = 'button';
    grip.dataset.popupGrip = '';
    grip.title = 'Drag to resize · Double-click to reset';
    grip.setAttribute('aria-label', 'Resize window. Use the arrow keys to resize or Home to reset.');
    grip.innerHTML = '<svg aria-hidden="true" width="14" height="14" viewBox="0 0 14 14"><path d="M2 12 12 2m-5 10 5-5" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>';
    let drag;
    grip.onpointerdown = event => {
      if (event.button !== 0 || !event.isPrimary) return;
      event.preventDefault();event.stopPropagation();
      grip.focus({preventScroll:true});
      const box = panel.getBoundingClientRect();
      drag = {id:event.pointerId, x:event.clientX, y:event.clientY, w:box.width, h:box.height};
      grip.setPointerCapture(event.pointerId);
    };
    grip.onpointermove = event => {
      if (!drag || drag.id !== event.pointerId) return;
      const factor = panel.id === 'segmenu' ? 1 : 2;
      resize(panel, drag.w + factor*(event.clientX-drag.x), drag.h + factor*(event.clientY-drag.y));
    };
    grip.onpointerup = grip.onpointercancel = grip.onlostpointercapture = () => {drag = null;};
    function reset(){
      panel.classList.remove('pt-sized-card');
      panel.style.removeProperty('--pt-card-width');panel.style.removeProperty('--pt-card-height');
      place(panel);
    }
    grip.onclick = event => {event.preventDefault();event.stopPropagation();};
    grip.ondblclick = event => {event.preventDefault();event.stopPropagation();reset();};
    grip.onkeydown = event => {
      const directions = {ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,-1],ArrowDown:[0,1]};
      if (event.key !== 'Home' && !directions[event.key]) return;
      event.preventDefault();event.stopPropagation();
      if (event.key === 'Home') return reset();
      const box = panel.getBoundingClientRect(), [x,y] = directions[event.key];
      resize(panel,box.width+16*x,box.height+16*y);
    };
    panels.set(panel,grip);
    panel.append(grip);observer.observe(panel);place(panel);
  }
  document.querySelectorAll(selector).forEach(attach);
  // Native dialogs notify through the open attribute. The editor also inserts
  // anchored menus and replaces the contents of existing hand-built cards.
  new MutationObserver(records => {
    for (const rec of records) {
      if (rec.type === 'attributes') {
        if (rec.target.matches(selector)) attach(rec.target);
      } else {
        if (panels.has(rec.target) && !panels.get(rec.target).isConnected && rec.target.isConnected) attach(rec.target);
        for (const node of rec.addedNodes) {
          if (node.nodeType !== 1) continue;
          if (node.matches(selector)) attach(node);
          else if (node.hasAttribute('data-popup-container')) node.querySelectorAll(selector).forEach(attach);
        }
      }
    }
    for (const panel of panels.keys()) if (!panel.isConnected) {observer.unobserve(panel);panels.delete(panel);}
  }).observe(document.body, {childList:true,subtree:true,attributes:true,attributeFilter:['open']});
  addEventListener('resize',() => panels.forEach((_,panel) => place(panel)));
})();
