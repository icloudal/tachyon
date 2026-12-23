/* Übersicht: automatische Aktualisierung und Bearbeiten-Modus (Widgets ziehen, vergrössern, hinzufügen) */
(function () {
  "use strict";

  var COLS = 24, MAX_H = 40, ROW = 16, GAP = 12;
  var SLOT_W = 3, SLOT_H = 4;  // kleinstes Widget (Zahl)

  var PART = { 3: "⅛ · ", 4: "⅙ · ", 6: "¼ · ", 8: "⅓ · ", 12: "½ · ", 16: "⅔ · ", 18: "¾ · ", 24: "1/1 · " };  // Anteil an der Breite

  function word(key, fallback) {
    var el = document.getElementById("i18n");
    return (el && el.getAttribute("data-" + key)) || fallback;
  }

  function clamp(v, lo, hi) { return Math.min(hi, Math.max(lo, v)); }

  var TV_REFRESH = 60;

  // ---- Listen passend zur Höhe des Widgets: überzählige Zeilen ausblenden statt innen scrollen
  var COUNTED = ["fix", "hosts", "running", "approvals", "drift", "projects", "cards", "chart"];  // hier zählt, was fehlt
  // Punkte nur, wenn jeder genug Abstand hat, sonst verdecken sie die Linie. Beschriftungen, die sich berühren, weglassen
  function tidy(body) {
    body.querySelectorAll(".trend-dots, .chart-dots").forEach(function (box) {
      var xs = Array.prototype.map.call(box.querySelectorAll("circle"), function (c) { return parseFloat(c.getAttribute("cx")); });
      var steps = xs.filter(function (x, i) { return xs.indexOf(x) === i; }).length;
      box.classList.toggle("is-dense", steps > 1 && box.getBoundingClientRect().width / steps < 34);
    });
    // Legende auf mehreren Zeilen nimmt in einem kleinen Widget dem Diagramm den Platz weg: dann nur im Tooltip
    var legend = body.querySelector(".chart-legend");
    if (legend) {
      legend.classList.remove("is-off");
      var li = legend.querySelectorAll("li"), many = li.length && li[li.length - 1].offsetTop - li[0].offsetTop > 4;
      legend.classList.toggle("is-off", !!many && !body.closest(".lg-right") && legend.offsetHeight > body.clientHeight * (body.clientHeight < 200 ? 0.17 : 0.3));
    }
    body.querySelectorAll(".trend-axis").forEach(function (axis) {
      var all = Array.prototype.slice.call(axis.children), left = Infinity;
      all.forEach(function (s) { s.classList.remove("is-tight"); });
      function ink(s) { var r = document.createRange(); r.selectNodeContents(s); return r.getBoundingClientRect(); }
      all.reverse().forEach(function (s) {
        if (!s.textContent.trim() || window.getComputedStyle(s).visibility === "hidden") { return; }
        var r = ink(s);
        if (r.right > left - 6) { s.classList.add("is-tight"); } else { left = r.left; }
      });
    });
  }
  // Listen, in denen man innen scrollen kann. Diagramme und Verläufe nicht: dort gehören Achse und Legende ins Bild
  var LISTS = ["fix", "hosts", "recent", "running", "templates", "slow", "drift", "schedules", "approvals", "cards", "projects"];
  function scrolls(el) {
    if (document.body.classList.contains("dash-tv")) { return false; }  // am Wandbildschirm scrollt niemand
    return LISTS.indexOf(el.getAttribute("data-type")) >= 0 || el.classList.contains("is-v-table") || el.classList.contains("is-v-ranking");
  }
  function atEnd(body) { body.parentNode.classList.toggle("is-end", body.scrollTop + body.clientHeight >= body.scrollHeight - 2); }
  function fit(el) {
    var body = el.querySelector(".dash-body"), old = el.querySelector(".dash-more");
    if (!body) { return; }
    var name = el.querySelector(".card-head h2");
    body.querySelectorAll(".dash-table td").forEach(function (c) { if (c.scrollWidth > c.clientWidth + 1) { c.title = c.textContent.trim().replace(/\s+/g, " "); } });
    if (name) { if (name.scrollWidth > name.clientWidth + 1) { name.title = name.textContent.trim(); } else { name.removeAttribute("title"); } }
    tidy(body);
    if (old) { old.remove(); }
    var top = body.scrollTop;
    el.classList.remove("has-more", "is-all", "is-scroll");
    var rows = Array.prototype.slice.call(body.querySelectorAll("tbody > tr, ul:not(.chart-legend):not(.donut-legend) > li, ol > li, .tl-row:not(.tl-axis)"));
    rows.forEach(function (r) { r.classList.remove("is-over"); });
    if (rows.length < 2 || window.matchMedia("(max-width: 760px)").matches) { return; }
    var counted = COUNTED.indexOf(el.getAttribute("data-type")) >= 0, note = body.querySelector(".table-note");
    var clear = !note || rows[rows.length - 1].getBoundingClientRect().bottom <= note.getBoundingClientRect().top + 1;
    if (clear && body.scrollHeight <= body.clientHeight + 1) { return; }
    if (scrolls(el)) {
      el.classList.add("is-scroll");
      body.scrollTop = top;
      if (!body._ends) { body._ends = true; body.addEventListener("scroll", function () { atEnd(body); }, { passive: true }); }
      atEnd(body);
      return;
    }
    // «+3» braucht unten eine eigene Zeile, darum vor dem Messen reservieren
    el.classList.toggle("has-more", counted);
    // Halbieren statt Zeile für Zeile, das spart Layout-Durchläufe
    var lo = 1, hi = rows.length;
    function keep(n) {
      rows.forEach(function (r, i) { r.classList.toggle("is-over", i >= n); });
      if (body.scrollHeight > body.clientHeight + 1) { return false; }
      // Zeilen dürfen auch nicht in den Platz ragen, der für «+3» frei bleibt
      var b = body.getBoundingClientRect(), z = b.width / body.offsetWidth || 1, last = rows[n - 1].getBoundingClientRect();
      return !counted || last.bottom <= b.bottom - (parseFloat(window.getComputedStyle(body).paddingBottom) - 6) * z;
    }
    while (lo < hi) { var mid = Math.ceil((lo + hi) / 2); if (keep(mid)) { lo = mid; } else { hi = mid - 1; } }
    keep(lo);
    if (counted) {
      var left = rows.length - lo + (note ? parseInt((/\d+/.exec(note.textContent) || ["0"])[0], 10) : 0);
      var more = document.createElement("button");
      more.type = "button"; more.className = "dash-more";
      more.textContent = word(left === 1 ? "more-one" : "more-many", "{n} weitere").replace("{n}", left);
      // Alle Zeilen zeigen, das Widget scrollt dann innen; nochmals klicken stellt es zurück
      more.addEventListener("click", function () {
        if (el.classList.contains("is-all")) { fit(el); return; }
        rows.forEach(function (r) { r.classList.remove("is-over"); });
        el.classList.add("is-all");
        more.textContent = word("more-less", "Weniger");
      });
      var legend = body.querySelector(".tl > .chart-legend");
      more.classList.toggle("is-left", !!legend && !legend.offsetParent);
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
    // Gewählter Platz, sonst wie «grid-auto-flow: row dense» der erste freie von oben links
    var boxes = items.map(function (i) {
      if (i.x >= 0) { take(i.y, i.x, i.h, i.w); return { el: i.el, r: i.y, c: i.x, w: i.w, h: i.h }; }
      for (var r = 0; ; r++) { for (var c = 0; c + i.w <= COLS; c++) { if (free(r, c, i.h, i.w)) { take(r, c, i.h, i.w); return { el: i.el, r: r, c: c, w: i.w, h: i.h }; } } }
    });
    if (most === 0) { return boxes; }
    boxes.sort(order).forEach(function (b) {
      while (b.c + b.w < COLS && free(b.r, b.c + b.w, b.h, 1)) { take(b.r, b.c + b.w, b.h, 1); b.w++; }
      while (b.c > 0 && free(b.r, b.c - 1, b.h, 1)) { b.c--; take(b.r, b.c, b.h, 1); b.w++; }
    });
    boxes.forEach(function (b) { while (b.h < most && b.r + b.h < rows && free(b.r + b.h, b.c, 1, b.w)) { take(b.r + b.h, b.c, 1, b.w); b.h++; } });
    return boxes.sort(order);
  }
  // Ansicht: jedes Widget an seinem Platz. Nur ohne festen Platz oder auf schmalen Fenstern wachsen sie in Lücken hinein
  var READABLE = 52;  // so viele Punkte braucht eine Spalte der kleinsten Breite
  function closeView() {
    var grid = document.getElementById("dash-grid");
    if (!grid || grid.classList.contains("is-editing")) { return; }
    var els = Array.prototype.slice.call(grid.querySelectorAll(".dash-widget"));
    els.forEach(function (el) { el.style.gridArea = ""; });
    if (window.getComputedStyle(grid).display !== "grid") { return; }
    function span(v) { return clamp(parseInt(v.replace("span ", ""), 10) || 1, 1, 100); }
    var items = els.map(function (el) { var s = window.getComputedStyle(el); return { el: el, w: Math.min(COLS, span(s.gridColumnEnd === "auto" ? s.gridColumnStart : s.gridColumnEnd)), h: span(s.gridRowEnd === "auto" ? s.gridRowStart : s.gridRowEnd) }; });
    // Auf einem kleineren Fenster als beim Einrichten: kein Widget wird schmaler, als es lesbar ist
    var col = (grid.clientWidth + GAP) / COLS;
    items.forEach(function (i) { i.w = Math.min(COLS, Math.max(i.w, Math.ceil(Number(i.el.getAttribute("data-min-w")) * READABLE / col))); });
    // Der gewählte Platz gilt genau. Ein zu schmales Widget wächst dafür in die Lücke daneben. Nur wenn dort nichts frei ist
    // oder ein Platz fehlt, ordnet die Seite neu an
    var fixed = items.map(function (i) { return { x: parseInt(i.el.getAttribute("data-x"), 10), y: parseInt(i.el.getAttribute("data-y"), 10), w: Number(i.el.getAttribute("data-w")), h: i.h }; });
    function blocked(b) { return b.x < 0 || b.x + b.w > COLS || fixed.some(function (o) { return o !== b && b.x < o.x + o.w && o.x < b.x + b.w && b.y < o.y + o.h && o.y < b.y + b.h; }); }
    var exact = items.every(function (i, n) {
      var b = fixed[n];
      if (isNaN(b.x) || isNaN(b.y)) { return false; }
      while (b.w < i.w) {
        b.w++;
        if (blocked(b)) { b.x--; if (blocked(b)) { return false; } }
      }
      return !blocked(b);
    });
    if (exact) { items.forEach(function (i, n) { i.x = fixed[n].x; i.y = fixed[n].y; i.w = fixed[n].w; }); }
    closeGaps(items, exact ? 0 : Infinity)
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
    if (!tv) { height = Math.min(height, ROW + 8); }  // im Fenster nur wenig strecken, sonst werden kleine Widgets riesig
    if (height >= (tv ? 13 : ROW + 1)) { grid.style.gridAutoRows = height + "px"; }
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
    // Wer in einer Liste gescrollt hat, bleibt nach dem Aktualisieren an derselben Stelle
    var tops = [];
    function lists() { return Array.prototype.slice.call(document.querySelectorAll("#dash-grid .dash-body")); }
    document.body.addEventListener("htmx:beforeSwap", function (e) { if (e.target.id === "dash-grid") { tops = lists().map(function (b) { return b.scrollTop; }); } });
    document.body.addEventListener("htmx:afterSettle", function () {
      if (!tops.length) { return; }
      var was = tops; tops = [];
      window.requestAnimationFrame(function () { lists().forEach(function (b, i) { if (was[i]) { b.scrollTop = was[i]; atEnd(b); } }); });
    });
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
    var playing = false, loading = false;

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
      e.target.blur(); restart();
    });
    // Der Balken im Tab ist zugleich die Uhr: er läuft gleichmässig durch, und wenn er voll ist, kommt das nächste Dashboard
    // Das nächste Dashboard wird vorher geladen, damit das Laden die eingestellte Dauer nicht verlängert
    var clock = null, ahead = null, AHEAD = 4000, FADE = 260, moved = 0;
    document.addEventListener("pointermove", function () { moved = Date.now(); }, { passive: true });
    function get(tab) {
      return fetch(tab.href, { credentials: "same-origin" }).then(function (r) { return r.text().then(function (text) { return { r: r, text: text }; }); });
    }
    function restart() {
      ahead = null;
      if (clock) { clock.onfinish = null; clock.cancel(); clock = null; }
      document.querySelectorAll(".slide-bar").forEach(function (old) { old.remove(); });
      var tab = active();
      if (!playing || !tab) { return; }
      var bar = document.createElement("i");
      bar.className = "slide-bar"; bar.appendChild(document.createElement("i"));
      tab.appendChild(bar);
      clock = bar.firstChild.animate([{ transform: "scaleX(0)" }, { transform: "scaleX(1)" }], { duration: (seconds(tab) || 30) * 1000 - FADE, fill: "both", easing: "linear" });
      clock.onfinish = function () { if (playing) { step(1); } };
      hold();
    }
    // Anhalten und weiterlaufen, ohne zu springen
    function hold() {
      if (!clock || clock.playState === "finished") { return; }
      var wait = loading || document.hidden || busy();
      if (wait && clock.playState === "running") { clock.pause(); } else if (!wait && clock.playState === "paused") { clock.play(); }
      var next = follow(1);
      if (!wait && !ahead && next && next !== active() && clock.effect.getTiming().duration - clock.currentTime < AHEAD) {
        ahead = { href: next.href, page: get(next) };
        ahead.page.catch(function () { /* wird beim Wechsel behandelt */ });
      }
    }
    function play(on) {
      playing = on;
      body.classList.toggle("dash-playing", on);
      // Im normalen Fenster verschwindet die Leiste beim Anhalten, im Vollbild bleibt sie zum Fortsetzen
      if (on || !body.classList.contains("dash-tv")) { body.classList.toggle("dash-slides", on); }
      fitTabs();
      restart();
    }
    function set(on) {
      body.classList.toggle("dash-tv", on);
      fitAll();
      window.dispatchEvent(new Event("resize"));
      if (on) { return; }
      play(false);
    }
    function show(tab) {
      if (loading || !tab) { return; }
      loading = true;
      (ahead && ahead.href === tab.href ? ahead.page : get(tab)).then(function (got) {
        var r = got.r;
        // Sitzung abgelaufen oder nicht mehr geteilt: die normale Seite zeigt, warum
        if (r.redirected || r.status === 404) { window.location.reload(); }
        if (!r.ok || r.redirected) { throw new Error(String(r.status)); }
        return got.text;
      }).then(function (html) {
        var page = new DOMParser().parseFromString(html, "text/html"), old = document.getElementById("dash-grid");
        // Weicher Übergang: ausblenden, tauschen, einblenden. Wer weniger Bewegung eingestellt hat, sieht nur den Wechsel
        var calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
        if (old && !calm) { old.classList.add("is-leaving"); }
        return new Promise(function (done) { window.setTimeout(function () { done({ page: page, calm: calm }); }, old && !calm ? FADE : 0); });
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
          loading = false; restart();
        });
    }
    // Im normalen Fenster wartet die Diashow, solange jemand wählt, schreibt oder die Maus über den Widgets bewegt.
    // Eine Maus, die dort nur liegt, hält sie nicht an
    function busy() {
      if (document.querySelector("dialog[open], .tab-name, .range-pick[open], .tab-more[open]")) { return true; }
      return !body.classList.contains("dash-tv") && Date.now() - moved < 3000 && !!document.querySelector("#dash-grid:hover");
    }
    function follow(by) {
      var all = tabs(), slides = all.filter(function (t) { return seconds(t) > 0; }), i = all.indexOf(active());
      var next = by > 0 ? slides.filter(function (t) { return all.indexOf(t) > i; })[0] || slides[0]
        : slides.filter(function (t) { return all.indexOf(t) < i; }).pop() || slides[slides.length - 1];
      return next;
    }
    function step(by) {
      var next = follow(by);
      if (next && next !== active()) { show(next); } else { restart(); }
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
    window.setInterval(hold, 200);
    document.addEventListener("visibilitychange", hold);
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
    more.className = "tab-more"; head.setAttribute("aria-label", nav.getAttribute("data-more")); head.setAttribute("data-tip", nav.getAttribute("data-more"));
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
    if (tone) { tone.addEventListener("change", function () { grid.className = grid.className.replace(/\bcol-\d+\b/, "col-" + tone.value); recolor(); }); }
    grid.querySelectorAll(".dash-body a, .dash-body button, .dash-body input").forEach(function (f) { f.tabIndex = -1; });

    function widgets() { return Array.prototype.slice.call(grid.querySelectorAll(".dash-widget")); }
    function num(el, name) { return parseInt(el.getAttribute(name), 10); }

    // ---- Raster: jedes Widget hat einen festen Platz (Spalte x, Zeile y)
    function box(el) { return { el: el, x: num(el, "data-x"), y: num(el, "data-y"), w: num(el, "data-w"), h: num(el, "data-h") }; }
    function boxes() { return widgets().map(box); }
    function hit(a, b) { return a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h; }
    function byPlace(a, b) { return a.y - b.y || a.x - b.x; }
    // «one» bleibt genau dort, wo man es hinsetzt, auch mit einer Lücke darüber. Nur was es überdeckt, weicht nach unten aus
    function arrange(others, one) {
      var fixed = [one];
      others.sort(byPlace).forEach(function (o) {
        while (fixed.some(function (f) { return hit(o, f); })) { o.y++; }
        fixed.push(o);
      });
      return fixed;
    }
    var calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    function show(list) {
      var z = scale(), before = list.map(function (b) { return b.el.getBoundingClientRect(); });
      list.forEach(function (b) {
        if (b.x !== num(b.el, "data-x") || b.y !== num(b.el, "data-y")) { dirty = true; }
        b.el.setAttribute("data-x", b.x); b.el.setAttribute("data-y", b.y);
        if (b.w !== num(b.el, "data-w") || b.h !== num(b.el, "data-h")) { setSize(b.el, b.w, b.h); dirty = true; }
        b.el.style.gridArea = (b.y + 1) + " / " + (b.x + 1) + " / span " + b.h + " / span " + b.w;
        fit(b.el);
      });
      if (calm) { return; }
      list.forEach(function (b, i) {
        var now = b.el.getBoundingClientRect(), dx = (before[i].left - now.left) / z, dy = (before[i].top - now.top) / z;
        if ((Math.abs(dx) > 2 || Math.abs(dy) > 2) && before[i].width) { b.el.animate([{ transform: "translate(" + dx + "px," + dy + "px)" }, { transform: "none" }], { duration: 140, easing: "ease-out" }); }
      });
    }
    // Reihenfolge im Dokument wie auf dem Bildschirm: für Tastatur, Handy und die Farben
    function sortDom() {
      var focus = document.activeElement, list = boxes().sort(byPlace), now = widgets();
      if (list.every(function (b, i) { return b.el === now[i]; })) { return; }
      list.forEach(function (b) { grid.appendChild(b.el); });
      if (grid.contains(focus)) { focus.focus({ preventScroll: true }); }
    }
    // Widgets ohne Platz (neu oder aus einer älteren Version): der erste freie
    function settle() {
      var list = boxes(), open = list.filter(function (b) { return isNaN(b.x) || isNaN(b.y); });
      if (!open.length) { return; }
      var placed = list.filter(function (b) { return open.indexOf(b) < 0; }), was = dirty;
      closeGaps(placed.concat(open.map(function (b) { return { el: b.el, w: b.w, h: b.h }; })), 0).forEach(function (b) {
        list.forEach(function (o) { if (o.el === b.el) { o.x = b.c; o.y = b.r; } });
      });
      show(list);
      dirty = was;
    }
    function moveTo(el, x, y, base) {
      var list = (base || boxes()).map(function (b) { return { el: b.el, x: b.x, y: b.y, w: b.w, h: b.h }; });
      var one = list.filter(function (b) { return b.el === el; })[0];
      one.x = clamp(x, 0, COLS - one.w); one.y = Math.max(0, y);
      show(arrange(list.filter(function (b) { return b !== one; }), one));
    }

    function resize(el, w, h, base) {
      w = clamp(w, num(el, "data-min-w"), COLS);
      h = clamp(h, num(el, "data-min-h"), MAX_H);
      if (w === num(el, "data-w") && h === num(el, "data-h")) { return; }
      var list = (base || boxes()).map(function (b) { return { el: b.el, x: b.x, y: b.y, w: b.w, h: b.h }; });
      var one = list.filter(function (b) { return b.el === el; })[0];
      one.w = w; one.h = h; one.x = Math.min(one.x, COLS - w);
      show(arrange(list.filter(function (b) { return b !== one; }), one));
      dirty = true;
    }
    function setSize(el, w, h) {
      el.classList.remove("dw-" + el.getAttribute("data-w"), "dh-" + el.getAttribute("data-h"));
      el.classList.add("dw-" + w, "dh-" + h);
      el.setAttribute("data-w", w); el.setAttribute("data-h", h);
    }

    // Automatische Farben wie query.auto_colors: jede kommt erst wieder vor, wenn alle vergeben sind
    function paint(el, color) { el.className = el.className.replace(/ ?\bcol-\w+\b/, "") + (color ? " col-" + color : ""); }
    function recolor() {
      var lead = (/\bcol-(\d+)\b/.exec(grid.className) || ["", "1"])[1], taken = {}, used = 0, red = false;
      widgets().forEach(function (el) { var c = values(el).opts.color; if (c) { taken[c] = true; } });
      var order = [lead].concat(grid.getAttribute("data-colors").split(" ").filter(function (c) { return c !== lead; }));
      var free = order.filter(function (c) { return !taken[c]; });
      if (!free.length) { free = order; }
      widgets().forEach(function (el) {
        var rule = el.getAttribute("data-auto");
        if (!rule) { return; }
        if (rule === "bad" && !red) { red = true; paint(el, "bad"); } else { paint(el, free[used++ % free.length]); }
      });
    }
    // Das wievielte Diagramm dieses Typs: danach richtet sich die automatische Variante
    function turnOf(visual, el) {
      var n = 1;
      widgets().some(function (w) { if (w === el) { return true; } if (values(w).opts.visual === visual) { n++; } return false; });
      return n;
    }

    function fetchWidget(values, at) {
      var body = new FormData();
      Object.keys(values).forEach(function (k) { body.append(k, k === "opts" ? JSON.stringify(values[k]) : values[k]); });
      if (values.opts && values.opts.visual) { body.append("turn", turnOf(values.opts.visual, at)); }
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

    // ---- Leere Stellen: ein Feld mit «+», das neue Widget kommt genau dorthin. Dazu immer eines ganz unten
    var spot = null;
    function holes(list) {
      var rows = list.reduce(function (n, b) { return Math.max(n, b.y + b.h); }, 0), taken = [], out = [];
      for (var y = 0; y < rows; y++) { taken.push(new Array(COLS).fill(false)); }
      function fill(b) { for (var r = b.y; r < b.y + b.h; r++) { for (var c = b.x; c < b.x + b.w; c++) { taken[r][c] = true; } } }
      // Das grösste freie Rechteck, dann das nächste, solange noch ein Widget hineinpasst
      function largest() {
        var best = null, high = new Array(COLS).fill(0);
        for (var r = 0; r < rows; r++) {
          for (var c = 0; c < COLS; c++) { high[c] = taken[r][c] ? 0 : high[c] + 1; }
          for (var from = 0; from < COLS; from++) {
            for (var to = from, h = high[from]; to < COLS && h >= SLOT_H; h = Math.min(h, high[++to] || 0)) {
              var w = to - from + 1;
              if (w >= SLOT_W && (!best || w * h > best.w * best.h)) { best = { x: from, y: r - h + 1, w: w, h: h }; }
            }
          }
        }
        return best;
      }
      list.forEach(fill);
      for (var one = largest(); one && out.length < 30; one = largest()) { out.push(one); fill(one); }
      out.push({ x: 0, y: rows, w: COLS, h: SLOT_H, last: true });
      return out.sort(byPlace);
    }
    function showSlots() {
      grid.querySelectorAll(".dash-slot").forEach(function (s) { s.remove(); });
      if (!widgets().length) { return; }
      holes(boxes()).forEach(function (b) {
        var s = document.createElement("button");
        s.type = "button";
        s.className = "dash-slot" + (b.last ? " is-last" : "");
        s.setAttribute("aria-label", form.getAttribute("data-slot"));
        s.setAttribute("data-tip", form.getAttribute("data-slot"));
        s.appendChild(form.querySelector("[data-dash=add] svg").cloneNode(true));
        s.style.gridArea = (b.y + 1) + " / " + (b.x + 1) + " / span " + b.h + " / span " + b.w;
        s.addEventListener("click", function () { spot = b; addDialog.showModal(); });
        grid.appendChild(s);
      });
    }
    // Ein kleines Loch füllt das Widget ganz aus, in einem grossen behält es seine übliche Grösse
    function intoSpot(b, w, h) {
      if (b.last) { return { x: 0, y: b.y, w: w, h: h }; }
      return { x: b.x, y: b.y, w: b.w <= Math.max(12, w) ? b.w : w, h: b.h <= Math.max(14, h) ? b.h : h };
    }

    // ---- Rückgängig: jede Änderung merkt sich Reihenfolge und Grösse der Widgets; entfernte Elemente bleiben so erhalten
    var history = [], at = -1;
    function commit() {
      settle(); show(boxes()); sortDom(); recolor(); showSlots();
      var now = boxes();
      var last = history[at];
      if (last && last.length === now.length && now.every(function (x, i) { return x.el === last[i].el && x.w === last[i].w && x.h === last[i].h && x.x === last[i].x && x.y === last[i].y; })) { return; }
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
      history[at].forEach(function (x) { grid.appendChild(x.el); });
      show(history[at]);
      dirty = true;
      recolor(); showHistory(); fitAll(); showSlots();
    }

    function load(values, replace, after, place) {
      return fetchWidget(values, replace)
        .then(function (el) {
          if (replace) { replace.replaceWith(el); } else {
            var empty = grid.querySelector(".dash-empty");
            if (empty) { empty.remove(); }
            // Schon vor dem ersten Zeigen an den Zielplatz, sonst scrollt die Seite zum Ende, wo es sonst landen würde
            var to = place || (after && { x: num(after, "data-x"), y: num(after, "data-y") + num(after, "data-h") });
            if (to) { el.style.gridArea = (to.y + 1) + " / " + (to.x + 1) + " / span " + num(el, "data-h") + " / span " + num(el, "data-w"); }
            grid.appendChild(el);
          }
          // Kopie: direkt unter das Original
          if (after) { el.setAttribute("data-x", num(after, "data-x")); el.setAttribute("data-y", num(after, "data-y")); moveTo(el, num(after, "data-x"), num(after, "data-y") + num(after, "data-h")); }
          if (place) { el.setAttribute("data-x", place.x); el.setAttribute("data-y", place.y); moveTo(el, place.x, place.y); }
          dirty = true;
          if (window.htmx) { window.htmx.process(el); window.htmx.trigger(el, "htmx:afterSettle"); }
          commit();
          if (!replace) { el.scrollIntoView({ block: "nearest" }); }
          return el;
        })
        .catch(function () { window.alert(form.getAttribute("data-failed")); });
    }

    function values(el) {
      return { type: el.getAttribute("data-type"), w: num(el, "data-w"), h: num(el, "data-h"), x: num(el, "data-x"), y: num(el, "data-y"), title: el.getAttribute("data-title"),
        project: el.getAttribute("data-project"), text: el.getAttribute("data-text"), period: el.getAttribute("data-period"),
        opts: JSON.parse(el.getAttribute("data-opts") || "{}") };
    }

    // Nur auf Knopfdruck: beim Bearbeiten gilt sonst immer die gewählte Grösse
    function fillGaps() {
      show(closeGaps(boxes(), MAX_H).map(function (b) { return { el: b.el, x: b.c, y: b.r, w: b.w, h: b.h }; }));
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
      var z = scale(), base = boxes(), r0 = el.getBoundingClientRect(), dx = x - r0.left, dy = y - r0.top, last = "";
      function place() {
        ghost.style.transform = "translate(" + (x / z + 12) + "px," + (y / z + 12) + "px)";
        var g = grid.getBoundingClientRect(), px = (x - dx - g.left) / z, py = (y - dy - g.top) / z, to;
        if (window.getComputedStyle(grid).display === "grid") {
          to = [Math.round(px / ((grid.clientWidth + GAP) / COLS)), Math.round(py / (ROW + GAP))];
        } else {
          // Handy, alles untereinander: vor oder hinter das Widget unter dem Finger
          var over = document.elementFromPoint(x, y), target = over && over.closest(".dash-widget");
          if (!target || target === el || !grid.contains(target)) { return; }
          var r = target.getBoundingClientRect();
          to = [num(target, "data-x"), num(target, "data-y") + (y > r.top + r.height / 2 ? num(target, "data-h") : 0)];
        }
        if (to.join() === last) { return; }
        last = to.join();
        moveTo(el, to[0], to[1], base);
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
      var base = boxes(), w0 = num(el, "data-w"), h0 = num(el, "data-h"), col = (grid.clientWidth + GAP) / COLS, timer;
      function apply() {
        var dx = axis === "y" ? 0 : (x - x0) / z, dy = axis === "x" ? 0 : (y - y0) / z + (box.scrollTop - top0);
        resize(el, w0 + Math.round(dx / col), h0 + Math.round(dy / (ROW + GAP)), base);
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
      } else if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
        moveTo(el, num(el, "data-x") + (e.key === "ArrowRight" ? 1 : -1), num(el, "data-y"));
      } else {
        moveTo(el, num(el, "data-x"), num(el, "data-y") + (e.key === "ArrowDown" ? 1 : -1));
      }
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
      if (action === "add") { spot = null; addDialog.showModal(); }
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
        var timeless = ["running", "drift", "schedules", "approvals", "cards", "projects", "note"].indexOf(type) >= 0;
        setDialog.querySelector("[data-for=text]").hidden = type !== "note";
        setDialog.querySelector("[data-for=project]").hidden = type === "note";
        setDialog.querySelector("[data-for=period]").hidden = timeless;
        document.getElementById("ds-period").value = v.period;
        setDialog.querySelectorAll("[data-for=chart]").forEach(function (row) { row.hidden = type !== "chart"; });
        setDialog.classList.toggle("is-wide", type === "chart");
        if (type === "chart" || colored(type)) {
          setDialog.querySelectorAll("[data-opt]").forEach(function (f) { var o = v.opts[f.getAttribute("data-opt")]; f.value = o === null || o === undefined ? "" : o; });
        }
        fitOptions();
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
      var size = { w: num(b, "data-w"), h: num(b, "data-h") }, place = spot && intoSpot(spot, size.w, size.h);
      if (place) { size = place; }
      load({ type: b.getAttribute("data-type"), w: size.w, h: size.h, opts: JSON.parse(b.getAttribute("data-opts") || "{}"),
        title: b.getAttribute("data-name") || "" }, null, null, place)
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
    // Mitgelieferte Widgets, die eine eigene Farbe haben können (wie widgets.COLORED)
    function colored(type) { return type === "note" || type === "slow"; }
    // Nur Felder zeigen, die zur Darstellung passen
    function fitOptions() {
      var type = current ? current.getAttribute("data-type") : "chart";
      if (type !== "chart") {
        setDialog.querySelectorAll("[data-for=chart]").forEach(function (f) { f.hidden = true; });
        setDialog.querySelectorAll("[data-need=style], [data-need=color]").forEach(function (f) { f.hidden = !colored(type); });
        return;
      }
      var visual = document.getElementById("ds-visual").value, group = document.getElementById("ds-group");
      var grouped = ["number", "gauge", "heatmap"].indexOf(visual) < 0;
      setDialog.querySelector("[data-need=group]").hidden = !grouped;
      setDialog.querySelector("[data-need=top]").hidden = !grouped || !group.value || group.value === "status";
      setDialog.querySelectorAll("[data-need=limit]").forEach(function (f) { f.hidden = visual !== "number" && visual !== "gauge"; });
      var lines = visual === "line" || visual === "area";
      function need(name, on) { setDialog.querySelectorAll("[data-need=" + name + "]").forEach(function (f) { f.hidden = !on; }); }
      var split = lines && group.value !== "";
      need("line", lines);
      need("stroke", lines && !(visual === "area" && split));  // gestapelte Flächen haben keine Linie
      need("fill", lines && !(visual === "line" && split));
      need("metric", visual !== "timeline" && visual !== "table");
      // Mehr als sieben Farben lassen sich nicht unterscheiden
      var few = lines || visual === "bars" || visual === "donut", top = document.getElementById("ds-top");
      Array.prototype.forEach.call(top.options, function (o) { o.disabled = few && Number(o.value) > 7; });
      if (few && Number(top.value) > 7) { top.value = "7"; top.dispatchEvent(new Event("change", { bubbles: true })); }
      var byStatus = group.querySelector("option[value=status]");
      byStatus.disabled = visual === "timeline";
      if (byStatus.disabled && byStatus.selected) { group.value = "template"; group.dispatchEvent(new Event("change", { bubbles: true })); }
      var looks = { number: 3, ranking: 3, donut: 2, gauge: 2, timeline: 2 }[visual] || 0, third = setDialog.querySelector("#ds-look [data-third]");
      need("look", looks > 0);
      third.hidden = looks < 3; third.disabled = looks < 3;
      var pill = third.closest("div").querySelector(".seg.choice button:last-of-type");
      if (pill) { pill.hidden = looks < 3; }
      if (looks < 3 && third.selected) { third.parentNode.value = ""; third.parentNode.dispatchEvent(new Event("change", { bubbles: true })); }
      need("legend", lines || visual === "bars" || visual === "donut");
      need("style", visual !== "table");
      // Bei Status hat jede Farbe ihre Bedeutung
      need("color", visual !== "table" && visual !== "timeline" && !(grouped && group.value === "status"));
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
        period: document.getElementById("ds-period").value, opts: type === "chart" ? readOptions() : colored(type) ? { color: document.getElementById("ds-color").value } : {} };
    }
    // Vorschau: kurz nach der letzten Eingabe, nur die neueste Antwort zählt
    var previewBox = document.getElementById("ds-preview"), previewTimer, previewNo = 0;
    function preview() {
      var no = ++previewNo;
      fetchWidget(chosen(), current).then(function (el) {
        if (no !== previewNo || !setDialog.open) { return; }
        previewBox.className = (/\bcol-\d+\b/.exec(grid.className) || [""])[0];
        // Die automatische Farbe hängt von den anderen Widgets ab: die nehmen, die es hier schon hat
        if (el.getAttribute("data-auto")) { paint(el, (/\bcol-(\w+)\b/.exec(current.className) || [])[1]); }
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

  document.addEventListener("DOMContentLoaded", function () { setupFit(); setupFocus(); setupPhone(); setupRename(); setupRefresh(); setupTv(); setupEditor(); });
})();
