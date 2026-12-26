// Run in the browser by check_ui_clipping.py
(() => {
  const out = {cut: []};
  const vw = innerWidth, vh = innerHeight;
  document.querySelectorAll('body *').forEach(el => {
    if (vw <= 760 && el.closest('.nav')) return; // only icons on a phone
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
  // There should be no sideways scrolling anywhere, and no scrolling at all inside widgets
  if (document.documentElement.scrollWidth > vw + 1) out.cut.push('page scrolls sideways');
  document.querySelectorAll('.content *').forEach(el => {
    if (!el.offsetParent || el.matches('pre,code,textarea,.log')) return;
    const cs = getComputedStyle(el), can = v => v === 'auto' || v === 'scroll';
    if (can(cs.overflowX) && !cs.scrollSnapType.startsWith('x') && el.scrollWidth > el.clientWidth + 1) out.cut.push(`scrolls sideways: ${el.className}`);
    // Many short lines although there is room beside them
    const own = Array.from(el.childNodes).filter(n => n.nodeType === 3).map(n => n.textContent.trim()).join(''), lines = el.clientHeight / parseFloat(cs.lineHeight);
    if (own.length > 40 && lines > 3.5 && own.length / lines < 20 && el.getBoundingClientRect().right + 200 < (el.closest('td, .card, .content') || document.body).getBoundingClientRect().right) out.cut.push(`squeezed: ${own.slice(0, 40)}`);
    if (el.matches('.dash-body') && !el.closest('.is-scroll') && can(cs.overflowY) && el.scrollHeight > el.clientHeight + 1) out.cut.push(`Widget scrolls: ${el.parentElement.className}`);
  });
  return out;
})
