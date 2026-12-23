// Datum und Uhrzeit wählen, überall gleich: das eingebaute Fenster der Browser lässt sich nicht gestalten.
// Das ursprüngliche Feld bleibt versteckt und behält Name und Wert (ISO), davor steht ein Textfeld zum Tippen.
// Auf Geräten mit Finger bleibt die Auswahl des Systems, sie ist dort besser
(function () {
  "use strict";
  var KINDS = "input[type=date], input[type=time], input[type=datetime-local]", lang = document.documentElement.lang || "de", count = 0, open = null;

  function t(key, fallback) { var el = document.getElementById("i18n"); return (el && el.getAttribute("data-" + key)) || fallback; }
  function two(n) { return (n < 10 ? "0" : "") + n; }
  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) { e.className = cls; } if (text !== undefined) { e.textContent = text; } return e; }
  function iso(d) { return d.getFullYear() + "-" + two(d.getMonth() + 1) + "-" + two(d.getDate()); }
  function day(text) { var m = /^(\d{4})-(\d\d)-(\d\d)/.exec(text || ""); return m ? new Date(+m[1], m[2] - 1, +m[3]) : null; }
  function button(cls, label, icon) {
    var b = el("button", cls); b.type = "button"; b.setAttribute("aria-label", label); b.setAttribute("data-tip", label);
    var svg = document.createElementNS("http://www.w3.org/2000/svg", "svg"); svg.setAttribute("viewBox", "0 0 16 16"); svg.setAttribute("class", "i"); svg.setAttribute("aria-hidden", "true");
    var path = document.createElementNS("http://www.w3.org/2000/svg", "path"); path.setAttribute("d", icon); svg.appendChild(path); b.appendChild(svg);
    return b;
  }
  var ICON = { date: "M2.5 4h11v9.5h-11zM2.5 7h11M5.5 2.5v3M10.5 2.5v3", time: "M8 2.2a5.8 5.8 0 1 0 0 11.6A5.8 5.8 0 0 0 8 2.2zM8 5v3.2l2.2 1.3", left: "m9.5 4-4 4 4 4", right: "m6.5 4 4 4-4 4" };

  // ---- Lesen, was jemand tippt: 23.12.2026, 23.12., 23/12/26, 2026-12-23 und 3, 330, 3:30, 03.30
  function readDate(text) {
    var m = /^(\d{4})-(\d{1,2})-(\d{1,2})$/.exec(text), y, mo, d;
    if (m) { y = +m[1]; mo = +m[2]; d = +m[3]; } else {
      m = /^(\d{1,2})[./\- ]+(\d{1,2})(?:[./\- ]+(\d{2}|\d{4})?)?$/.exec(text);
      if (!m) { return ""; }
      d = +m[1]; mo = +m[2]; y = m[3] ? +m[3] : new Date().getFullYear();
      if (y < 100) { y += 2000; }
    }
    var out = new Date(y, mo - 1, d);
    return out.getMonth() === mo - 1 && out.getDate() === d ? iso(out) : "";
  }
  function readTime(text) {
    var m = /^(\d{1,2})(?:[:. ]?(\d{2}))?$/.exec(text);
    return m && +m[1] < 24 && +(m[2] || 0) < 60 ? two(+m[1]) + ":" + two(+(m[2] || 0)) : "";
  }

  function enhance(source) {
    var kind = source.type === "datetime-local" ? "both" : source.type, hasDate = kind !== "time", hasTime = kind !== "date";
    var wrap = el("span", "dt dt-" + kind), field = el("input"), n = ++count;
    var trigger = button("dt-btn", hasDate ? t("cal-open", "Kalender öffnen") : t("time-open", "Uhrzeit wählen"), hasDate ? ICON.date : ICON.time);
    field.type = "text"; field.autocomplete = "off"; field.spellcheck = false;
    field.placeholder = (hasDate ? t("date-format", "TT.MM.JJJJ") : "") + (kind === "both" ? " " : "") + (hasTime ? "00:00" : "");
    field.required = source.required; field.disabled = source.disabled; field.readOnly = source.readOnly;
    ["aria-describedby", "aria-invalid", "aria-label"].forEach(function (a) { if (source.hasAttribute(a)) { field.setAttribute(a, source.getAttribute(a)); } });
    if (source.id) { field.id = source.id; source.id += "-value"; }
    trigger.disabled = source.disabled || source.readOnly; trigger.setAttribute("aria-haspopup", "dialog"); trigger.setAttribute("aria-expanded", "false");
    source.parentNode.insertBefore(wrap, source);
    source.required = false; source.type = "hidden";
    wrap.append(field, trigger, source);

    function show() {
      var v = source.value, d = day(v), time = hasTime ? (kind === "time" ? v : v.slice(11)).slice(0, 5) : "";
      field.value = [hasDate && d ? two(d.getDate()) + "." + two(d.getMonth() + 1) + "." + d.getFullYear() : "", time].filter(Boolean).join(" ");
      field.setCustomValidity("");
    }
    function allowed(value) { return (!source.min || value >= source.min) && (!source.max || value <= source.max); }
    function set(value) {
      if (source.value === value) { show(); return; }
      source.value = value; show();
      source.dispatchEvent(new Event("input", { bubbles: true })); source.dispatchEvent(new Event("change", { bubbles: true }));
    }
    function typed() {
      var text = field.value.trim(), value = "";
      if (!text) { set(""); return true; }
      if (kind === "date") { value = readDate(text); } else if (kind === "time") { value = readTime(text); } else {
        var cut = /^(.*\S)\s+(\S+)$/.exec(text), d = cut && readDate(cut[1]), h = cut && readTime(cut[2]);
        value = d && h ? d + "T" + h : "";
      }
      if (value && allowed(value)) { set(value); return true; }
      field.setCustomValidity(hasDate ? t("date-bad", "Bitte ein gültiges Datum eingeben") : t("time-bad", "Bitte eine gültige Uhrzeit eingeben"));
      return false;
    }
    // Das eigene Feld meldet nur, was wirklich gilt; halb Getipptes sollen andere Skripte nicht sehen
    field.addEventListener("input", function (e) { e.stopPropagation(); field.setCustomValidity(""); });
    field.addEventListener("change", function (e) { e.stopPropagation(); if (!typed()) { field.reportValidity(); } });

    // ---- Fenster
    var pop = null, shown = null, focus = null;
    function close(back) {
      if (!pop) { return; }
      pop.remove(); pop = null; open = null; trigger.setAttribute("aria-expanded", "false"); wrap.classList.remove("is-open");
      document.removeEventListener("pointerdown", outside, true); document.removeEventListener("scroll", outside, true); window.removeEventListener("resize", outside);
      if (back) { field.focus(); }
    }
    function outside(e) { if (e.type === "resize" || !(e.target instanceof Node) || !wrap.contains(e.target)) { close(false); } }
    function pick(date, time) {
      var old = source.value, d = date || (kind === "both" ? old.slice(0, 10) || iso(new Date()) : ""), h = time || (kind === "both" ? old.slice(11, 16) || "00:00" : "");
      set(kind === "date" ? d : kind === "time" ? h : d + "T" + h);
    }
    function calendar() {
      var box = el("div", "dt-cal"), head = el("div", "dt-head"), prev = button("dt-nav", t("cal-prev", "Voriger Monat"), ICON.left), next = button("dt-nav", t("cal-next", "Nächster Monat"), ICON.right);
      var title = el("b", "dt-title", new Intl.DateTimeFormat(lang, { month: "long", year: "numeric" }).format(shown)); title.id = "dt-title-" + n; title.setAttribute("aria-live", "polite");
      prev.addEventListener("click", function () { turn(-1); }); next.addEventListener("click", function () { turn(1); });
      head.append(prev, title, next);
      var grid = el("div", "dt-grid"), first = new Date(shown.getFullYear(), shown.getMonth(), 1), start = new Date(first), chosen = (hasDate && source.value.slice(0, 10)) || "", now = iso(new Date());
      start.setDate(1 - (first.getDay() + 6) % 7);
      for (var w = 0; w < 7; w++) { grid.appendChild(el("span", "dt-week", new Intl.DateTimeFormat(lang, { weekday: "short" }).format(new Date(2024, 0, 1 + w)).replace(".", ""))); }
      for (var i = 0; i < 42; i++) {
        var d = new Date(start.getFullYear(), start.getMonth(), start.getDate() + i), key = iso(d), b = el("button", "dt-day", String(d.getDate()));
        b.type = "button"; b.setAttribute("data-day", key); b.setAttribute("aria-label", new Intl.DateTimeFormat(lang, { dateStyle: "full" }).format(d));
        b.tabIndex = key === iso(focus) ? 0 : -1;
        if (d.getMonth() !== shown.getMonth()) { b.classList.add("is-out"); }
        if (key === now) { b.classList.add("is-today"); b.setAttribute("aria-current", "date"); }
        if (key === chosen) { b.classList.add("is-on"); b.setAttribute("aria-pressed", "true"); }
        b.disabled = !allowed(kind === "both" ? key + "T12:00" : key);
        grid.appendChild(b);
      }
      grid.addEventListener("click", function (e) {
        var b = e.target.closest("[data-day]"); if (!b) { return; }
        pick(b.getAttribute("data-day"), ""); focus = day(b.getAttribute("data-day"));
        if (kind === "date") { close(true); } else { shown = new Date(focus.getFullYear(), focus.getMonth(), 1); draw(true); }
      });
      box.append(head, grid);
      return box;
    }
    function turn(by) { focus = new Date(shown.getFullYear(), shown.getMonth() + by, 1); shown = new Date(focus); draw(false); }
    function clock() {
      var box = el("div", "dt-clock"), value = (kind === "time" ? source.value : source.value.slice(11)).slice(0, 5) || "", h = value.slice(0, 2), m = value.slice(3, 5);
      [[24, 1, h, function (x) { return x + ":" + (m || "00"); }, t("hour", "Stunde")], [60, 5, m, function (x) { return (h || "00") + ":" + x; }, t("minute", "Minute")]].forEach(function (c) {
        var col = el("div", "dt-col"); col.setAttribute("role", "group"); col.setAttribute("aria-label", c[4]);
        for (var i = 0; i < c[0]; i += c[1]) {
          var b = el("button", "dt-num" + (two(i) === c[2] ? " is-on" : ""), two(i)); b.type = "button"; b.setAttribute("data-num", c[3](two(i))); if (two(i) === c[2]) { b.setAttribute("aria-pressed", "true"); }
          col.appendChild(b);
        }
        box.appendChild(col);
      });
      box.addEventListener("click", function (e) {
        var b = e.target.closest("[data-num]"); if (!b) { return; }
        var minute = b.parentNode === box.lastChild; pick("", b.getAttribute("data-num")); draw(false);
        if (minute && kind === "time") { close(true); }
      });
      return box;
    }
    function draw(keep) {
      var tops = pop ? Array.prototype.map.call(pop.querySelectorAll(".dt-col"), function (c) { return c.scrollTop; }) : [], fresh = !pop;
      if (fresh) { pop = el("div", "dt-pop dt-pop-" + kind); pop.setAttribute("role", "dialog"); pop.setAttribute("aria-label", trigger.getAttribute("aria-label")); pop.addEventListener("keydown", keys); wrap.appendChild(pop); }
      var body = el("div", "dt-body"), foot = el("div", "dt-foot");
      if (hasDate) { body.appendChild(calendar()); }
      if (hasTime) { body.appendChild(clock()); }
      var today = el("button", "btn btn-small", hasDate ? t("today", "Heute") : t("now", "Jetzt")); today.type = "button";
      today.addEventListener("click", function () { var d = new Date(), time = two(d.getHours()) + ":" + two(d.getMinutes()); pick(hasDate ? iso(d) : "", hasTime ? time : ""); close(true); });
      today.disabled = hasDate && !allowed(kind === "both" ? iso(new Date()) + "T12:00" : iso(new Date()));
      foot.appendChild(today);
      if (!field.required) { var clear = el("button", "btn btn-small", t("clear", "Leeren")); clear.type = "button"; clear.addEventListener("click", function () { set(""); close(true); }); foot.appendChild(clear); }
      pop.replaceChildren(body, foot);
      pop.querySelectorAll(".dt-col").forEach(function (c, i) { var on = c.querySelector(".is-on"); c.scrollTop = tops.length ? tops[i] : on ? on.offsetTop - c.clientHeight / 2 + on.offsetHeight / 2 : 0; });
      place();
      if (keep || fresh) { var f = hasDate ? pop.querySelector('[tabindex="0"]') : pop.querySelector(".dt-num.is-on, .dt-num"); if (f) { f.focus({ preventScroll: true }); } }
    }
    // Fest am Fenster, damit keine Karte und kein Dialog etwas abschneidet; nach oben, wenn unten kein Platz ist
    function place() {
      var z = parseFloat(window.getComputedStyle(document.documentElement).zoom) || 1, r = wrap.getBoundingClientRect();
      pop.style.cssText = "position:fixed;left:0;top:0";
      var at = pop.getBoundingClientRect(), up = r.bottom + 6 + at.height > window.innerHeight && r.top > window.innerHeight - r.bottom;
      var left = Math.max(8, Math.min(r.left, window.innerWidth - at.width - 8)), top = Math.max(8, up ? r.top - 6 - at.height : r.bottom + 6);
      pop.style.left = (left - at.left) / z + "px"; pop.style.top = (top - at.top) / z + "px";
    }
    function keys(e) {
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(true); return; }
      if (e.key === "Tab") {
        var all = Array.prototype.filter.call(pop.querySelectorAll("button"), function (b) { return !b.disabled && b.tabIndex >= 0; }), i = all.indexOf(document.activeElement);
        if ((e.shiftKey && i === 0) || (!e.shiftKey && i === all.length - 1)) { e.preventDefault(); all[e.shiftKey ? all.length - 1 : 0].focus(); }
        return;
      }
      var num = e.target.closest(".dt-num");
      if (num && (e.key === "ArrowDown" || e.key === "ArrowUp")) { e.preventDefault(); var to = e.key === "ArrowDown" ? num.nextSibling : num.previousSibling; if (to) { to.focus(); } return; }
      if (num && (e.key === "ArrowRight" || e.key === "ArrowLeft")) { e.preventDefault(); var side = e.key === "ArrowRight" ? num.parentNode.nextSibling : num.parentNode.previousSibling; if (side) { (side.querySelector(".is-on") || side.firstChild).focus(); } return; }
      if (!e.target.closest(".dt-day")) { return; }
      var step = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 }[e.key], d = new Date(focus);
      if (step) { d.setDate(d.getDate() + step); } else if (e.key === "PageUp" || e.key === "PageDown") {
        var by = (e.key === "PageUp" ? -1 : 1) * (e.shiftKey ? 12 : 1), last = new Date(d.getFullYear(), d.getMonth() + by + 1, 0).getDate();
        d = new Date(d.getFullYear(), d.getMonth() + by, Math.min(d.getDate(), last));
      } else { return; }
      e.preventDefault(); focus = d; shown = new Date(d.getFullYear(), d.getMonth(), 1); draw(true);
    }
    function start() {
      if (pop || trigger.disabled) { return; }
      if (field.value.trim()) { typed(); }
      if (open) { open(false); }
      focus = day(source.value) || (source.max && day(source.max) < new Date() ? day(source.max) : new Date());
      shown = new Date(focus.getFullYear(), focus.getMonth(), 1);
      open = close; trigger.setAttribute("aria-expanded", "true"); wrap.classList.add("is-open");
      draw(true);
      window.requestAnimationFrame(function () { document.addEventListener("pointerdown", outside, true); document.addEventListener("scroll", outside, true); window.addEventListener("resize", outside); });
    }
    trigger.addEventListener("click", function () { if (pop) { close(true); } else { start(); } });
    field.addEventListener("keydown", function (e) { if (e.key === "ArrowDown") { e.preventDefault(); start(); } });
    if (source.form) { source.form.addEventListener("reset", function () { window.setTimeout(show); }); }
    show();
  }
  function all(root) {
    if (window.matchMedia("(pointer: coarse)").matches) { return; }
    (root || document).querySelectorAll(KINDS).forEach(enhance);
  }
  document.addEventListener("DOMContentLoaded", function () {
    all();
    document.body.addEventListener("htmx:afterSettle", function () { all(); });
    document.addEventListener("dash-shown", function () { all(); });
  });
})();
