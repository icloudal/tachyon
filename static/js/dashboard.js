/* Übersicht: automatische Aktualisierung und Bearbeiten-Modus (Widgets ziehen, vergrössern, hinzufügen) */
(function () {
  "use strict";

  var COLS = 12, MAX_H = 16, ROW = 44, GAP = 12;

  var PART = { 3: "¼ · ", 4: "⅓ · ", 6: "½ · ", 8: "⅔ · ", 9: "¾ · ", 12: "1/1 · " };  // Anteil an der Breite

  function clamp(v, lo, hi) { return Math.min(hi, Math.max(lo, v)); }

  var TV_REFRESH = 60;

  // ---- Listen passend zur Höhe des Widgets: überzählige Zeilen ausblenden statt innen scrollen
  var COUNTED = ["fix", "hosts", "running", "approvals", "drift", "projects", "chart"];  // hier zählt, was fehlt
  function fit(el) {
    var body = el.querySelector(".dash-body"), old = el.querySelector(".dash-more");
    if (!body) { return; }
    if (old) { old.remove(); }
    el.classList.remove("has-more");
    var rows = Array.prototype.slice.call(body.querySelectorAll("tbody > tr, ul:not(.chart-legend):not(.donut-legend) > li, ol > li, .tl-row:not(.tl-axis)"));
    rows.forEach(function (r) { r.classList.remove("is-over"); });
    if (rows.length < 2 || window.matchMedia("(max-width: 760px)").matches || body.scrollHeight <= body.clientHeight + 1) { return; }
    // «+3» braucht unten eine eigene Zeile, darum vor dem Messen reservieren
    var counted = COUNTED.indexOf(el.getAttribute("data-type")) >= 0, note = body.querySelector(".table-note");
    el.classList.toggle("has-more", counted);
    // Halbieren statt Zeile für Zeile, das spart Layout-Durchläufe
    var lo = 1, hi = rows.length;
    function keep(n) { rows.forEach(function (r, i) { r.classList.toggle("is-over", i >= n); }); return body.scrollHeight <= body.clientHeight + 1; }
    while (lo < hi) { var mid = Math.ceil((lo + hi) / 2); if (keep(mid)) { lo = mid; } else { hi = mid - 1; } }
    keep(lo);
    if (counted) {
      var more = document.createElement("span");
      more.className = "dash-more"; more.textContent = "+" + (rows.length - lo + (note ? parseInt((/\d+/.exec(note.textContent) || ["0"])[0], 10) : 0));
      el.appendChild(more);
    }
  }
  // Hervorheben: die Reihe, das Stück oder der Abschnitt unter der Maus bleibt kräftig, der Rest wird blasser. Legende und
  // Diagramm gehören zusammen; in der Mitte eines Rings steht dann der Wert des Stücks
  function setupFocus() {
    var MARKS = ".donut-arc, .chart-plot .fill, .chart-plot .line, .chart-dots circle, .chart-legend li, .donut-legend li, .kpi-grid > div";
    var widget = null, lit = "";
    function key(el) {
      if (el.hasAttribute("data-g")) { return el.getAttribute("data-g"); }
      var own = /(?:^| )(s\d|st-[a-z]+|tl-(?:ok|mixed|bad)|heat-\d)(?: |$)/.exec(el.getAttribute("class") || "");
      if (own) { return own[1]; }
      var sw = el.querySelector(".sw");
      return sw ? key(sw) : "";
    }
    function clear() {
      if (!widget) { return; }
      widget.classList.remove("is-focus", "is-kind");
      widget.querySelectorAll(".is-hot").forEach(function (el) { el.classList.remove("is-hot"); });
      var mid = widget.querySelector(".donut-rate[data-idle]");
      if (mid) { mid.textContent = mid.getAttribute("data-idle"); mid.removeAttribute("data-idle"); }
      var name = widget.querySelector(".donut-center span[data-idle]");
      if (name) { name.textContent = name.getAttribute("data-idle"); name.removeAttribute("data-idle"); }
      widget = null; lit = "";
    }
    function light(box, id, list) {
      clear();
      widget = box; lit = id;
      list.forEach(function (el) { el.classList.add("is-hot"); });
      box.classList.add("is-focus");
    }
    // Welcher Abschnitt der Zeitachse gehört zu einem Balken oder Punkt?
    function slot(el, n) {
      if (el.tagName === "rect") { return Math.floor((parseFloat(el.getAttribute("x")) + parseFloat(el.getAttribute("width")) / 2) / 1000 * n); }
      return Math.floor(parseFloat(el.getAttribute("cx")) / 100 * n);
    }
    document.addEventListener("pointerover", function (e) {
      var t = e.target, box = t.closest && t.closest(".dash-widget");
      if (!box || e.pointerType === "touch") { clear(); return; }
      var mark = t.closest(".donut-arc, .chart-legend li, .donut-legend li, .kpi-grid > div"), col = t.closest(".trend-hit > a"), row = t.closest(".rank li, .tl-row:not(.tl-axis)");
      var cell = t.closest(".tl-row a, .tl-row i, .heat-row > a, .heat-row > i"), step = t.closest(".heat-scale i");
      var grid = box.querySelector(".tl, .heat");
      if (grid && (step || (mark && mark.closest(".tl")))) {
        // Legende: alle Kästchen dieser Farbe
        var kind = key(step || mark);
        if (widget === box && lit === "k" + kind) { return; }
        light(box, "k" + kind, [step || mark].concat(Array.prototype.slice.call(grid.querySelectorAll(".tl-row, .tl-row ." + kind + ", .heat-row > ." + kind))));
        box.classList.add("is-kind");
      } else if (cell) {
        // Kästchen: seine Zeile und seine Farbe in der Legende
        var kc = key(cell), line = cell.closest(".tl-row"), rows = line ? Array.prototype.indexOf.call(line.parentElement.children, line) : "";
        if (widget === box && lit === "z" + rows + kc) { return; }
        var on = Array.prototype.filter.call(box.querySelectorAll(".chart-legend li, .heat-scale i"), function (el) { return key(el) === kc; });
        light(box, "z" + rows + kc, line ? on.concat(line) : on);
      } else if (mark) {
        var k = key(mark), id = "g" + k;
        if (!k || (widget === box && lit === id)) { return; }
        var same = Array.prototype.filter.call(box.querySelectorAll(MARKS), function (el) { return key(el) === k; });
        // Zähler ohne Stück im Ring (z. B. «Läuft 0») lassen den Ring in Ruhe
        if (mark.matches(".kpi-grid > div") && same.length < 2) { clear(); return; }
        light(box, id, same);
        var arc = box.querySelector(".donut-arc.is-hot[data-tip]"), mid = box.querySelector(".donut-rate");
        if (arc && mid) { mid.setAttribute("data-idle", mid.textContent); mid.textContent = arc.getAttribute("data-tip").split("\n")[1].split(": ").pop(); }
        // Unter der Zahl steht, was sie zählt
        var under = box.querySelector(".donut-center span");
        if (arc && under) { under.setAttribute("data-idle", under.textContent); under.textContent = arc.getAttribute("data-tip").split("\n")[0]; }
      } else if (col) {
        var cols = col.parentElement.children, i = Array.prototype.indexOf.call(cols, col);
        if (widget === box && lit === "c" + i) { return; }
        var hot = Array.prototype.filter.call(box.querySelectorAll(".chart-plot rect.fill, .trend-chart rect, .chart-dots circle, .trend-dots circle"), function (el) { return slot(el, cols.length) === i; });
        // In der Legende bleiben die Reihen kräftig, die in diesem Abschnitt vorkommen
        var marks = (col.getAttribute("data-marks") || "").split(" ");
        box.querySelectorAll(".chart-legend li").forEach(function (li) { if (marks.indexOf(key(li)) >= 0) { hot.push(li); } });
        light(box, "c" + i, hot);
        // Linien und Flächen bleiben sichtbar, nur Balken treten zurück
        if (!hot.some(function (el) { return el.tagName === "rect"; })) { box.classList.remove("is-focus"); }
      } else if (row) {
        if (widget === box && lit === "r" && row.classList.contains("is-hot")) { return; }
        var used = Array.prototype.map.call(row.querySelectorAll("a, i"), key);
        light(box, "r", [row].concat(Array.prototype.filter.call(box.querySelectorAll(".tl .chart-legend li"), function (li) { return used.indexOf(key(li)) >= 0; })));
      } else { clear(); }
    });
    document.addEventListener("pointerleave", clear);
    document.addEventListener("htmx:afterSettle", clear);
    document.addEventListener("dash-shown", clear);
  }

  // Name im aktiven Tab anklicken und ändern: Enter speichert, Esc bricht ab
  function setupRename() {
    document.addEventListener("click", function (e) {
      var tab = e.target.closest("#dash-tabs a[data-rename]");
      if (!tab || document.body.classList.contains("dash-tv") || e.ctrlKey || e.metaKey || e.shiftKey) { return; }
      e.preventDefault();
      var span = tab.querySelector("span"), old = span.textContent, input = document.createElement("input"), done = false;
      input.type = "text"; input.maxLength = 60; input.value = old; input.className = "tab-name"; input.size = Math.max(8, old.length + 1);
      input.setAttribute("aria-label", tab.title);
      tab.hidden = true;
      tab.insertAdjacentElement("afterend", input);
      input.focus(); input.select();
      function close(name) {
        if (done) { return; }
        done = true;
        span.textContent = name; input.remove(); tab.hidden = false; fitTabs(); tab.focus();
      }
      function save() {
        var name = input.value.trim();
        if (done || !name || name === old) { close(old); return; }
        var body = new FormData(); body.append("name", name);
        input.disabled = true;
        fetch(tab.getAttribute("data-rename"), { method: "POST", credentials: "same-origin", body: body,
          headers: { "X-CSRFToken": document.querySelector("input[name=csrfmiddlewaretoken]").value } })
          .then(function (r) {
            if (r.ok) { document.title = document.title.replace(old, name); close(name); return; }
            return r.text().then(function (text) { input.disabled = false; window.alert(r.status === 409 || r.status === 400 ? text : String(r.status)); input.focus(); });
          }).catch(function () { close(old); });
      }
      input.addEventListener("keydown", function (ev) {
        if (ev.key === "Enter") { ev.preventDefault(); save(); } else if (ev.key === "Escape") { ev.preventDefault(); close(old); }
      });
      input.addEventListener("blur", function () { if (!input.disabled) { save(); } });
    });
  }

  // Handy: Zeitraum und Knöpfe hinter einem Schalter, Dashboards als Auswahlliste. Datei laden: gleich nach der Wahl
  function setupPhone() {
    var file = document.querySelector("[data-submit-on-change]");
    if (file) { file.addEventListener("change", function () { if (file.files.length) { file.form.requestSubmit(); } }); }
    var toggle = document.getElementById("dash-actions");
    if (toggle) {
      toggle.addEventListener("click", function () {
        var open = document.querySelector(".dash-head").classList.toggle("is-open");
        toggle.setAttribute("aria-expanded", open ? "true" : "false");
      });
    }
    document.addEventListener("change", function (e) { if (e.target.id === "dash-pick" && e.target.value) { window.location.assign(e.target.value); } });
  }

  // Hinweis am Mauszeiger mit allen Reihen und ihren Farben. Auch im Bearbeiten-Modus und in der Vorschau
  function setupTips() {
    var box = document.createElement("div"), shown = null;
    box.className = "chart-tip"; box.setAttribute("role", "tooltip"); box.hidden = true;
    function hide() { box.hidden = true; shown = null; }
    function fill(el) {
      var lines = el.getAttribute("data-tip").split("\n"), marks = (el.getAttribute("data-marks") || "").split(" ");
      box.replaceChildren();
      lines.forEach(function (text, i) {
        var row = document.createElement("div"), cut = i ? text.lastIndexOf(": ") : -1;
        if (!i && lines.length > 1) { row.className = "tip-title"; }
        if (i && marks[i - 1]) { var sw = document.createElement("i"); sw.className = "sw " + marks[i - 1]; row.appendChild(sw); }
        var name = document.createElement("span");
        name.textContent = cut > 0 ? text.slice(0, cut) : text;
        row.appendChild(name);
        if (cut > 0) { var b = document.createElement("b"); b.textContent = text.slice(cut + 2); row.appendChild(b); }
        box.appendChild(row);
      });
      // Farben des Widgets übernehmen (eigene Leitfarbe)
      var owner = el.closest("[class*=col-]"), col = owner && /(^| )(col-\d)( |$)/.exec(owner.className);
      box.className = "chart-tip" + (col ? " " + col[2] : "");
      (el.closest("dialog") || document.body).appendChild(box);
    }
    function place(x, y) {
      var z = parseFloat(window.getComputedStyle(document.documentElement).zoom) || 1, gap = 14 * z;
      var r = box.getBoundingClientRect();
      var left = x + gap + r.width > window.innerWidth - 8 ? x - gap - r.width : x + gap;
      var top = y + gap + r.height > window.innerHeight - 8 ? y - gap - r.height : y + gap;
      box.style.left = Math.max(8, left) / z + "px"; box.style.top = Math.max(8, top) / z + "px";
    }
    function show(el, x, y) {
      if (el !== shown) { fill(el); shown = el; box.hidden = false; }
      place(x, y);
    }
    document.addEventListener("pointermove", function (e) {
      var el = e.target.closest && e.target.closest(".dash-body [data-tip]");
      if (el && !e.buttons) { show(el, e.clientX, e.clientY); } else if (shown) { hide(); }
    });
    document.addEventListener("focusin", function (e) {
      if (!e.target.matches || !e.target.matches(".dash-body [data-tip]:focus-visible")) { return; }
      var r = e.target.getBoundingClientRect();
      show(e.target, r.left + r.width / 2, r.top + Math.min(r.height / 2, 60));
    });
    document.addEventListener("focusout", hide);
    document.addEventListener("scroll", hide, true);
    document.addEventListener("htmx:afterSettle", function () { if (shown && !shown.isConnected) { hide(); } });
    document.addEventListener("dash-shown", hide);
  }

  // Wandbildschirm: Zeilenhöhe so wählen, dass das Dashboard den Bildschirm füllt und möglichst nichts scrollt
  // Lücken füllen: Widgets nach rechts, links und unten vergrössern, wo sonst nichts steht
  function closeGaps(items, most) {
    var taken = [], rows = 0;
    function free(r, c, h, w) {
      for (var y = r; y < r + h; y++) { for (var x = c; x < c + w; x++) { if (taken[y] && taken[y][x]) { return false; } } }
      return true;
    }
    function take(r, c, h, w) {
      for (var y = r; y < r + h; y++) { taken[y] = taken[y] || []; for (var x = c; x < c + w; x++) { taken[y][x] = true; } }
      rows = Math.max(rows, r + h);
    }
    function order(a, b) { return a.r - b.r || a.c - b.c; }
    // Gleiche Regel wie «grid-auto-flow: row dense»: der erste freie Platz von oben links
    var boxes = items.map(function (i) {
      for (var r = 0; ; r++) { for (var c = 0; c + i.w <= COLS; c++) { if (free(r, c, i.h, i.w)) { take(r, c, i.h, i.w); return { el: i.el, r: r, c: c, w: i.w, h: i.h }; } } }
    });
    boxes.sort(order).forEach(function (b) {
      while (b.c + b.w < COLS && free(b.r, b.c + b.w, b.h, 1)) { take(b.r, b.c + b.w, b.h, 1); b.w++; }
      while (b.c > 0 && free(b.r, b.c - 1, b.h, 1)) { b.c--; take(b.r, b.c, b.h, 1); b.w++; }
    });
    boxes.forEach(function (b) { while (b.h < most && b.r + b.h < rows && free(b.r + b.h, b.c, 1, b.w)) { take(b.r + b.h, b.c, 1, b.w); b.h++; } });
    return boxes.sort(order);
  }
  // In der Ansicht bleibt nichts leer: Widgets wachsen in Lücken hinein, gespeichert wird davon nichts
  function closeView() {
    var grid = document.getElementById("dash-grid");
    if (!grid || grid.classList.contains("is-editing")) { return; }
    var els = Array.prototype.slice.call(grid.querySelectorAll(".dash-widget"));
    els.forEach(function (el) { el.style.gridArea = ""; });
    if (window.getComputedStyle(grid).display !== "grid") { return; }
    function span(v) { return clamp(parseInt(v.replace("span ", ""), 10) || 1, 1, 100); }
    closeGaps(els.map(function (el) { var s = window.getComputedStyle(el); return { el: el, w: Math.min(COLS, span(s.gridColumnEnd === "auto" ? s.gridColumnStart : s.gridColumnEnd)), h: span(s.gridRowEnd === "auto" ? s.gridRowStart : s.gridRowEnd) }; }), Infinity)
      .forEach(function (b) { b.el.style.gridArea = (b.r + 1) + " / " + (b.c + 1) + " / span " + b.h + " / span " + b.w; });
  }
  function bottom() { var bar = document.querySelector(".statusbar"); return (bar ? bar.offsetHeight : 0) + 24; }
  function fillScreen() {
    var grid = document.getElementById("dash-grid");
    if (!grid) { return; }
    grid.style.gridAutoRows = "";
    var tv = document.body.classList.contains("dash-tv");
    // Beim Bearbeiten gilt genau die gewählte Grösse, sonst wächst ein kurzes Dashboard bis zum unteren Rand
    if (grid.classList.contains("is-editing") || window.getComputedStyle(grid).display !== "grid") { return; }
    var rows = window.getComputedStyle(grid).gridTemplateRows.split(" ").length, box = grid.getBoundingClientRect();
    var z = box.width / grid.offsetWidth || 1, free = window.innerHeight / z - (box.top + window.scrollY) / z - (tv ? 28 : bottom());
    var height = Math.floor((free - (rows - 1) * GAP) / rows);
    // Unter 38 Punkten wird es unleserlich: dann lieber normal gross und scrollen
    if (height >= (tv ? 38 : ROW + 1)) { grid.style.gridAutoRows = height + "px"; }
  }
  function fitAll() { closeView(); fillScreen(); document.querySelectorAll(".dash-widget").forEach(fit); }
  function setupFit() {
    var timer;
    if (!document.getElementById("dash-grid")) { return; }
    fitAll();
    if (document.fonts && document.fonts.ready) { document.fonts.ready.then(fitAll); }
    window.addEventListener("resize", function () { window.clearTimeout(timer); timer = window.setTimeout(fitAll, 120); });
    document.addEventListener("htmx:afterSettle", fitAll);
  }

  function setupRefresh() {
    var last = Date.now();
    if (!document.querySelector("#dash-grid[data-refresh]") || !window.htmx) { return; }
    document.addEventListener("dash-shown", function () { last = Date.now(); });
    window.setInterval(function () {
      var grid = document.getElementById("dash-grid"), every = grid ? parseInt(grid.getAttribute("data-refresh") || "0", 10) : 0;
      // Auf dem Wandbildschirm immer aktualisieren, auch wenn das Dashboard es sonst nicht tut
      var wanted = every || (document.body.classList.contains("dash-tv") ? TV_REFRESH : 0);
      if (!wanted || Date.now() - last < wanted * 1000) { return; }
      // Nur wenn die Seite sichtbar ist und gerade niemand etwas bestätigt
      if (document.hidden || document.querySelector("dialog[open]")) { return; }
      last = Date.now();
      window.htmx.trigger(document.getElementById("dash-grid"), "dash-refresh");
    }, 5000);
  }

  // Wandbildschirm: nur Tabs und Widgets, auf Wunsch als Diashow durch alle Dashboards. Mit ?tv=1 oder ?tv=slides startet
  // die Seite direkt so (ohne Vollbild des Browsers). Ein Wechsel tauscht nur den Inhalt: eine neue Seite würde das Vollbild beenden
  function setupTv() {
    if (!document.getElementById("dash-tabs")) { return; }
    var body = document.body, param = (/[?&]tv=(1|slides)(&|$)/.exec(window.location.search) || [])[1];
    var playing = false, shown = Date.now(), loading = false;

    // In der Reihenfolge der Seite, auch wenn ein Teil gerade im Menü «+N» steckt
    function tabs() { return Array.prototype.slice.call(document.querySelectorAll("#dash-tabs a[data-slide]")).sort(function (a, b) { return a.getAttribute("data-i") - b.getAttribute("data-i"); }); }
    function active() { return document.querySelector("#dash-tabs a[aria-current]"); }
    // Dauer aus der Leiste im Vollbild oder aus der Adresse (&sek=20); sonst gilt die Einstellung jedes Dashboards
    var own = parseInt((/[?&]sek=(\d{1,4})(&|$)/.exec(window.location.search) || [])[1] || "0", 10);
    var fixed = own > 0;
    if (!own) { try { own = parseInt(window.localStorage.getItem("tachyon-slide-seconds") || "0", 10) || 0; } catch (e) { own = 0; } }
    if (own) { own = clamp(own, 3, 3600); }
    function seconds(tab) { var set = parseInt(tab.getAttribute("data-slide"), 10); return set > 0 && own ? own : set; }
    function showSeconds() {
      var pick = document.querySelector("[data-tv-secs]");
      if (!pick) { return; }
      if (own && !pick.querySelector('option[value="' + own + '"]')) { pick.add(new Option(own + " s", String(own))); }
      pick.value = String(own);
    }
    document.addEventListener("change", function (e) {
      if (!e.target.matches("[data-tv-secs]")) { return; }
      own = parseInt(e.target.value, 10) || 0; fixed = false;
      try { window.localStorage.setItem("tachyon-slide-seconds", String(own)); } catch (err) { /* privat */ }
      e.target.blur(); shown = Date.now(); progress();
    });
    function play(on) {
      playing = on; shown = Date.now();
      body.classList.toggle("dash-playing", on);
      // Im normalen Fenster verschwindet die Leiste beim Anhalten, im Vollbild bleibt sie zum Fortsetzen
      if (on || !body.classList.contains("dash-tv")) { body.classList.toggle("dash-slides", on); }
      fitTabs();
      progress();
    }
    function set(on) {
      body.classList.toggle("dash-tv", on);
      fitAll();
      window.dispatchEvent(new Event("resize"));
      if (on) { return; }
      play(false);
    }
    function progress() {
      var tab = active();
      if (tab) { tab.style.setProperty("--done", playing ? String(clamp((Date.now() - shown) / (seconds(tab) || 30) / 1000, 0, 1)) : "0"); }
    }
    function show(tab) {
      if (loading || !tab) { return; }
      loading = true;
      fetch(tab.href, { credentials: "same-origin" }).then(function (r) {
        // Sitzung abgelaufen oder nicht mehr geteilt: die normale Seite zeigt, warum
        if (r.redirected || r.status === 404) { window.location.reload(); }
        if (!r.ok || r.redirected) { throw new Error(String(r.status)); }
        return r.text();
      }).then(function (html) {
        var page = new DOMParser().parseFromString(html, "text/html"), old = document.getElementById("dash-grid");
        // Weicher Übergang: ausblenden, tauschen, einblenden. Wer weniger Bewegung eingestellt hat, sieht nur den Wechsel
        var calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
        if (old && !calm) { old.classList.add("is-leaving"); }
        return new Promise(function (done) { window.setTimeout(function () { done({ page: page, calm: calm }); }, old && !calm ? 260 : 0); });
      }).then(function (got) {
        var page = got.page;
        ["dash-tabs", "dash-grid", "dash-head-actions", "dash-pick-box"].forEach(function (id) {
          var now = document.getElementById(id), next = page.getElementById(id);
          if (now && next) { now.replaceWith(document.adoptNode(next)); }
        });
        fitTabs();
        document.title = page.title;
        showSeconds();
        window.history.replaceState(null, "", tab.href + (param ? "?tv=" + param + (fixed ? "&sek=" + own : "") : ""));
        var grid = document.getElementById("dash-grid");
        if (!got.calm) {
          grid.classList.add("is-entering");
          window.setTimeout(function () { grid.classList.remove("is-entering"); }, 600);
        }
        if (window.htmx) { window.htmx.process(grid); window.htmx.trigger(grid, "htmx:afterSettle"); }
        document.dispatchEvent(new Event("dash-shown"));
        window.scrollTo(0, 0);
      }).catch(function () { /* Server kurz nicht erreichbar: das Dashboard stehen lassen und es später wieder versuchen */ })
        .then(function () {
          var stuck = document.querySelector("#dash-grid.is-leaving");
          if (stuck) { stuck.classList.remove("is-leaving"); }
          loading = false; shown = Date.now(); progress();
        });
    }
    // Im normalen Fenster wartet die Diashow, solange jemand liest, wählt oder schreibt
    function busy() {
      if (document.querySelector("dialog[open], .tab-name, .range-pick[open], .tab-more[open]")) { return true; }
      return !body.classList.contains("dash-tv") && !!document.querySelector("#dash-grid:hover");
    }
    function step(by) {
      var all = tabs(), slides = all.filter(function (t) { return seconds(t) > 0; }), i = all.indexOf(active());
      var next = by > 0 ? slides.filter(function (t) { return all.indexOf(t) > i; })[0] || slides[0]
        : slides.filter(function (t) { return all.indexOf(t) < i; }).pop() || slides[slides.length - 1];
      if (next && next !== active()) { show(next); } else { shown = Date.now(); }
    }

    document.addEventListener("click", function (e) {
      var btn = e.target.closest("[data-tv]"), tab = e.target.closest("#dash-tabs a[data-slide]");
      if (tab && body.classList.contains("dash-tv") && !e.ctrlKey && !e.metaKey && !e.shiftKey) { e.preventDefault(); show(tab); return; }
      if (!btn) { return; }
      var what = btn.getAttribute("data-tv");
      if (what === "pause") { play(!playing); return; }
      if (what === "off") {
        if (document.fullscreenElement) { document.exitFullscreen(); } else { param = ""; set(false); }
        return;
      }
      set(true);
      btn.blur();
      if (document.documentElement.requestFullscreen) { document.documentElement.requestFullscreen().catch(function () {}); }
    });
    document.addEventListener("fullscreenchange", function () { if (!document.fullscreenElement) { set(false); } });
    document.addEventListener("keydown", function (e) {
      if (!body.classList.contains("dash-tv")) { return; }
      if (e.target.closest("input, select")) { return; }
      if (e.key === "Escape" && !document.fullscreenElement) { set(false); }
      else if (e.key === "ArrowRight") { step(1); }
      else if (e.key === "ArrowLeft") { step(-1); }
      else if (e.key === " " && !e.target.closest("button, a, select") && document.querySelector("[data-tv=pause]")) { e.preventDefault(); play(!playing); }
    });
    window.setInterval(function () {
      if (!playing || loading || document.hidden) { return; }
      if (busy()) { shown += 250; return; }
      progress();
      if (Date.now() - shown >= (seconds(active()) || 30) * 1000) { step(1); }
    }, 250);
    showSeconds();
    if (param) { set(true); play(param === "slides"); }
    fitTabs();
    if (document.fonts && document.fonts.ready) { document.fonts.ready.then(fitTabs); }
    window.addEventListener("resize", fitTabs);
    document.addEventListener("click", function (e) { document.querySelectorAll(".tab-more[open]").forEach(function (d) { if (!d.contains(e.target)) { d.open = false; } }); });
    document.addEventListener("keydown", function (e) { var d = document.querySelector(".tab-more[open]"); if (e.key === "Escape" && d) { d.open = false; d.querySelector("summary").focus(); } });
  }

  // Viele Dashboards: die Tabs bleiben auf einer Zeile, was nicht passt, kommt ins Menü «+N». Das gezeigte ist immer sichtbar
  function fitTabs() {
    var nav = document.querySelector("#dash-tabs nav");
    if (!nav || !nav.offsetParent) { return; }
    var plus = nav.querySelector(".dash-tab-new"), old = nav.querySelector(".tab-more");
    if (old && old.open) { return; }
    var all = Array.prototype.slice.call(nav.querySelectorAll("a[data-slide]"));
    all.forEach(function (a, i) { if (!a.hasAttribute("data-i")) { a.setAttribute("data-i", i); } });
    all.sort(function (a, b) { return a.getAttribute("data-i") - b.getAttribute("data-i"); });
    all.forEach(function (a) { nav.insertBefore(a, plus); });
    if (old) { old.remove(); }
    var room = nav.clientWidth - plus.offsetWidth - 1, widths = all.map(function (a) { return a.offsetWidth; });
    if (widths.reduce(function (x, y) { return x + y; }, 0) <= room) { return; }
    var more = document.createElement("details"), head = document.createElement("summary"), list = document.createElement("div");
    more.className = "tab-more"; head.setAttribute("aria-label", nav.getAttribute("data-more")); head.title = nav.getAttribute("data-more");
    more.append(head, list);
    head.textContent = "+" + all.length;
    nav.insertBefore(more, plus);
    room -= more.offsetWidth;
    var current = all.findIndex(function (a) { return a.hasAttribute("aria-current"); });
    if (current >= 0) { room -= widths[current]; }
    var full = false, hidden = 0;
    all.forEach(function (a, i) {
      if (i === current) { return; }
      if (!full && widths[i] <= room) { room -= widths[i]; return; }
      full = true; hidden++;
      list.appendChild(a);
    });
    head.textContent = "+" + hidden;
    if (hidden > 10) {
      var find = document.createElement("input");
      find.type = "search"; find.placeholder = nav.getAttribute("data-filter"); find.setAttribute("aria-label", find.placeholder);
      find.addEventListener("input", function () {
        var q = find.value.trim().toLowerCase();
        list.querySelectorAll("a").forEach(function (a) { a.classList.toggle("is-off", q !== "" && a.textContent.toLowerCase().indexOf(q) < 0); });
      });
      list.prepend(find);
      more.addEventListener("toggle", function () { if (more.open) { find.focus(); } });
    }
  }

  function setupEditor() {
    var form = document.getElementById("dash-form");
    var grid = document.getElementById("dash-grid");
    if (!form || !grid) { return; }
    var addDialog = document.getElementById("dash-add");
    var setDialog = document.getElementById("dash-settings");
    var token = form.querySelector("input[name=csrfmiddlewaretoken]").value;
    var dirty = false, leaving = false, current = null;
    // «Als Dashboard-Farbe» gilt sofort
    var tone = form.querySelector("[name=color]");
    if (tone) { tone.addEventListener("change", function () { grid.className = grid.className.replace(/\bcol-\d\b/, "col-" + tone.value); }); }
    grid.querySelectorAll(".dash-body a, .dash-body button, .dash-body input").forEach(function (f) { f.tabIndex = -1; });

    function widgets() { return Array.prototype.slice.call(grid.querySelectorAll(".dash-widget")); }
    function num(el, name) { return parseInt(el.getAttribute(name), 10); }

    function resize(el, w, h) {
      w = clamp(w, num(el, "data-min-w"), COLS);
      h = clamp(h, num(el, "data-min-h"), MAX_H);
      if (w === num(el, "data-w") && h === num(el, "data-h")) { return; }
      setSize(el, w, h);
      dirty = true;
    }
    function setSize(el, w, h) {
      el.classList.remove("dw-" + el.getAttribute("data-w"), "dh-" + el.getAttribute("data-h"));
      el.classList.add("dw-" + w, "dh-" + h);
      el.setAttribute("data-w", w); el.setAttribute("data-h", h);
      fit(el);
    }

    function fetchWidget(values) {
      var body = new FormData();
      Object.keys(values).forEach(function (k) { body.append(k, k === "opts" ? JSON.stringify(values[k]) : values[k]); });
      return fetch(form.getAttribute("data-widget-url"), { method: "POST", credentials: "same-origin", headers: { "X-CSRFToken": token }, body: body })
        .then(function (r) { if (!r.ok) { throw new Error(String(r.status)); } return r.text(); })
        .then(function (html) {
          var box = document.createElement("template");
          box.innerHTML = html.trim();
          var el = box.content.firstElementChild;
          el.querySelectorAll(".dash-body a, .dash-body button, .dash-body input").forEach(function (f) { f.tabIndex = -1; });
          return el;
        });
    }

    // ---- Rückgängig: jede Änderung merkt sich Reihenfolge und Grösse der Widgets; entfernte Elemente bleiben so erhalten
    var history = [], at = -1;
    function commit() {
      var now = widgets().map(function (el) { return { el: el, w: num(el, "data-w"), h: num(el, "data-h") }; });
      var last = history[at];
      if (last && last.length === now.length && now.every(function (x, i) { return x.el === last[i].el && x.w === last[i].w && x.h === last[i].h; })) { return; }
      history = history.slice(Math.max(0, at - 49), at + 1);
      history.push(now); at = history.length - 1;
      showHistory();
    }
    function showHistory() {
      form.querySelector("[data-dash=undo]").disabled = at <= 0;
      form.querySelector("[data-dash=redo]").disabled = at >= history.length - 1;
    }
    function go(step) {
      if (!history[at + step]) { return; }
      at += step;
      widgets().forEach(function (el) { el.remove(); });
      var empty = grid.querySelector(".dash-empty");
      if (empty && history[at].length) { empty.remove(); }
      history[at].forEach(function (x) { grid.appendChild(x.el); setSize(x.el, x.w, x.h); });
      dirty = true;
      showHistory(); fitAll();
    }

    function load(values, replace, after) {
      return fetchWidget(values)
        .then(function (el) {
          if (replace) { replace.replaceWith(el); } else {
            var empty = grid.querySelector(".dash-empty");
            if (empty) { empty.remove(); }
            if (after) { after.insertAdjacentElement("afterend", el); } else { grid.appendChild(el); }
            el.scrollIntoView({ block: "nearest" });
          }
          resize(el, num(el, "data-w"), num(el, "data-h"));
          dirty = true;
          if (window.htmx) { window.htmx.process(el); window.htmx.trigger(el, "htmx:afterSettle"); }
          commit();
          return el;
        })
        .catch(function () { window.alert(form.getAttribute("data-failed")); });
    }

    function values(el) {
      return { type: el.getAttribute("data-type"), w: num(el, "data-w"), h: num(el, "data-h"), title: el.getAttribute("data-title"),
        project: el.getAttribute("data-project"), text: el.getAttribute("data-text"), period: el.getAttribute("data-period"),
        opts: JSON.parse(el.getAttribute("data-opts") || "{}") };
    }

    // Nur auf Knopfdruck: beim Bearbeiten gilt sonst immer die gewählte Grösse
    function fillGaps() {
      closeGaps(widgets().map(function (el) { return { el: el, w: num(el, "data-w"), h: num(el, "data-h") }; }), MAX_H)
        .forEach(function (b) { grid.appendChild(b.el); resize(b.el, b.w, b.h); });
      dirty = true;
      fitAll(); commit();
    }

    // ---- Verschieben mit Maus, Finger oder Stift
    function scroller() {
      for (var el = grid.parentElement; el; el = el.parentElement) {
        if (/(auto|scroll)/.test(window.getComputedStyle(el).overflowY) && el.scrollHeight > el.clientHeight) { return el; }
      }
      return document.scrollingElement;
    }
    function startMove(e, el) {
      var box = scroller(), ghost = document.createElement("div"), x = e.clientX, y = e.clientY, timer;
      ghost.className = "dash-ghost";
      ghost.textContent = el.querySelector("h2").textContent;
      document.body.appendChild(ghost);
      el.classList.add("is-moving");
      document.body.classList.add("dash-dragging");
      var z = scale();
      function place() {
        ghost.style.transform = "translate(" + (x / z + 12) + "px," + (y / z + 12) + "px)";
        var over = document.elementFromPoint(x, y);
        var target = over && over.closest(".dash-widget");
        if (!target || target === el || !grid.contains(target)) { return; }
        var r = target.getBoundingClientRect(), m = el.getBoundingClientRect();
        // Neben dem Ziel zählt links oder rechts, sonst oben oder unten
        var beside = Math.abs(r.top - m.top) < 8 || r.width < grid.clientWidth * 0.9;
        var after = beside ? x > r.left + r.width / 2 : y > r.top + r.height / 2;
        var ref = after ? target.nextElementSibling : target;
        if (ref !== el && !(ref === null && grid.lastElementChild === el) && el.nextElementSibling !== ref) {
          grid.insertBefore(el, ref); dirty = true;
        }
      }
      function move(ev) { x = ev.clientX; y = ev.clientY; place(); }
      timer = window.setInterval(function () {
        var r = box === document.scrollingElement ? { top: 0, bottom: window.innerHeight } : box.getBoundingClientRect();
        var d = y < r.top + 50 ? -14 : y > r.bottom - 50 ? 14 : 0;
        if (d) { box.scrollTop += d; place(); }
      }, 16);
      drag(e, move, function () {
        window.clearInterval(timer); ghost.remove();
        el.classList.remove("is-moving"); document.body.classList.remove("dash-dragging"); fitAll(); commit();
      });
      place();
    }

    // Mauswege sind in Bildschirmpunkten, das Raster in CSS-Punkten: auf grossen Bildschirmen ist die Seite vergrössert
    function scale() { return grid.getBoundingClientRect().width / grid.offsetWidth || 1; }

    function startResize(e, el, axis) {
      var box = scroller(), top0 = box.scrollTop, x0 = e.clientX, y0 = e.clientY, x = x0, y = y0, z = scale();
      var w0 = num(el, "data-w"), h0 = num(el, "data-h"), col = (grid.clientWidth + GAP) / COLS, timer;
      function apply() {
        var dx = axis === "y" ? 0 : (x - x0) / z, dy = axis === "x" ? 0 : (y - y0) / z + (box.scrollTop - top0);
        resize(el, w0 + Math.round(dx / col), h0 + Math.round(dy / (ROW + GAP)));
        el.setAttribute("data-size", (PART[num(el, "data-w")] || "") + el.getAttribute("data-w") + " × " + el.getAttribute("data-h"));
      }
      el.classList.add("is-sizing");
      document.body.classList.add("dash-sizing");
      apply();
      drag(e, function (ev) { x = ev.clientX; y = ev.clientY; apply(); }, function () {
        window.clearInterval(timer);
        el.classList.remove("is-sizing"); el.removeAttribute("data-size"); document.body.classList.remove("dash-sizing"); fitAll(); commit();
      });
      // Am unteren Rand scrollt die Seite mit, damit ein Widget höher als das Fenster werden kann
      timer = window.setInterval(function () {
        if (axis !== "x" && y > window.innerHeight - 60 && num(el, "data-h") < MAX_H) { box.scrollTop += 10; apply(); }
      }, 16);
    }

    function drag(e, onMove, onEnd) {
      e.preventDefault();
      function end() {
        window.removeEventListener("pointermove", onMove);
        window.removeEventListener("pointerup", end);
        window.removeEventListener("pointercancel", end);
        onEnd();
      }
      window.addEventListener("pointermove", onMove);
      window.addEventListener("pointerup", end);
      window.addEventListener("pointercancel", end);
    }

    grid.addEventListener("pointerdown", function (e) {
      if (e.button !== 0) { return; }
      var el = e.target.closest(".dash-widget");
      if (!el) { return; }
      var handle = e.target.closest(".dash-resize");
      if (handle) { startResize(e, el, handle.getAttribute("data-axis")); return; }
      if (e.target.closest(".card-head") && !e.target.closest(".dash-tools, .info-tip")) {
        el.querySelector(".dash-grip").focus({ preventScroll: true });
        startMove(e, el);
      }
    });

    // ---- Tastatur: Pfeile verschieben, Umschalt und Pfeile ändern die Grösse
    grid.addEventListener("keydown", function (e) {
      var grip = e.target.closest(".dash-grip");
      if (!grip || e.key.indexOf("Arrow") !== 0) { return; }
      e.preventDefault();
      var el = grip.closest(".dash-widget");
      if (e.shiftKey) {
        resize(el, num(el, "data-w") + (e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0),
          num(el, "data-h") + (e.key === "ArrowDown" ? 1 : e.key === "ArrowUp" ? -1 : 0));
      } else if (e.key === "ArrowLeft" || e.key === "ArrowUp") {
        if (el.previousElementSibling) { grid.insertBefore(el, el.previousElementSibling); dirty = true; }
      } else if (el.nextElementSibling) { grid.insertBefore(el.nextElementSibling, el); dirty = true; }
      fitAll(); commit();
      grip.focus();
      el.scrollIntoView({ block: "nearest" });
    });

    // Im Bearbeiten-Modus zeigen Diagramme ihre Werte, aber Links und Knöpfe darin tun nichts
    document.addEventListener("click", function (e) {
      if (e.target.closest(".dash-body a, .dash-body button, .dash-body input")) { e.preventDefault(); e.stopPropagation(); }
    }, true);

    // ---- Knöpfe
    document.addEventListener("click", function (e) {
      var btn = e.target.closest("[data-dash]");
      if (!btn) { return; }
      var action = btn.getAttribute("data-dash"), el = btn.closest(".dash-widget");
      if (action === "add") { addDialog.showModal(); }
      else if (action === "fill") { fillGaps(); }
      else if (action === "close") { btn.closest("dialog").close(); }
      else if (action === "remove") { el.remove(); dirty = true; fitAll(); commit(); }
      else if (action === "copy") { load(values(el), null, el); }
      else if (action === "undo") { go(-1); }
      else if (action === "redo") { go(1); }
      else if (action === "cancel") { if (dirty && !window.confirm(form.getAttribute("data-leave"))) { e.preventDefault(); } else { leaving = true; } }
      else if (action === "settings") {
        current = el;
        var v = values(el), type = v.type;
        document.getElementById("dash-settings-title").textContent = el.getAttribute("data-name");
        var title = document.getElementById("ds-title");
        title.value = v.title; title.placeholder = el.getAttribute("data-name");
        document.getElementById("ds-project").value = v.project;
        document.getElementById("ds-text").value = v.text;
        var timeless = ["running", "drift", "schedules", "approvals", "projects", "note"].indexOf(type) >= 0;
        setDialog.querySelector("[data-for=text]").hidden = type !== "note";
        setDialog.querySelector("[data-for=project]").hidden = type === "note";
        setDialog.querySelector("[data-for=period]").hidden = timeless;
        document.getElementById("ds-period").value = v.period;
        setDialog.querySelectorAll("[data-for=chart]").forEach(function (row) { row.hidden = type !== "chart"; });
        setDialog.classList.toggle("is-wide", type === "chart");
        if (type === "chart") {
          setDialog.querySelectorAll("[data-opt]").forEach(function (f) { var o = v.opts[f.getAttribute("data-opt")]; f.value = o === null || o === undefined ? "" : o; });
          fitOptions();
        }
        // Die eigenen Auswahlfelder (tachyon.js) zeigen den neuen Wert erst nach einem change-Ereignis
        setDialog.querySelectorAll("select").forEach(function (f) { f.dispatchEvent(new Event("change", { bubbles: true })); });
        setDialog.returnValue = "";
        setDialog.showModal();
        previewBox.style.height = clamp(v.h * (ROW + GAP) - GAP, 220, 460) + "px";
        preview();
      }
    });
    addDialog.querySelector(".dash-catalog").addEventListener("click", function (e) {
      var b = e.target.closest("button[data-type]");
      if (!b) { return; }
      addDialog.close();
      load({ type: b.getAttribute("data-type"), w: b.getAttribute("data-w"), h: b.getAttribute("data-h"), opts: JSON.parse(b.getAttribute("data-opts") || "{}"),
        title: b.getAttribute("data-name") || "" })
        .then(function (el) { if (el && b.hasAttribute("data-open")) { el.querySelector("[data-dash=settings]").click(); } });
    });
    // Suche und Themen im Katalog; Themen ohne Treffer verschwinden
    var find = document.getElementById("dash-filter"), topic = "";
    function filterCatalog() {
      var q = find.value.trim().toLowerCase(), hits = 0;
      addDialog.querySelector(".is-main").hidden = q !== "" || topic !== "";
      addDialog.querySelectorAll(".dash-catalog section").forEach(function (sec) {
        var any = false, inTopic = !topic || sec.getAttribute("data-topic") === topic;
        var all = q === "" || sec.querySelector("h3").firstChild.textContent.toLowerCase().indexOf(q) >= 0;
        sec.querySelectorAll("button").forEach(function (b) {
          b.hidden = !all && b.textContent.toLowerCase().indexOf(q) < 0;
          if (!b.hidden) { any = true; }
        });
        sec.hidden = !inTopic || !any;
        if (!sec.hidden) { hits++; }
      });
      document.getElementById("dash-none").hidden = hits > 0;
    }
    find.addEventListener("input", filterCatalog);
    addDialog.querySelector(".seg").addEventListener("click", function (e) {
      var b = e.target.closest("button");
      if (!b) { return; }
      topic = b.getAttribute("data-topic");
      this.querySelectorAll("button").forEach(function (x) { x.classList.toggle("on", x === b); x.setAttribute("aria-pressed", x === b ? "true" : "false"); });
      filterCatalog();
      addDialog.querySelector(".dash-catalog").scrollTop = 0;
    });
    // Nur Felder zeigen, die zur Darstellung passen
    function fitOptions() {
      var visual = document.getElementById("ds-visual").value, group = document.getElementById("ds-group");
      var grouped = ["number", "gauge", "heatmap"].indexOf(visual) < 0;
      setDialog.querySelector("[data-need=group]").hidden = !grouped;
      setDialog.querySelector("[data-need=top]").hidden = !grouped || !group.value || group.value === "status";
      setDialog.querySelectorAll("[data-need=limit]").forEach(function (f) { f.hidden = visual !== "number" && visual !== "gauge"; });
      var lines = visual === "line" || visual === "area";
      function need(name, on) { setDialog.querySelectorAll("[data-need=" + name + "]").forEach(function (f) { f.hidden = !on; }); }
      need("line", lines);
      need("legend", lines || visual === "bars" || visual === "donut");
      need("style", visual !== "table" && visual !== "timeline");
      var must = ["ranking", "donut", "timeline", "table"].indexOf(visual) >= 0;
      group.options[0].disabled = must;
      if (must && !group.value) { group.value = "template"; group.dispatchEvent(new Event("change", { bubbles: true })); }
    }
    document.getElementById("ds-visual").addEventListener("change", fitOptions);
    document.getElementById("ds-group").addEventListener("change", fitOptions);
    function readOptions() {
      var out = {};
      setDialog.querySelectorAll("[data-opt]").forEach(function (f) { out[f.getAttribute("data-opt")] = f.value; });
      return out;
    }
    function chosen() {
      var type = current.getAttribute("data-type");
      return { type: type, w: num(current, "data-w"), h: num(current, "data-h"),
        title: document.getElementById("ds-title").value, project: document.getElementById("ds-project").value, text: document.getElementById("ds-text").value,
        period: document.getElementById("ds-period").value, opts: type === "chart" ? readOptions() : {} };
    }
    // Vorschau: kurz nach der letzten Eingabe, nur die neueste Antwort zählt
    var previewBox = document.getElementById("ds-preview"), previewTimer, previewNo = 0;
    function preview() {
      var no = ++previewNo;
      fetchWidget(chosen()).then(function (el) {
        if (no !== previewNo || !setDialog.open) { return; }
        previewBox.className = (/\bcol-\d\b/.exec(grid.className) || [""])[0];
        previewBox.replaceChildren(el);
        fit(el);
        if (window.htmx) { window.htmx.trigger(el, "htmx:afterSettle"); }
      }).catch(function () { if (no === previewNo) { previewBox.replaceChildren(); } });
    }
    function previewSoon() {
      if (!setDialog.open) { return; }
      window.clearTimeout(previewTimer);
      previewTimer = window.setTimeout(preview, 250);
    }
    setDialog.addEventListener("input", previewSoon);
    setDialog.addEventListener("change", previewSoon);
    setDialog.addEventListener("close", function () {
      window.clearTimeout(previewTimer);
      previewNo++; previewBox.replaceChildren();
      if (setDialog.returnValue === "ok" && current) { load(chosen(), current); }
    });

    document.addEventListener("keydown", function (e) {
      if (!(e.ctrlKey || e.metaKey) || e.altKey || document.querySelector("dialog[open]") || e.target.closest("input, textarea, select")) { return; }
      var key = e.key.toLowerCase();
      if (key === "z") { e.preventDefault(); go(e.shiftKey ? 1 : -1); } else if (key === "y") { e.preventDefault(); go(1); }
    });
    // Einstellungen: Klick daneben oder Esc schliesst, ein Fehler darin öffnet
    var options = form.querySelector(".dash-options");
    options.open = !!options.querySelector(".errorlist");
    document.addEventListener("click", function (e) { if (options.open && !options.contains(e.target) && e.target.isConnected) { options.open = false; } });
    document.addEventListener("keydown", function (e) { if (e.key === "Escape" && options.open) { options.open = false; options.querySelector("summary").focus(); } });
    commit();

    form.addEventListener("input", function () { dirty = true; });
    form.addEventListener("submit", function () {
      form.querySelector("input[name=layout]").value = JSON.stringify(widgets().map(values));
      leaving = true;
    });
    var del = document.getElementById("dash-delete");
    if (del) { del.addEventListener("submit", function () { leaving = true; }); }
    window.addEventListener("beforeunload", function (e) { if (dirty && !leaving) { e.preventDefault(); } });
  }

  document.addEventListener("DOMContentLoaded", function () { setupFit(); setupTips(); setupFocus(); setupPhone(); setupRename(); setupRefresh(); setupTv(); setupEditor(); });
})();
