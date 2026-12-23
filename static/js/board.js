// Kanban: Karten ziehen und filtern, Checkliste der Karte. Ohne JavaScript dienen die Pfeilknöpfe
(function () {
  "use strict";
  var each = Array.prototype.forEach;

  // Checkliste: in der letzten Zeile schreiben hängt eine neue an, Enter springt zur nächsten statt zu speichern
  var steps = document.getElementById("kb-steps");
  if (steps) {
    var grow = function () {
      var last = steps.lastElementChild;
      if (!last.querySelector("[name=step]").value) { return; }
      var row = last.cloneNode(true), box = row.querySelector("[name=step_done]"), text = row.querySelector("[name=step]");
      box.checked = false; box.removeAttribute("checked"); box.value = String(steps.children.length);
      text.value = ""; text.removeAttribute("value"); text.placeholder = steps.getAttribute("data-hint") || text.placeholder;
      steps.appendChild(row);
    };
    steps.setAttribute("data-hint", steps.lastElementChild.querySelector("[name=step]").placeholder);
    steps.addEventListener("input", grow);
    steps.addEventListener("keydown", function (e) {
      if (e.key !== "Enter" || e.target.name !== "step") { return; }
      e.preventDefault();
      var next = e.target.closest("li").nextElementSibling;
      if (next) { next.querySelector("[name=step]").focus(); }
    });
  }

  var board = document.getElementById("kanban");
  if (!board) { return; }
  var field = document.getElementById("kb-filter"), card = null, from = null, next = null;

  function refresh() {
    board.querySelectorAll(".kb-col").forEach(function (col) {
      var shown = col.querySelectorAll(".kb-card:not([hidden])").length, limit = Number(col.getAttribute("data-limit"));
      col.querySelector(".kb-empty").hidden = shown > 0;
      col.classList.remove("is-over");
      col.classList.toggle("is-full", limit > 0 && Number(col.querySelector(".kb-count").textContent) > limit);
    });
  }

  // Filtern: Text, Personen und Label. Bleibt in diesem Tab bis zum Zurücksetzen
  var KEY = "kanban:" + window.location.pathname;
  function filter() {
    var words = field.value.toLowerCase().split(/\s+/).filter(Boolean), who = [];
    each.call(document.querySelectorAll(".kb-people [aria-pressed=true]"), function (b) { who.push(b.getAttribute("data-who")); });
    board.querySelectorAll(".kb-card").forEach(function (c) {
      var text = c.textContent.toLowerCase();
      c.hidden = who.length > 0 && who.indexOf(c.getAttribute("data-who")) < 0 || !words.every(function (w) { return text.indexOf(w) >= 0; });
    });
    // Nie still ausblenden: ein Klick auf ein Label oder eine Person filtert, sonst sieht das Board plötzlich leer aus
    var gone = board.querySelectorAll(".kb-card[hidden]").length, reset = document.getElementById("kb-reset"), text = reset.querySelector("span");
    reset.hidden = gone === 0;
    text.textContent = text.getAttribute("data-text").replace("%s", String(gone));
    try { window.sessionStorage.setItem(KEY, JSON.stringify([field.value, who])); } catch (e) { /* ohne Speicher */ }
    refresh();
  }
  try {
    var kept = JSON.parse(window.sessionStorage.getItem(KEY) || "null");
    if (kept) {
      field.value = kept[0];
      each.call(document.querySelectorAll(".kb-people button"), function (b) { b.setAttribute("aria-pressed", String(kept[1].indexOf(b.getAttribute("data-who")) >= 0)); });
    }
  } catch (e) { /* ohne Speicher */ }
  field.addEventListener("input", filter);
  document.addEventListener("click", function (e) {
    var person = e.target.closest(".kb-people button"), label = e.target.closest("[data-label]"), open = document.querySelector(".kb-limit[open]");
    if (person) { person.setAttribute("aria-pressed", String(person.getAttribute("aria-pressed") !== "true")); filter(); }
    if (e.target.closest("#kb-reset")) {
      field.value = "";
      each.call(document.querySelectorAll(".kb-people button"), function (b) { b.setAttribute("aria-pressed", "false"); });
      filter();
    }
    if (label) { var text = label.getAttribute("data-label"); field.value = field.value === text ? "" : text; filter(); }
    if (open && !open.contains(e.target)) { open.open = false; }
  });
  filter();
  if (!board.hasAttribute("data-edit")) { return; }

  function count(col, step) { var el = col.querySelector(".kb-count"); el.textContent = String(Number(el.textContent) + step); }
  function put(el, col, before) {
    var list = col.querySelector(".kb-list");
    list.insertBefore(el, before && before.parentNode === list ? before : list.querySelector(".kb-empty"));
  }
  // Vor welche Karte: die erste, deren Mitte unter dem Zeiger liegt
  function below(list, y) {
    return Array.prototype.find.call(list.querySelectorAll(".kb-card:not([hidden])"), function (c) {
      var r = c.getBoundingClientRect();
      return c !== card && y < r.top + r.height / 2;
    }) || list.querySelector(".kb-empty");
  }

  // Eigenes Ziehen statt HTML-Drag-and-drop: verhält sich in jedem Browser gleich und geht auch mit dem Finger.
  // Maus: ab 5 Punkten Weg. Finger: nach kurzem Halten, vorher rollt die Seite wie gewohnt
  board.addEventListener("pointerdown", function (e) {
    var el = e.target.closest(".kb-card");
    if (!el || e.button !== 0 || card || e.target.closest(".kb-move")) { return; }
    var x0 = e.clientX, y0 = e.clientY, x = x0, y = y0, touch = e.pointerType !== "mouse", ghost = null, hold = 0, roll = 0;
    if (touch) { hold = window.setTimeout(start, 280); }

    function start() {
      var r = el.getBoundingClientRect(), z = r.width / el.offsetWidth || 1;
      card = el; from = el.closest(".kb-col"); next = el.nextElementSibling;
      ghost = el.cloneNode(true);
      ghost.classList.add("kb-ghost"); ghost.style.width = el.offsetWidth + "px";
      ghost.shift = { x: r.left - x0, y: r.top - y0, z: z };
      document.body.appendChild(ghost);
      el.classList.add("is-drag"); document.body.classList.add("kb-dragging");
      if (touch && navigator.vibrate) { navigator.vibrate(15); }
      roll = window.setInterval(scroll, 16);
      place();
    }
    function place() {
      ghost.style.transform = "translate(" + (x + ghost.shift.x) / ghost.shift.z + "px," + (y + ghost.shift.y) / ghost.shift.z + "px) rotate(1.5deg)";
      var over = document.elementFromPoint(x, y), col = over && over.closest(".kb-col");
      board.querySelectorAll(".is-over").forEach(function (c) { if (c !== col) { c.classList.remove("is-over"); } });
      if (!col) { return; }
      col.classList.add("is-over");
      col.querySelector(".kb-empty").hidden = true;
      var list = col.querySelector(".kb-list"), at = below(list, y);
      if (card.parentNode !== list || card.nextElementSibling !== at) { list.insertBefore(card, at); }
    }
    // Am Rand rollt die Spalte mit, auf dem Handy auch das Board zur Seite und die Seite nach unten
    function scroll() {
      var list = card.closest(".kb-list"), r = list.getBoundingClientRect(), w = window.innerWidth, h = window.innerHeight;
      var dy = y < Math.max(r.top, 60) + 36 ? -9 : y > Math.min(r.bottom, h) - 36 ? 9 : 0;
      if (dy) { if (list.scrollHeight > list.clientHeight + 1) { list.scrollTop += dy; } else if (touch) { window.scrollBy(0, dy); } }
      if (board.scrollWidth > board.clientWidth + 1 && (x < 34 || x > w - 34)) { board.scrollLeft += x < 34 ? -12 : 12; }
      if (dy || x < 34 || x > w - 34) { place(); }
    }
    function move(ev) {
      if (ev.pointerId !== e.pointerId) { return; }
      x = ev.clientX; y = ev.clientY;
      if (!ghost) {
        if (Math.abs(x - x0) + Math.abs(y - y0) < 6) { return; }
        if (touch) { end(ev, true); return; }  // bewegt vor dem Halten: das ist Blättern
        start();
      }
      place();
    }
    function end(ev, cancel) {
      if (ev.pointerId !== undefined && ev.pointerId !== e.pointerId) { return; }
      window.clearTimeout(hold); window.clearInterval(roll);
      window.removeEventListener("pointermove", move); window.removeEventListener("pointerup", up); window.removeEventListener("pointercancel", stop);
      window.removeEventListener("keydown", key); document.removeEventListener("touchmove", still);
      if (!ghost) { return; }
      ghost.remove(); document.body.classList.remove("kb-dragging");
      // Der Klick nach dem Loslassen soll die Karte nicht öffnen
      window.addEventListener("click", swallow, true); window.setTimeout(function () { window.removeEventListener("click", swallow, true); }, 50);
      var done = card;
      card = null;
      if (cancel) { done.classList.remove("is-drag"); put(done, from, next); refresh(); } else { save(done, from, next); }
    }
    function up(ev) { end(ev, false); }
    function stop(ev) { end(ev, true); }
    function key(ev) { if (ev.key === "Escape" && ghost) { ev.preventDefault(); end({}, true); } }
    function still(ev) { if (ghost) { ev.preventDefault(); } }
    function swallow(ev) { ev.preventDefault(); ev.stopPropagation(); }
    window.addEventListener("pointermove", move); window.addEventListener("pointerup", up); window.addEventListener("pointercancel", stop);
    window.addEventListener("keydown", key); document.addEventListener("touchmove", still, { passive: false });
  });
  board.addEventListener("contextmenu", function (e) { if (card) { e.preventDefault(); } });
  // Pfeilknöpfe: ans Ende der Nachbarspalte, der Fokus bleibt auf dem Knopf
  board.addEventListener("submit", function (e) {
    var el = e.target.closest(".kb-card"), dir = e.submitter && e.submitter.value;
    if (!el || !dir) { return; }
    e.preventDefault();
    var col = el.closest(".kb-col"), to = dir === "next" ? col.nextElementSibling : col.previousElementSibling, before = el.nextElementSibling;
    if (!to) { return; }
    put(el, to, null);
    save(el, col, before);
    if (e.submitter.offsetParent) { e.submitter.focus(); }
  });
  function save(el, old, before) {
    var col = el.closest(".kb-col"), body = new FormData(), after = el.nextElementSibling;
    el.classList.remove("is-drag");
    if (col === old && after === before) { refresh(); return; }
    if (col !== old) { count(old, -1); count(col, 1); }
    refresh();
    body.append("column", col.getAttribute("data-column"));
    body.append("before", after.getAttribute("data-card") || "");
    fetch(el.getAttribute("data-url"), { method: "POST", credentials: "same-origin", body: body, redirect: "error",
      headers: { "X-CSRFToken": board.querySelector("input[name=csrfmiddlewaretoken]").value, "X-Requested-With": "fetch" } })
      .then(function (r) { if (r.status !== 204) { throw new Error(String(r.status)); } })
      .catch(function () {
        put(el, old, before);
        if (col !== old) { count(old, 1); count(col, -1); }
        refresh();
        window.alert(board.getAttribute("data-failed"));
      });
  }
})();
