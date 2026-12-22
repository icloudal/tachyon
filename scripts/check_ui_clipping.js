// Wird von check_ui_clipping.py im Browser ausgeführt
(() => {
  const out = {tips: [], cut: []};
  const vw = innerWidth, vh = innerHeight;
  const ctx = document.createElement('canvas').getContext('2d'); ctx.font = '500 12px "Segoe UI", system-ui, sans-serif';
  function clipBox(el){ let l=0,t=0,r=vw,b=vh; for(let p=el.parentElement;p&&p!==document.body;p=p.parentElement){const cs=getComputedStyle(p); if(cs.overflowX!=='visible'||cs.overflowY!=='visible'){const pr=p.getBoundingClientRect(); l=Math.max(l,pr.left);t=Math.max(t,pr.top);r=Math.min(r,pr.right);b=Math.min(b,pr.bottom);}} return {l,t,r,b}; }
  if (vw > 760) document.querySelectorAll('[data-tip]').forEach(el => {
    if (el.closest('.dash-body')) return; // dort zeigt dashboard.js den Hinweis am Mauszeiger, immer im Fenster
    const r = el.getBoundingClientRect(); if (!r.width || r.bottom < 0 || r.top > vh) return;
    if (getComputedStyle(el).visibility==='hidden') return;
    // Inhalt geschlossener Bereiche (details) ist nicht sichtbar, hat in Chrome aber eine Lage
    const closed = el.closest('details:not([open])'); if (closed && !el.closest('summary')) return;
    const a = getComputedStyle(el, '::after');
    const wide = el.hasAttribute('data-tip-wide');
    const w = wide ? 260 : ctx.measureText(el.getAttribute('data-tip')).width + 20;
    const h = parseFloat(a.height) || 30;
    // Lage aus dem berechneten Stil: left/right und Verschiebung aus der transform-Matrix
    const m = /matrix\(([^)]+)\)/.exec(a.transform);
    const tx = m ? parseFloat(m[1].split(',')[4]) : 0;
    const pw = parseFloat(a.width) || w;
    let left = a.left !== 'auto' ? r.left + parseFloat(a.left) + tx : r.right - parseFloat(a.right) - pw + tx;
    const below = a.top !== 'auto' && a.bottom === 'auto' || el.classList.contains('tip-below');
    const top = below ? r.bottom + 9 : r.top - 9 - h;
    const c = clipBox(el);
    if (r.top < c.t || r.bottom > c.b || r.left < c.l || r.right > c.r) return;
    const bad = left < c.l - 1 || left + pw > c.r + 1 || top < c.t - 1 || top + h > c.b + 1;
    if (bad) out.tips.push((el.getAttribute('aria-label')||el.getAttribute('data-tip')).slice(0,50) + ` [${Math.round(left)},${Math.round(top)} w${Math.round(pw)} clip ${Math.round(c.l)}-${Math.round(c.r)}/${Math.round(c.t)}]`);
  });
  document.querySelectorAll('body *').forEach(el => {
    if (vw <= 760 && el.closest('.nav')) return; // auf dem Handy nur Symbole
    if (el.closest('[hidden],dialog:not([open]),template,.sr-only,svg,select,option,.log,pre,textarea,input')) return;
    const shut = el.closest('details:not([open])'); if (shut && !el.closest('summary')) return;
    const cs = getComputedStyle(el); const r = el.getBoundingClientRect();
    if (!r.width || r.bottom < 0 || r.top > vh) return;
    const clips = ['hidden','clip'].includes(cs.overflowX) || ['hidden','clip'].includes(cs.overflowY);
    if (!clips) return;
    const hasText = Array.from(el.childNodes).some(n => n.nodeType===3 && n.textContent.trim()) || el.innerText;
    if (!hasText) return;
    const overX = el.scrollWidth > el.clientWidth + 1 && cs.textOverflow !== 'ellipsis' && cs.overflowX !== 'auto';
    const overY = el.scrollHeight > el.clientHeight + 2 && cs.overflowY !== 'auto' && cs.overflowY!=='scroll';
    if ((overX || overY) && !el.title && !el.closest('[title]')) out.cut.push(el.tagName.toLowerCase()+'.'+String(el.className).split(' ').slice(0,2).join('.')+' "'+(el.innerText||'').trim().slice(0,40)+'"'+(overX?' X':'')+(overY?' Y':''));
  });
  // Seitlich scrollen soll man nirgends, innerhalb von Widgets gar nicht
  document.documentElement.classList.remove('tip-measure');
  if (document.documentElement.scrollWidth > vw + 1) out.cut.push('Seite scrollt seitlich');
  document.querySelectorAll('.content *').forEach(el => {
    if (!el.offsetParent || el.matches('pre,code,textarea,.log')) return;
    const cs = getComputedStyle(el), can = v => v === 'auto' || v === 'scroll';
    if (can(cs.overflowX) && el.scrollWidth > el.clientWidth + 1) out.cut.push(`scrollt seitlich: ${el.className}`);
    if (el.matches('.dash-body') && can(cs.overflowY) && el.scrollHeight > el.clientHeight + 1) out.cut.push(`Widget scrollt: ${el.parentElement.className}`);
  });
  return out;
})
