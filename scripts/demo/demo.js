/* Live-Demo: gespeicherte Seiten ohne Server. Alles, was etwas ändern würde, zeigt nur einen Hinweis; ein gestarteter Job
   spielt den Output eines echten, früheren Laufs ab. Geladen vor den Skripten der App (scripts/build_demo.py) */
(function () {
  "use strict";
  var OFF = "#demo", ROOT = document.currentScript.getAttribute("data-root"), RUNS = JSON.parse(document.currentScript.getAttribute("data-runs") || "{}");
  var note, timer, library;

  function say(text) {
    if (!note) { note = document.createElement("div"); note.className = "demo-note"; note.setAttribute("role", "status"); }
    var host = document.querySelector("dialog[open]") || document.body;
    host.appendChild(note);
    note.textContent = text || "Live demo: nothing is saved or executed";
    note.hidden = false;
    window.clearTimeout(timer);
    timer = window.setTimeout(function () { note.hidden = true; }, 2600);
  }
  window.alert = function () { say(); };

  function sent(form) {
    var run = RUNS[form.getAttribute("data-demo-run")];
    if (run) { window.location.href = ROOT + run + "#replay"; return; }
    say(form.method === "get" ? "Live demo: this filter needs the real app" : "");
  }
  // Zuletzt, damit die Rückfrage «Wirklich ausführen?» der App noch erscheint
  window.addEventListener("submit", function (e) {
    if (e.defaultPrevented || e.target.method === "dialog") { return; }
    e.preventDefault(); sent(e.target);
  });
  HTMLFormElement.prototype.submit = function () { sent(this); };
  document.addEventListener("click", function (e) {
    var a = e.target.closest && e.target.closest('a[href="' + OFF + '"]');
    if (a) { e.preventDefault(); say("Live demo: this page is not included"); }
  });
  document.addEventListener("htmx:beforeRequest", function (e) {
    var c = e.detail.requestConfig;
    if (c.verb !== "get" || c.path.indexOf(OFF) >= 0) { e.preventDefault(); say(); }
  });

  // Vorbereitete Widgets: das ähnlichste nehmen und Grösse, Titel und Aussehen anpassen
  function widget(body) {
    var want = { type: body.get("type"), w: body.get("w"), h: body.get("h"), title: body.get("title") || "", opts: JSON.parse(body.get("opts") || "{}") };
    library = library || window.__realFetch(ROOT + "demo-widgets.json").then(function (r) { return r.json(); });
    return library.then(function (all) {
      function score(e) { return (e.type === want.type ? 100 : 0) + ["visual", "metric", "group"].reduce(function (n, k, i) { return n + (e.opts[k] === want.opts[k] ? [40, 10, 9][i] : 0); }, 0); }
      var best = all.slice().sort(function (a, b) { return score(b) - score(a); })[0];
      var box = document.createElement("template");
      box.innerHTML = best.html.split("@ROOT@").join(ROOT);
      var el = box.content.querySelector(".dash-widget"), o = want.opts;
      el.className = el.className.replace(/\b(dw|dh|col|lw|ld|lg)-\w+/g, "").trim() + " dw-" + want.w + " dh-" + want.h + (o.color ? " col-" + o.color : "") + " lw-" + (o.width || 2) + " ld-" + (o.dash || "solid") + " lg-" + (o.legend || "bottom");
      el.setAttribute("data-w", want.w); el.setAttribute("data-h", want.h);
      ["x", "y"].forEach(function (k) { el.setAttribute("data-" + k, /^\d+$/.test(body.get(k)) ? body.get(k) : ""); });
      el.setAttribute("data-title", want.title); el.setAttribute("data-opts", JSON.stringify(o));
      if (want.title) { el.querySelector("h2").firstChild.textContent = want.title; }
      return new Response(el.outerHTML, { status: 200, headers: { "Content-Type": "text/html" } });
    });
  }
  window.__realFetch = window.fetch.bind(window);
  window.fetch = function (url, o) {
    if (!o || !o.method || o.method.toUpperCase() === "GET") {
      return String(url).indexOf(OFF) >= 0 ? Promise.resolve(new Response("", { status: 503 })) : window.__realFetch(url, o);
    }
    if (o.body && o.body.get && o.body.get("type") && o.body.get("w")) { return widget(o.body); }
    // Anheften in der Navigation und Verschieben im Kanban klappen bis zum Neuladen
    if (o.body && o.body.get && (o.body.get("key") || o.body.get("column") || o.body.get("to"))) { return Promise.resolve(new Response(null, { status: 204 })); }
    say();
    return Promise.resolve(new Response("", { status: 503 }));
  };

  // Gestarteter Job: Zeilen nacheinander einblenden, der Status folgt am Schluss
  function replay() {
    var log = document.getElementById("log"), state = document.getElementById("run-state"), lines = log ? Array.prototype.slice.call(log.querySelectorAll(".ln")) : [];
    if (!lines.length) { return; }
    say("Live demo: replaying the output of an earlier job");
    document.body.classList.add("demo-replay");
    var done = state.innerHTML, n = 0, step = Math.max(1, Math.round(lines.length / 160));
    state.innerHTML = '<span class="st-pill st-run"><i class="spin" aria-hidden="true"></i><span>Running</span></span>';
    lines.forEach(function (l) { l.classList.add("demo-wait"); });
    var tick = window.setInterval(function () {
      for (var i = 0; i < step && n < lines.length; i++) { lines[n++].classList.remove("demo-wait"); }
      log.scrollTop = log.scrollHeight;
      if (n >= lines.length) { window.clearInterval(tick); state.innerHTML = done; document.body.classList.remove("demo-replay"); }
    }, 70);
  }
  window.addEventListener("load", function () { 
    if (window.location.hash === "#replay") { replay(); }
    if (window.location.hash === "#similar") { say("Live demo: showing a similar page, not every job and filter is included"); }
  });
})();
