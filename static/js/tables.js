/* Vollständig geladene Tabellen per Klick auf die Spaltenüberschrift sortieren.
   Erster Klick aufsteigend (Zahlen, Dauer und Datum absteigend), zweiter umgekehrt, dritter ursprüngliche Reihenfolge.
   Abgeschnittene Listen sortiert der Server (ui/sorting.py), sie haben schon fertige Links in den Überschriften.

   data-nosort an table oder th: nicht sortieren. data-sort an td (oder darin): Wert statt des sichtbaren Textes,
   leer heisst «ans Ende». data-sort-as="text" an th: nie als Zahl lesen (Versionen) */
(function () {
  "use strict";

  var MIN_ROWS = 3;
  var ACTIONS = "form, .btn, .row-actions, input, select, textarea";
  var NUMBER = /^#?([-+−]?)(\d{1,3}(?:['’\u00a0\u202f]\d{3})+|\d+)(?:[.,](\d+))?(\s?%)?$/;
  var CLOCK = /^(?:(\d+):)?(\d+):(\d{2})$/;
  var SPAN = /^(\d+(?:[.,]\d+)?)\s?(ms|s|min|h)$/;
  var UNIT = { ms: 0.001, s: 1, min: 60, h: 3600 };
  var DATE = /^(\d{1,2})\.(\d{1,2})\.(\d{4})(?:,?\s+(\d{1,2}):(\d{2})(?::(\d{2}))?)?$/;
  var collator = makeCollator();

  function makeCollator() {
    try { return new Intl.Collator(document.documentElement.lang || "de", { numeric: true }); }
    catch (e) { return new Intl.Collator("de", { numeric: true }); }
  }

  // Art und Zahlenwert eines Textes; null, wenn es nur Text ist
  function parse(text) {
    var m = NUMBER.exec(text);
    if (m) {
      var n = parseFloat(m[2].replace(/\D/g, "") + "." + (m[3] || "0"));
      return { kind: m[4] ? "percent" : "number", value: m[1] && m[1] !== "+" ? -n : n };
    }
    m = CLOCK.exec(text);
    if (m) { return { kind: "duration", value: (+m[1] || 0) * 3600 + +m[2] * 60 + +m[3] }; }
    m = SPAN.exec(text);
    if (m) { return { kind: "duration", value: parseFloat(m[1].replace(",", ".")) * UNIT[m[2]] }; }
    m = DATE.exec(text);
    if (m) { return { kind: "date", value: Date.UTC(+m[3], m[2] - 1, +m[1], +m[4] || 0, +m[5] || 0, +m[6] || 0) }; }
    return null;
  }

  function textOf(cell) {
    var own = cell.hasAttribute("data-sort") ? cell : cell.querySelector("[data-sort]");
    var text = (own ? own.getAttribute("data-sort") : cell.textContent).replace(/\s+/g, " ").trim();
    return /^[–—-]$/.test(text) ? "" : text;
  }

  // Werte einer Spalte: Zahlen nur, wenn alle Zellen dieselbe Art haben, sonst Text. Leer ist null
  function readColumn(rows, i, asText) {
    var texts = rows.map(function (r) { return textOf(r.cells[i]); });
    var parsed = texts.map(function (t) { return t && !asText ? parse(t) : null; });
    var kind = "";
    var typed = texts.every(function (t, n) {
      if (!t) { return true; }
      if (!parsed[n] || (kind && kind !== parsed[n].kind)) { return false; }
      kind = parsed[n].kind;
      return true;
    }) && kind !== "";
    return {
      typed: typed,
      values: texts.map(function (t, n) { return !t ? null : typed ? parsed[n].value : t; })
    };
  }

  // Hauptzeilen; Zeilen mit anderer Spaltenzahl (Zusatz zur Zeile darüber) wandern mit
  function groupRows(table) {
    var n = table.tHead.rows[0].cells.length, groups = [], ok = true;
    Array.prototype.forEach.call(table.tBodies[0].rows, function (row) {
      if (row.cells.length === n) { groups.push({ row: row, extra: [] }); }
      else if (groups.length) { groups[groups.length - 1].extra.push(row); }
      else { ok = false; }
    });
    return ok ? groups : [];
  }

  function sortBy(table, i, direction) {
    var groups = groupRows(table);
    // Neu dazugekommene Zeilen bleiben am Ende der ursprünglichen Reihenfolge
    groups.forEach(function (g) { if (g.row._pos === undefined) { g.row._pos = table._next++; } });
    groups.sort(function (a, b) { return a.row._pos - b.row._pos; });
    if (direction) {
      var asText = table.tHead.rows[0].cells[i].getAttribute("data-sort-as") === "text";
      var column = readColumn(groups.map(function (g) { return g.row; }), i, asText);
      groups.forEach(function (g, n) { g.value = column.values[n]; });
      groups.sort(function (a, b) {
        if (a.value === null || b.value === null) {
          return (a.value === null) - (b.value === null) || a.row._pos - b.row._pos;
        }
        var d = column.typed ? a.value - b.value : collator.compare(a.value, b.value);
        return d * direction || a.row._pos - b.row._pos;
      });
    }
    var all = document.createDocumentFragment();
    groups.forEach(function (g) {
      all.appendChild(g.row);
      g.extra.forEach(function (r) { all.appendChild(r); });
    });
    table.tBodies[0].appendChild(all);
  }

  function click(table, th, button, first) {
    var now = { ascending: 1, descending: -1 }[th.getAttribute("aria-sort")] || 0;
    var next = now === 0 ? first : now === first ? -first : 0;
    Array.prototype.forEach.call(table.tHead.rows[0].cells, function (c) { c.removeAttribute("aria-sort"); });
    if (next) { th.setAttribute("aria-sort", next > 0 ? "ascending" : "descending"); }
    button.classList.toggle("is-down", (next || first) < 0);
    sortBy(table, th.cellIndex, next);
    // Ein Widget zeigt nur so viele Zeilen, wie Platz haben: neu bestimmen lassen (dashboard.js, fit)
    if (table.closest(".dash-widget")) { table.dispatchEvent(new Event("htmx:afterSettle", { bubbles: true })); }
  }

  function sortable(table) {
    return table.tHead && table.tHead.rows.length === 1 && table.tBodies.length === 1 &&
      !table.matches("[data-nosort], .compare") && !table.querySelector("a.th-sort") &&
      !table.closest(".is-editing") && !table.closest(".dash-widget:has(.dash-grip)");
  }

  function prepare(table) {
    if (table._sortReady || !sortable(table)) { return; }
    var rows = groupRows(table).map(function (g) { return g.row; });
    if (rows.length < MIN_ROWS) { return; }
    table._sortReady = true;
    table._next = rows.length;
    rows.forEach(function (r, n) { r._pos = n; });
    Array.prototype.forEach.call(table.tHead.rows[0].cells, function (th, i) {
      if (!th.textContent.trim() || th.hasAttribute("data-nosort") || th.querySelector("a, button")) { return; }
      if (rows.some(function (r) { return r.cells[i].querySelector(ACTIONS); })) { return; }
      var first = readColumn(rows, i, th.getAttribute("data-sort-as") === "text").typed ? -1 : 1;
      var button = document.createElement("button"), label = document.createElement("span");
      var arrow = document.createElement("i");
      arrow.setAttribute("aria-hidden", "true");
      while (th.firstChild) { label.appendChild(th.firstChild); }
      label.appendChild(arrow);
      button.type = "button";
      button.className = "th-sort" + (first < 0 ? " is-down" : "");
      button.appendChild(label);
      button.addEventListener("click", function () { click(table, th, button, first); });
      th.appendChild(button);
      th.classList.add("is-sortable");
    });
  }

  function prepareAll() { document.querySelectorAll("table.table").forEach(prepare); }

  document.addEventListener("DOMContentLoaded", function () {
    prepareAll();
    document.addEventListener("htmx:afterSettle", prepareAll);
  });
})();
