// Steht jeder Spaltentitel auf derselben Linie wie der Inhalt darunter (links, rechts oder Mitte)?
() => {
  const painted = (n) => { const c = getComputedStyle(n); return c.borderLeftWidth !== "0px" || !/^(transparent|rgba\(0, 0, 0, 0\))$/.test(c.backgroundColor); };
  const box = (el, onlyText) => {
    const rects = [], walk = document.createTreeWalker(el, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT);
    for (let n = walk.nextNode(); n; n = walk.nextNode()) {
      let list = [];
      if (n.nodeType === 3 && n.textContent.trim()) { const r = document.createRange(); r.selectNodeContents(n); list = [...r.getClientRects()]; }
      else if (!onlyText && n.nodeType === 1 && (n.matches("svg, img, input, button, .btn, .pill, progress") || painted(n))) { list = [n.getBoundingClientRect()]; }
      list.forEach((r) => { if (r.width > 1 && r.height > 1) { rects.push(r); } });
    }
    return rects.length ? { l: Math.min(...rects.map((r) => r.left)), r: Math.max(...rects.map((r) => r.right)) } : null;
  };
  const out = [];
  document.querySelectorAll("table.table:not(.table-stack)").forEach((table) => {
    const head = table.tHead && table.tHead.rows[0];
    if (!head || !table.offsetParent) { return; }
    const rows = [...table.tBodies].flatMap((b) => [...b.rows]).filter((r) => r.cells.length === head.cells.length).slice(0, 15);
    [...head.cells].forEach((th, i) => {
      const label = th.querySelector(".th-sort") || th, text = th.textContent.trim(), title = text && box(label, true);
      if (!title || !th.offsetWidth || th.querySelector(".sr-only")) { return; }
      const cells = rows.map((r) => box(r.cells[i])).filter(Boolean);
      if (!cells.length) { return; }
      const near = (a, b, d) => Math.abs(a - b) <= d;
      const ok = cells.every((c) => near(c.l, title.l, 3)) || cells.every((c) => near(c.r, title.r, 3)) || cells.every((c) => near((c.l + c.r) / 2, (title.l + title.r) / 2, 4));
      if (!ok) { out.push(`Titel «${text}» steht nicht über dem Inhalt (Titel ${Math.round(title.l)}–${Math.round(title.r)}, Inhalt ${Math.round(cells[0].l)}–${Math.round(cells[0].r)})`); }
    });
  });
  return out;
}
