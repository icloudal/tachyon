// Tachyon: Navigation ein-/ausblenden (Strg+B) und Live-Ausgabe der Läufe (Mitlaufen, Filter, Suche)
(function () {
  "use strict";
  // Grosse Bildschirme: alles gleichmässig grösser. Es zählt das Fenster auf dem Bildschirm (outerWidth), nicht die Breite der
  // Seite. So wirkt der Zoom des Browsers wie überall: hinein wird grösser, hinaus kleiner
  function screenScale() {
    var wide = window.outerWidth || window.innerWidth, z = wide >= 3800 ? 2 : wide >= 3300 ? 1.75 : wide >= 2700 ? 1.5 : wide >= 2200 ? 1.25 : 1;
    // Stark hineingezoomt bleibt sonst zu wenig Breite für die Anordnung mit Navigation
    z = Math.max(1, Math.min(z, window.innerWidth / 1100));
    var now = String(Math.round(z * 100) / 100), root = document.documentElement;
    if (root.style.getPropertyValue("--z") !== now) { root.style.setProperty("--z", now); }
  }
  screenScale();
  window.addEventListener("resize", screenScale);
  // Übersetzte Texte kommen vom Server (templates/ui/_js_strings.html), Deutsch als Rückfall
  function t(key, fallback) {
    var el = document.getElementById("i18n");
    return (el && el.getAttribute("data-" + key)) || fallback;
  }
  // Zustand als Cookie, damit der Server die Seite gleich richtig rendert (kein Springen beim Laden)
  function write(mini) {
    var secure = window.location.protocol === "https:" ? "; Secure" : "";
    document.cookie = "tachyon_nav=" + (mini ? "mini" : "full") + "; Path=/; Max-Age=31536000; SameSite=Lax" + secure;
  }
  function apply(collapsed) {
    document.body.classList.toggle("nav-collapsed", collapsed);
    var btn = document.getElementById("nav-toggle");
    if (btn) { btn.setAttribute("aria-expanded", collapsed ? "false" : "true"); }
  }
  // Ein Startknopf pro Job-Template: das Fenster fragt nach dem Modus, Check-Mode ist vorgewählt. Ohne JavaScript führt der
  // Knopf auf die Startseite mit derselben Wahl
  function setupStart() {
    var dlg = document.getElementById("start-dialog");
    if (!dlg) { return; }
    var form = dlg.querySelector("form"), modes = form.elements.mode, note = dlg.querySelector("small[data-free]"), more = dlg.querySelector(".start-more");
    document.addEventListener("click", function (e) {
      var btn = e.target.closest && e.target.closest("[data-start]");
      if (!btn || e.ctrlKey || e.metaKey || e.shiftKey) { return; }
      e.preventDefault();
      var locked = btn.hasAttribute("data-locked");
      form.action = btn.getAttribute("data-start");
      document.getElementById("start-title").textContent = btn.getAttribute("data-name");
      document.getElementById("start-on").textContent = btn.getAttribute("data-on");
      modes[0].checked = true; modes[1].disabled = locked;
      note.textContent = note.getAttribute(locked ? "data-locked" : "data-free");
      more.hidden = !btn.hasAttribute("data-options"); more.href = btn.href;
      dlg.showModal();
      modes[0].focus();
    });
    dlg.querySelector("[data-close]").addEventListener("click", function () { dlg.close(); });
  }
  // Knopf mit data-dialog öffnet zuerst den Dialog. Ohne JavaScript sendet er sein Formular
  document.addEventListener("click", function (e) {
    var btn = e.target.closest && e.target.closest("[data-dialog]"), dlg = btn && document.getElementById(btn.getAttribute("data-dialog"));
    if (!dlg || !dlg.showModal) { return; }
    e.preventDefault();
    dlg.querySelector("[data-close]").onclick = function () { dlg.close(); };
    dlg.showModal();
  });
  // In anderes Projekt kopieren: «Alle» pro Gruppe, und die Vorschau folgt der Wahl
  document.addEventListener("change", function (e) {
    var el = e.target;
    if (el.matches(".copy-pick input[type=checkbox]")) {
      var list = el.closest(".copy-list"), all = list.querySelector("[data-check-all]"), boxes = Array.prototype.slice.call(list.querySelectorAll("[name=pick]"));
      if (el === all) { boxes.forEach(function (b) { b.checked = all.checked; }); }
      else if (all) { all.checked = boxes.every(function (b) { return b.checked; }); }
    } else if (el.matches("select[data-preview]")) {
      var show = document.createElement("input");
      show.type = "hidden"; show.name = "zeigen"; show.value = "1";
      el.form.appendChild(show); el.form.submit();
    }
  });
  // Projektsymbol: eigenes Bild im Browser auf 128 × 128 Pixel verkleinern und als PNG mitschicken
  function setupProjectIcon() {
    var box = document.querySelector(".icon-pick");
    if (!box) { return; }
    var file = box.querySelector("input[type=file]"), own = box.querySelector(".icon-own"), out = box.querySelector("[name=icon_png]");
    function failed() { window.alert(box.getAttribute("data-failed")); file.value = ""; }
    file.addEventListener("change", function () {
      if (!file.files.length) { return; }
      var reader = new FileReader();
      reader.onerror = failed;
      reader.onload = function () {
        var img = new Image();
        img.onerror = failed;
        img.onload = function () {
          var size = 128, w = img.naturalWidth || size, h = img.naturalHeight || size, k = size / Math.max(w, h), c = document.createElement("canvas");
          c.width = c.height = size;
          var ctx = c.getContext("2d");
          ctx.imageSmoothingQuality = "high";
          try {
            ctx.drawImage(img, (size - w * k) / 2, (size - h * k) / 2, w * k, h * k);
            out.value = c.toDataURL("image/png");
          } catch (e) { failed(); return; }
          own.querySelector("img").src = out.value;
          own.hidden = false;
          own.querySelector("input").checked = true;
          file.value = "";
        };
        img.src = reader.result;
      };
      reader.readAsDataURL(file.files[0]);
    });
  }
  // Neues Projekt: der Kurzname folgt dem Namen, bis man ihn selbst ändert
  function setupSlug() {
    document.querySelectorAll("[data-slug-from]").forEach(function (slug) {
      var name = slug.form.elements[slug.getAttribute("data-slug-from")], own = slug.value !== "";
      slug.addEventListener("input", function () { own = slug.value !== ""; });
      name.addEventListener("input", function () {
        if (own) { return; }
        slug.value = name.value.toLowerCase().replace(/ä/g, "ae").replace(/ö/g, "oe").replace(/ü/g, "ue").replace(/ß/g, "ss")
          .normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/[^a-z0-9]+/g, "-").slice(0, 60).replace(/^-+|-+$/g, "");
      });
    });
  }
  // Handy: Navigation als Menü über dem Inhalt. Schliesst mit ×, Esc, Tippen daneben oder Wischen nach links
  var phone = window.matchMedia("(max-width: 860px)");
  function drawer(open) {
    var nav = document.querySelector(".nav"), btn = document.getElementById("nav-toggle");
    document.body.classList.toggle("nav-open", open);
    btn.setAttribute("aria-expanded", String(open));
    document.querySelectorAll(".appbar, .content, .statusbar").forEach(function (el) { el.inert = open; });
    if (open) { (nav.querySelector("a[aria-current=page]") || nav.querySelector("a")).focus({ preventScroll: true }); } else { btn.focus({ preventScroll: true }); }
  }
  function setupDrawer() {
    var nav = document.querySelector(".nav"), back = document.getElementById("nav-back"), x0 = null, y0 = 0;
    if (!nav || !back) { return; }
    // Die Mini-Ansicht gibt es nur auf grossen Bildschirmen
    var mini = document.body.classList.contains("nav-collapsed");
    function size() {
      if (phone.matches) { apply(false); document.getElementById("nav-toggle").setAttribute("aria-expanded", "false"); } else { if (document.body.classList.contains("nav-open")) { drawer(false); } apply(mini); }
    }
    phone.addEventListener("change", function () { if (phone.matches) { mini = document.body.classList.contains("nav-collapsed"); } size(); });
    if (phone.matches) { size(); }
    function close() { if (document.body.classList.contains("nav-open")) { drawer(false); } }
    back.addEventListener("click", close);
    document.getElementById("nav-close").addEventListener("click", close);
    document.addEventListener("keydown", function (e) { if (e.key === "Escape") { close(); } });
    nav.addEventListener("touchstart", function (e) { x0 = e.touches[0].clientX; y0 = e.touches[0].clientY; }, { passive: true });
    nav.addEventListener("touchend", function (e) {
      var t = e.changedTouches[0];
      if (x0 !== null && x0 - t.clientX > 60 && Math.abs(t.clientY - y0) < 50) { close(); }
      x0 = null;
    }, { passive: true });
    window.addEventListener("pageshow", function (e) { if (e.persisted) { close(); } });
  }
  function toggleNav() {
    if (phone.matches) { drawer(!document.body.classList.contains("nav-open")); return; }
    var c = !document.body.classList.contains("nav-collapsed"); apply(c); write(c);
  }

  // Design: hell/dunkel umschalten; ohne Wahl folgt Tachyon dem System. Cookie, damit der Server richtig rendert
  function setupTheme() {
    var btn = document.getElementById("theme-toggle");
    if (!btn) { return; }
    btn.addEventListener("click", function () {
      var root = document.documentElement;
      var current = root.getAttribute("data-theme") ||
        (window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
      var next = current === "dark" ? "light" : "dark";
      root.setAttribute("data-theme", next);
      var secure = window.location.protocol === "https:" ? "; Secure" : "";
      document.cookie = "tachyon_theme=" + next + "; Path=/; Max-Age=31536000; SameSite=Lax" + secure;
    });
  }

  // Hinweise (data-tip): ein einziges Feld für die ganze App, darum schneidet sie nichts ab. In Diagrammen folgt es der Maus
  // und zeigt Name und Wert in Spalten, sonst steht es über oder unter dem Element. Auch title-Texte erscheinen so statt
  // im Kästchen des Browsers
  function setupTips() {
    var box = document.createElement("div"), shown = null, timer = 0;
    box.setAttribute("role", "tooltip"); box.hidden = true;
    function target(e) {
      var el = e.target.closest && e.target.closest("[data-tip], [title]");
      if (el && el.hasAttribute("title")) {
        if (!el.hasAttribute("data-tip")) { el.setAttribute("data-tip", el.getAttribute("title")); }
        el.removeAttribute("title");
      }
      return el && el.getAttribute("data-tip") ? el : null;
    }
    function hide() { window.clearTimeout(timer); box.hidden = true; shown = null; }
    function fill(el, chart) {
      var lines = el.getAttribute("data-tip").split("\n"), marks = (el.getAttribute("data-marks") || "").split(" ");
      box.className = chart ? "chart-tip" : "ui-tip";
      box.replaceChildren();
      if (!chart) { box.textContent = lines.join("\n"); }
      else {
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
        // Farben des Widgets übernehmen
        var widget = el.closest(".dash-widget"), board = widget && widget.parentNode.closest("[class*=col-]");
        var own = widget && /(?:^| )(col-\w+)(?: |$)/.exec(widget.className);
        var base = board && /(?:^| )(col-\d+)(?: |$)/.exec(board.className);
        [base, own].forEach(function (m) { if (m) { box.className = box.className.replace(/ ?\bcol-\w+\b/, ""); box.classList.add(m[1]); } });
      }
      (el.closest("dialog") || document.body).appendChild(box);
    }
    function zoom() { return parseFloat(window.getComputedStyle(document.documentElement).zoom) || 1; }
    function put(left, top) {
      var z = zoom(), r = box.getBoundingClientRect();
      box.style.left = Math.max(8, Math.min(left, window.innerWidth - r.width - 8)) / z + "px";
      box.style.top = Math.max(8, Math.min(top, window.innerHeight - r.height - 8)) / z + "px";
    }
    function follow(x, y) {
      var gap = 14 * zoom(), r = box.getBoundingClientRect();
      put(x + gap + r.width > window.innerWidth - 8 ? x - gap - r.width : x + gap, y + gap + r.height > window.innerHeight - 8 ? y - gap - r.height : y + gap);
    }
    function anchor(el) {
      var gap = 7 * zoom(), at = el.getBoundingClientRect(), r = box.getBoundingClientRect(), head = el.closest(".appbar, .page-head, .dash-tabs");
      var above = at.top - gap - r.height, below = at.bottom + gap;
      put(at.left + at.width / 2 - r.width / 2, (head || above < 8) && below + r.height < window.innerHeight - 8 ? below : above);
    }
    function open(el, chart, x, y) {
      if (!el.isConnected) { return; }
      shown = el; fill(el, chart); box.hidden = false;
      if (chart && x !== undefined) { follow(x, y); } else { anchor(el); }
    }
    document.addEventListener("pointermove", function (e) {
      if (e.pointerType === "touch") { return; }
      var el = target(e), chart = el && !!el.closest(".dash-body");
      if (!el || e.buttons) { if (shown || timer) { hide(); } return; }
      if (chart) {
        if (el === shown) { follow(e.clientX, e.clientY); } else { window.clearTimeout(timer); open(el, true, e.clientX, e.clientY); }
      } else if (el !== shown) {
        // Kurz warten, damit beim Überfahren nichts flackert
        hide(); shown = el;
        timer = window.setTimeout(function () { open(el, false); }, 280);
      }
    });
    // Finger: nur die Hilfe-Knöpfe zeigen beim Antippen etwas
    document.addEventListener("click", function (e) {
      var el = target(e);
      if (el && el.classList.contains("info-tip") && box.hidden) { open(el, false); } else { hide(); }
    });
    document.addEventListener("focusin", function (e) {
      var el = target(e);
      if (el && el === e.target && el.matches(":focus-visible") && !el.matches("input, textarea")) { hide(); open(el, !!el.closest(".dash-body")); }
    });
    document.addEventListener("focusout", hide);
    document.addEventListener("scroll", hide, true);
    document.addEventListener("pointerleave", hide);
    document.addEventListener("keydown", function (e) { if (e.key === "Escape") { hide(); } });
    document.addEventListener("htmx:afterSettle", function () { if (shown && !shown.isConnected) { hide(); } });
    document.addEventListener("dash-shown", hide);
  }

  // Globale Suche: Taste «/» springt ins Suchfeld (nicht in Eingabefeldern)
  function setupSearchKey() {
    var input = document.getElementById("global-search");
    if (!input) { return; }
    document.addEventListener("keydown", function (e) {
      if (e.key !== "/" || e.ctrlKey || e.metaKey || e.altKey) { return; }
      var tag = (e.target.tagName || "").toLowerCase();
      if (tag === "input" || tag === "textarea" || tag === "select" || e.target.isContentEditable) { return; }
      e.preventDefault();
      input.focus();
    });
  }

  // Wiederherstellungscodes: «Weiter» erst nach Herunterladen oder Drucken
  function setupCodes() {
    var next = document.getElementById("codes-continue");
    if (!next) { return; }
    var printed = document.getElementById("codes-printed");
    var marks = document.querySelectorAll("[data-codes-saved]");
    for (var i = 0; i < marks.length; i++) {
      marks[i].addEventListener("click", function (e) {
        if (e.currentTarget.hasAttribute("data-print")) { window.print(); if (printed) { printed.value = "1"; } }
        next.disabled = false;
      });
    }
  }

  // Inventar: nur die Felder zeigen, die zur gewählten Art passen
  function setupCredentialKind() {
    var kind = document.getElementById("id_kind");
    if (kind) {
      kind.addEventListener("change", function () {
        var own = /^typ-(\d+)$/.exec(kind.value);
        if (!own && !kind.hasAttribute("data-own-type")) { return; }
        // Name und Beschreibung mitnehmen, Geheimnisse nie: sie stünden sonst in der Adresse
        var to = new URLSearchParams({ typ: own ? own[1] : kind.value });
        ["name", "description"].forEach(function (n) { var x = document.getElementById("id_" + n); if (x && x.value) { to.set(n, x.value); } });
        document.dispatchEvent(new Event("form-leave"));
        window.location.search = "?" + to;
      });
    }
    var user = document.getElementById("id_username");
    var row = user && (user.closest("form > div") || user.parentElement);
    if (!kind || !row) { return; }
    var params = document.querySelectorAll("[data-cred-kind]");
    function update() {
      row.hidden = kind.value !== "ssh_key";
      Array.prototype.forEach.call(params, function (el) {
        var r = el.closest("form > div") || el.parentElement;
        if (r) { r.hidden = el.getAttribute("data-cred-kind") !== kind.value; }
      });
    }
    kind.addEventListener("change", update);
    update();
  }

  function setupInventoryKind() {
    var kind = document.getElementById("id_kind");
    var content = document.getElementById("id_content");
    var repo = document.getElementById("id_repository");
    if (!kind || !content || !repo) { return; }
    var groups = {
      "static": ["id_content", "id_fmt"],
      "repo": ["id_repository", "id_path"],
      "plugin": ["id_source", "id_credential", "id_content"],
      "combined": ["id_sources", "id_pattern"]
    };
    var all = ["id_content", "id_fmt", "id_repository", "id_path", "id_source", "id_credential", "id_sources", "id_pattern"];
    function update() {
      var visible = groups[kind.value] || [];
      all.forEach(function (id) {
        var el = document.getElementById(id);
        var row = el && (el.closest("form > div") || el.parentElement);
        if (row) { row.hidden = visible.indexOf(id) < 0; }
      });
    }
    // Dynamisch: bei leerer Konfiguration ein Beispiel für die gewählte Quelle einsetzen
    var source = document.getElementById("id_source");
    var examplesEl = document.getElementById("plugin-examples");
    if (source && examplesEl) {
      var examples = JSON.parse(examplesEl.textContent);
      source.addEventListener("change", function () {
        var current = content.value.trim();
        var isExample = Object.keys(examples).some(function (k) { return examples[k].trim() === current; });
        if ((current === "" || isExample) && examples[source.value]) { content.value = examples[source.value]; }
      });
    }
    kind.addEventListener("change", update);
    update();
  }

  // Job-Template: Playbook oder «Rolle ausführen», nur die passenden Felder zeigen
  function setupTemplateKind() {
    var kind = document.getElementById("id_kind");
    var role = document.getElementById("id_role_path");
    if (!kind || !role) { return; }
    var groups = { "playbook": ["id_playbook"], "role": ["id_role_path", "id_role_tasks", "role-loader"] };
    // «Rollen laden» direkt unter die Felder der Rolle setzen
    var loader = document.getElementById("role-loader");
    var tasksRow = document.getElementById("id_role_tasks");
    tasksRow = tasksRow && (tasksRow.closest(".fld") || tasksRow.parentElement);
    if (loader && tasksRow) { tasksRow.insertAdjacentElement("afterend", loader); }
    function update() {
      Object.keys(groups).forEach(function (k) {
        groups[k].forEach(function (id) {
          var el = document.getElementById(id);
          var row = el && (el.id === "role-loader" ? el : (el.closest(".fld") || el.parentElement));
          if (row) { row.hidden = kind.value !== k; }
        });
      });
    }
    kind.addEventListener("change", update);
    update();
  }

  // Backup-Ziel: nur die Felder zeigen, die zur gewählten Art passen (data-kinds am Feld)
  function setupFieldKinds() {
    var radios = document.querySelectorAll(".bk-kinds input[name=kind]"), fields = document.querySelectorAll("[data-kinds]");
    if (!radios.length) { return; }
    function update() {
      var kind = document.querySelector(".bk-kinds input[name=kind]:checked");
      fields.forEach(function (el) {
        var row = el.closest("form > div, .form-grid > div");
        if (row) { row.hidden = !kind || el.getAttribute("data-kinds").split(" ").indexOf(kind.value) < 0; }
      });
      if (!kind) { return; }
      document.querySelectorAll("[data-guide]").forEach(function (el) { el.hidden = el.getAttribute("data-guide") !== kind.value; });
      // Name, Hilfe und Beispiel des Felds passend zur Art: «Passwort» bei SMB, «Secret Access Key» bei S3
      document.querySelectorAll("[data-label-" + kind.value + "]").forEach(function (el) {
        var label = document.querySelector('label[for="' + el.id + '"]'), row = label && label.parentNode, tip = row && row.querySelector(".info-tip");
        var help = el.getAttribute("data-help-" + kind.value);
        if (!label) { return; }
        label.textContent = el.getAttribute("data-label-" + kind.value);
        el.placeholder = el.getAttribute("data-example-" + kind.value) || "";
        if (!tip && help) { tip = document.getElementById("bk-info").content.firstElementChild.cloneNode(true); row.appendChild(tip); }
        if (tip) { tip.hidden = !help; tip.setAttribute("aria-label", help); tip.setAttribute("data-tip", help); }
      });
    }
    radios.forEach(function (r) { r.addEventListener("change", update); });
    update();
  }

  // Gewähltes Playbook (oder Rolle mit Task-Datei) und was es laut Repository benutzt, siehe repos/targets.py
  function chosenTarget() {
    var kind = document.getElementById("id_kind"), role = kind && kind.value === "role";
    var input = document.getElementById(role ? "id_role_path" : "id_playbook"), tasks = document.getElementById("id_role_tasks");
    var path = input ? input.value.trim().replace(/\/+$/, "") : "", file = role ? (tasks && tasks.value.trim()) || "main" : "";
    var hit = path && Array.prototype.find.call(document.querySelectorAll("#repo-targets span"), function (s) {
      return s.getAttribute("data-path") === path && s.getAttribute("data-file") === file;
    });
    if (!hit) { return null; }
    function list(name) { return (hit.getAttribute(name) || "").split(",").filter(Boolean); }
    return { name: path.split("/").pop(), tags: list("data-tags"), never: list("data-never"), serial: hit.getAttribute("data-serial"), open: hit.hasAttribute("data-open") };
  }
  // In Worten, was mit diesen Tags läuft: ein Tag mit «never» allein lässt alles andere weg, das übersieht man leicht
  function tagPlan(out, words, target, chosen, skip) {
    out.hidden = !target || target.open || !!skip || (!target.never.length && !chosen.length);
    if (out.hidden) { return; }
    var all = chosen.indexOf("all") >= 0, asked = chosen.filter(function (v) { return v !== "all"; });
    var extra = asked.filter(function (v) { return target.never.indexOf(v) >= 0; }), rest = target.never.filter(function (v) { return asked.indexOf(v) < 0; });
    var kind = asked.length && !all ? "only" : extra.length ? "with" : rest.length ? "except" : "all";
    out.textContent = words.getAttribute("data-" + kind).replace("{t}", (kind === "only" ? asked : kind === "with" ? extra : rest).join(", "));
  }
  // Passt ein Playbook oder eine Rolle nicht zum gewählten Zielsystem? Unbekanntes passt immer
  function otherSystem(path) {
    var select = document.getElementById("id_platform"), own = select ? select.value : "";
    var hit = Array.prototype.find.call(document.querySelectorAll("#repo-systems span"), function (s) { return s.getAttribute("data-path") === path; });
    var system = hit && hit.getAttribute("data-system");
    return system === "unix" ? own === "windows" : system === "windows" && own !== "" && own !== "windows";
  }

  // Zielsystem: nur passende Felder zeigen und warnen, wenn Playbook oder Rolle für ein anderes System geschrieben ist
  function setupPlatform() {
    var select = document.getElementById("id_platform");
    if (!select) { return; }
    function fields() {
      document.querySelectorAll("[data-not-for]").forEach(function (el) {
        var row = el.closest(".is-check, .fld");
        if (row) { row.hidden = el.getAttribute("data-not-for").split(" ").indexOf(select.value) >= 0; }
      });
      // Benutzer und Passwort für become nur, wenn become an ist (oder schon etwas eingetragen)
      var become = document.getElementById("id_become");
      ["id_become_user", "id_become_credential"].forEach(function (id) {
        var x = document.getElementById(id), line = x && x.closest(".fld");
        if (line && become && !become.checked && !x.value) { line.hidden = true; }
      });
      document.querySelectorAll(".role-pick-list li").forEach(function (li) { li.hidden = otherSystem(li.getAttribute("data-path")); });
      // Der Haupt-Key steht nicht noch einmal unter «Weitere SSH-Keys»
      var key = document.getElementById("id_ssh_credential");
      document.querySelectorAll("input[name=extra_ssh_credentials]").forEach(function (c) {
        c.closest("label").parentElement.hidden = !!key && c.value === key.value;
        // Ohne Haupt-Key gibt es auch keine weiteren
        var row = c.closest(".fld");
        if (row) { row.hidden = !!key && !key.value; }
      });
    }
    function warn() {
      var known = document.getElementById("repo-systems"), own = select.value;
      ["id_playbook", "id_role_path"].forEach(function (id) {
        var input = document.getElementById(id), note = document.querySelector(".os-warn[data-for=" + id + "]"), hit = null;
        if (!input || !note || !known) { return; }
        var path = input.value.trim().replace(/\/+$/, "");
        known.querySelectorAll("span").forEach(function (s) { if (s.getAttribute("data-path") === path) { hit = s; } });
        var bad = !!hit && otherSystem(path);
        note.hidden = !bad;
        note.textContent = bad ? known.getAttribute(own === "windows" ? "data-windows" : "data-unix").replace("{m}", hit.getAttribute("data-module")) : "";
      });
    }
    select.addEventListener("change", function () { fields(); warn(); });
    document.addEventListener("change", function (e) { if (e.target.id === "id_ssh_credential" || e.target.id === "id_become") { fields(); } });
    document.addEventListener("input", function (e) { if (e.target.id === "id_playbook" || e.target.id === "id_role_path") { warn(); } });
    document.addEventListener("change", function (e) { if (e.target.id === "id_playbook" || e.target.id === "id_role_path") { warn(); } });
    document.body.addEventListener("htmx:afterSwap", function (e) { if (e.detail.target && e.detail.target.id === "repo-options") { window.setTimeout(function () { fields(); warn(); }, 0); } });
    fields();
  }

  // Ad-hoc: nur Module, die auf dem gewählten Zielsystem laufen, und ein passendes Beispiel
  function setupAdhoc() {
    var system = document.getElementById("id_platform"), module = document.getElementById("id_module"), args = document.getElementById("id_args");
    if (!system || !module || !args) { return; }
    var all = Array.prototype.slice.call(module.options), linux = args.placeholder;
    function fit() {
      var own = system.value, chosen = module.value;
      var fits = all.filter(function (o) { return !own || (own === "windows") === /(^|\.)win_\w+$/.test(o.value); });
      module.replaceChildren.apply(module, fits);
      if (fits.some(function (o) { return o.value === chosen; })) { module.value = chosen; } else { module.selectedIndex = 0; }
      args.placeholder = own === "windows" ? "Get-Service" : linux;
      module.dispatchEvent(new Event("dd-refresh"));
    }
    system.addEventListener("change", fit);
    fit();
  }

  // Zugeklappte Abschnitte (details.form-fold): bei ungültigen Feldern öffnen
  function setupFolds() {
    // Ein ungültiges Feld in einem zugeklappten Abschnitt würde das Speichern sonst ohne Meldung verhindern
    document.addEventListener("invalid", function (e) {
      var fold = e.target.closest && e.target.closest("details.form-fold");
      if (fold) { fold.open = true; }
    }, true);
  }

  // Benachrichtigung: Teams (Webhook-URL) oder E-Mail (Empfänger)
  function setupChannelKind() {
    var kind = document.getElementById("id_kind");
    var hook = document.getElementById("id_webhook_url");
    if (!kind || !hook) { return; }
    // Alle Arten ausser E-Mail senden an eine Webhook-URL
    var groups = { "url": ["id_webhook_url", "channel-url-note"], "email": ["id_recipients"] };
    // Beispiel-Adresse je nach Art, damit klar ist, welche URL gemeint ist
    var examples = {
      teams: "https://….logic.azure.com/workflows/…",
      slack: "https://hooks.slack.com/services/…",
      mattermost: "https://chat.firma.ch/hooks/…",
      webhook: "https://siem.firma.ch/tachyon"
    };
    function update() {
      var active = kind.value === "email" ? "email" : "url";
      hook.placeholder = examples[kind.value] || "";
      Object.keys(groups).forEach(function (k) {
        groups[k].forEach(function (id) {
          var el = document.getElementById(id);
          var row = el && (el.id === "channel-url-note" ? el : (el.closest("form > div") || el.parentElement));
          if (row) { row.hidden = active !== k; }
        });
      });
    }
    kind.addEventListener("change", update);
    update();
  }

  // Secret-Store: Felder je nach Art und Anmeldung; Credential: Referenz nur bei externem Tresor
  function setupStoreKind() {
    var kind = document.getElementById("id_kind");
    var auth = document.getElementById("id_auth");
    if (kind && auth && document.getElementById("id_mount")) {
      var row = function (id) { var el = document.getElementById(id); return el && (el.closest("form > div") || el.parentElement); };
      var update = function () {
        var vault = kind.value === "vault";
        ["id_mount", "id_namespace", "id_auth"].forEach(function (id) { var r = row(id); if (r) { r.hidden = !vault; } });
        var r = row("id_role_id"); if (r) { r.hidden = !(vault && auth.value === "approle"); }
        ["id_tenant_id", "id_client_id"].forEach(function (id) { var r2 = row(id); if (r2) { r2.hidden = vault; } });
      };
      kind.addEventListener("change", update); auth.addEventListener("change", update); update();
    }
    // Zeitfenster: Felder je nach Wiederholung
    var repeat = document.getElementById("id_repeat");
    if (repeat && document.getElementById("id_starts_at")) {
      var repeatRows = function () {
        var once = repeat.value === "once";
        [["id_weekdays", once], ["id_start_time", once], ["id_end_time", once], ["id_starts_at", !once], ["id_ends_at", !once]].forEach(function (p) {
          var el = document.getElementById(p[0]), r = el && (el.closest("form > div") || el.parentElement);
          if (r) { r.hidden = p[1]; }
        });
      };
      repeat.addEventListener("change", repeatRows); repeatRows();
    }
    var store = document.getElementById("id_store");
    var ref = document.getElementById("id_external_ref");
    if (store && ref) {
      var refRow = ref.closest("form > div") || ref.parentElement;
      var secret = document.getElementById("id_secret");
      var secretRow = secret && (secret.closest("form > div") || secret.parentElement);
      var upd = function () {
        refRow.hidden = store.value === "";
        if (secretRow) { secretRow.hidden = store.value !== ""; }
      };
      store.addEventListener("change", upd); upd();
    }
  }

  function setupLog() {
    var log = document.getElementById("log");
    if (!log) { return; }
    var follow = document.getElementById("log-follow");
    var important = document.getElementById("log-important");
    var search = document.getElementById("log-search");
    var userScrolled = false;
    var max = parseInt(log.getAttribute("data-max") || "0", 10);
    var more = document.getElementById("log-more");
    // Bei sehr langen Ausgaben nur die letzten Zeilen im Browser halten, der Rest steht in der Textdatei
    function trim() {
      if (!max) { return; }
      var extra = log.children.length - max;
      if (extra <= 0) { return; }
      for (var i = 0; i < extra; i++) { log.removeChild(log.firstElementChild); }
      if (more) { more.hidden = false; }
    }
    var foldBtn = document.getElementById("log-fold");
    var errorBtn = document.getElementById("log-error");
    var seconds = {}, loadedAt = 0, errorPos = -1, queued = false;
    var FAILED = /^(fatal|failed): \[|UNREACHABLE!|^\s*(\[ERROR\]|ERROR!)/;
    function clock(s) {
      if (s < 10) { return s.toFixed(1) + " s"; }
      if (s < 60) { return Math.round(s) + " s"; }
      s = Math.round(s);
      var m = Math.floor(s / 60), h = Math.floor(m / 60);
      var two = function (n) { return (n < 10 ? "0" : "") + n; };
      return h ? h + ":" + two(m % 60) + ":" + two(s % 60) : m + ":" + two(s % 60);
    }
    // Ausgabe nach Tasks gliedern: Überschriften klappen ihren Abschnitt zu und zeigen Dauer und Ergebnis
    function group() {
      queued = false;
      var head = null, tasks = 0, folded = 0, changed = 0, failed = 0, bad = 0;
      function close() {
        if (!head) { return; }
        var info = [];
        if (changed) { info.push(changed + " changed"); }
        if (failed) { info.push(failed + " failed"); }
        var sec = seconds[head.getAttribute("data-n")];
        if (sec !== undefined) { info.push(clock(sec)); }
        var text = info.join("  ·  ");
        if (head.getAttribute("data-info") !== text) { head.setAttribute("data-info", text); }
        head.classList.toggle("quiet", !changed && !bad);
        head.classList.toggle("has-failed", failed > 0);
      }
      for (var el = log.firstElementChild; el; el = el.nextElementSibling) {
        var c = el.classList;
        if (c.contains("l-task")) {
          close();
          head = el; changed = failed = bad = 0; tasks++;
          if (!el.hasAttribute("role")) {
            el.setAttribute("role", "button"); el.setAttribute("tabindex", "0"); el.setAttribute("aria-expanded", "true");
            var m = /^(.*?)(\s*\*{3,}\s*)$/.exec(el.textContent);
            if (m) {
              // Sternchen nur ausblenden: Kopieren und Suchen sehen die ganze Zeile
              var stars = document.createElement("span");
              stars.className = "stars"; stars.textContent = m[2];
              el.textContent = m[1]; el.appendChild(stars);
            }
            if (foldBtn && foldBtn.getAttribute("aria-pressed") === "true") { c.add("is-folded"); el.setAttribute("aria-expanded", "false"); }
          }
          if (c.contains("is-folded")) { folded++; }
        } else if (c.contains("l-play")) {
          close(); head = null;
        } else if (head) {
          c.toggle("folded", head.classList.contains("is-folded"));
          if (c.contains("l-changed")) { changed++; }
          else if (c.contains("l-failed") && FAILED.test(el.textContent)) { failed++; bad++; }
          else if (failed && el.textContent.trim() === "...ignoring") { failed--; }
        }
      }
      close();
      if (foldBtn) {
        foldBtn.hidden = tasks < 2;
        var all = tasks > 0 && folded === tasks;
        foldBtn.setAttribute("aria-pressed", all ? "true" : "false");
        foldBtn.textContent = foldBtn.getAttribute(all ? "data-unfold" : "data-fold");
      }
      if (errorBtn) {
        var n = failures().length;
        errorBtn.hidden = !n;
        errorBtn.lastElementChild.textContent = t("next-error", "Nächster Fehler") + " (" + n + ")";
      }
    }
    function later() { if (!queued) { queued = true; window.requestAnimationFrame(group); } }
    function setFold(head, on) {
      head.classList.toggle("is-folded", on);
      head.setAttribute("aria-expanded", on ? "false" : "true");
    }
    // Zeilen mit einem Fehler, ohne solche, die das Playbook ignoriert
    function failures() {
      return Array.prototype.filter.call(log.querySelectorAll(".ln.l-failed"), function (el) {
        if (!FAILED.test(el.textContent)) { return false; }
        for (var next = el.nextElementSibling; next; next = next.nextElementSibling) {
          if (next.classList.contains("l-task") || next.classList.contains("l-play") || next.classList.contains("l-failed")) { break; }
          if (next.textContent.trim() === "...ignoring") { return false; }
        }
        return true;
      });
    }
    function loadTimes(force) {
      var now = Date.now();
      if (!log.dataset.tasksUrl || (!force && now - loadedAt < 5000) || !log.querySelector(".l-task")) { return; }
      loadedAt = now;
      fetch(log.dataset.tasksUrl, { credentials: "same-origin" }).then(function (r) { return r.ok ? r.json() : null; })
        .then(function (data) {
          if (!data) { return; }
          seconds = data.tasks; later();
          if (data.running !== null && data.running !== undefined) { startedAt = Date.now() - data.running * 1000; }
        }).catch(function () {});
    }
    // Lange Tasks (z. B. Windows-Updates) schweigen bis zum Schluss: zeigen, wie lange und auf welche Hosts gewartet wird
    var startedAt = Date.now(), waitBox = document.getElementById("log-wait"), waitTask = null, waitDone = false;
    var RESULT = /^(ok|changed|skipping|fatal|failed|included): \[([^\]]+)\]/, GONE = /^(fatal|failed): /;
    function clock(ms) {
      var s = Math.floor(ms / 1000), h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60, p = function (n) { return (n < 10 ? "0" : "") + n; };
      return h ? h + ":" + p(m) + ":" + p(s % 60) : m + ":" + p(s % 60);
    }
    function answered(head) {
      var seen = {}, items = false;
      for (var el = head && head.nextElementSibling; el && !el.classList.contains("l-task") && !el.classList.contains("l-play"); el = el.nextElementSibling) {
        var m = RESULT.exec(el.textContent);
        if (!m) { continue; }
        // «ok: [host] => (item=…)» ist erst ein Teil: bei einer Schleife weiss man nicht, wann der Host fertig ist
        if (/\(item=/.test(el.textContent)) { items = true; }
        var ignored = el.nextElementSibling && el.nextElementSibling.textContent.trim() === "...ignoring";
        seen[m[2].split(" ")[0]] = !GONE.test(el.textContent) || !!ignored;
      }
      return { seen: seen, items: items };
    }
    function waiting() {
      if (!waitBox) { return; }
      var heads = log.querySelectorAll(".l-task"), head = heads[heads.length - 1];
      if (waitDone || !head || /^PLAY RECAP/.test((log.lastElementChild || head).textContent)) { waitBox.hidden = true; return; }
      if (head !== waitTask) { if (waitTask) { startedAt = Date.now(); } waitTask = head; }
      var ms = Date.now() - startedAt;
      waitBox.hidden = ms < 10000;
      if (waitBox.hidden) { return; }
      var now = answered(head), names = [], text = waitBox.getAttribute("data-since").replace("{t}", clock(ms));
      // Der Task davor im selben Play zeigt, welche Hosts mitmachen
      for (var i = heads.length - 2; i >= 0 && !names.length && !now.items; i--) {
        var before = answered(heads[i]);
        if (before.items) { continue; }
        names = Object.keys(before.seen).filter(function (h) { return before.seen[h] && !(h in now.seen); });
        break;
      }
      if (names.length) {
        var list = names.slice(0, 5).join(", ") + (names.length > 5 ? " " + waitBox.getAttribute("data-more").replace("{n}", names.length - 5) : "");
        text += ", " + waitBox.getAttribute("data-hosts").replace("{h}", list);
      }
      waitBox.querySelector("b").textContent = head.firstChild.textContent.replace(/^(TASK|RUNNING HANDLER) \[|\]\s*$/g, "");
      waitBox.querySelector("span").textContent = text;
    }
    if (waitBox) { loadTimes(true); window.setInterval(waiting, 1000); }
    document.body.addEventListener("run-finished", function () { waitDone = true; waiting(); });
    log.addEventListener("click", function (e) {
      var head = e.target.closest(".l-task");
      // Beim Markieren von Text nicht zuklappen
      if (!head || String(window.getSelection())) { return; }
      setFold(head, !head.classList.contains("is-folded")); group();
    });
    log.addEventListener("keydown", function (e) {
      var head = e.target.closest(".l-task");
      if (head && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); setFold(head, !head.classList.contains("is-folded")); group(); }
    });
    if (foldBtn) {
      foldBtn.addEventListener("click", function () {
        var on = foldBtn.getAttribute("aria-pressed") !== "true";
        log.querySelectorAll(".l-task").forEach(function (h) { setFold(h, on); });
        group();
      });
    }
    if (errorBtn) {
      errorBtn.addEventListener("click", function () {
        var list = failures();
        if (!list.length) { return; }
        errorPos = (errorPos + 1) % list.length;
        show(list[errorPos]);
      });
    }
    // Zeile im Output zeigen und markieren, dafür ihren Task aufklappen
    function show(hit) {
      var head = hit;
      while (head && !head.classList.contains("l-task")) { head = head.previousElementSibling; }
      if (head) { setFold(head, false); group(); }
      if (follow) { follow.checked = false; userScrolled = true; }
      log.querySelectorAll(".is-hit").forEach(function (x) { x.classList.remove("is-hit"); });
      hit.classList.add("is-hit");
      log.scrollTop += (head || hit).getBoundingClientRect().top - log.getBoundingClientRect().top - 8;
      if (hit.getBoundingClientRect().bottom > log.getBoundingClientRect().bottom) { hit.scrollIntoView({ block: hit.offsetHeight > log.clientHeight ? "start" : "center" }); }
    }
    // Karte «Was ist schiefgelaufen»: Klick auf einen Eintrag springt zur Zeile (die Karte kommt evtl. erst per htmx)
    document.addEventListener("click", function (e) {
      var entry = e.target.closest("[data-log-line]");
      if (!entry || e.target.closest("a, .fail-more") || String(window.getSelection())) { return; }
      var find = function (name) { return log.querySelector('.ln[data-n="' + entry.getAttribute(name) + '"]'); };
      // Bei langen Ausgaben fehlt der Anfang: dann die letzte gleiche Meldung, sonst den Hinweis auf die Textdatei zeigen
      var hit = find("data-log-line") || find("data-log-last");
      if (!hit) {
        if (more && !more.hidden) { more.scrollIntoView({ block: "center" }); more.classList.add("is-hit"); }
        return;
      }
      if (search && hit.classList.contains("hidden")) { search.value = ""; filter(); }
      if (important && important.checked && !hit.classList.contains("l-failed")) { important.checked = false; log.classList.remove("important"); }
      log.closest(".card").scrollIntoView({ block: "nearest" });
      show(hit);
      errorPos = failures().indexOf(hit);
      hit.setAttribute("tabindex", "-1");
      hit.focus({ preventScroll: true });
    });
    document.body.addEventListener("run-finished", function () { loadTimes(true); });
    var byHand = 0;
    function toBottom() { trim(); later(); loadTimes(false); if (follow && follow.checked) { log.scrollTop = log.scrollHeight; } }
    function filter() {
      var q = search ? search.value.trim().toLowerCase() : "";
      var rows = log.querySelectorAll(".ln");
      log.classList.toggle("searching", q !== "");
      for (var i = 0; i < rows.length; i++) {
        rows[i].classList.toggle("hidden", q !== "" && rows[i].textContent.toLowerCase().indexOf(q) === -1);
      }
    }
    log.addEventListener("scroll", function () {
      var atBottom = log.scrollHeight - log.scrollTop - log.clientHeight < 30;
      if (!atBottom && !userScrolled && follow && Date.now() - byHand < 1500) { userScrolled = true; follow.checked = false; }
      if (atBottom) { userScrolled = false; }
    });
    if (follow) { follow.addEventListener("change", function () { userScrolled = false; toBottom(); }); }
    // Nur ein Bildlauf von Hand schaltet Auto-Scroll aus. Neue Zeilen oder eine geänderte Fenstergrösse lösen auch «scroll» aus
    ["wheel", "touchmove", "pointerdown", "keydown"].forEach(function (name) { log.addEventListener(name, function () { byHand = Date.now(); }, { passive: true }); });
    window.addEventListener("resize", function () { if (follow && follow.checked) { toBottom(); } });
    if (important) { important.addEventListener("change", function () { log.classList.toggle("important", important.checked); }); }
    if (search) { search.addEventListener("input", filter); }
    document.body.addEventListener("htmx:afterSwap", function (e) { if (e.detail.target === log) { filter(); toBottom(); } });
    toBottom();
    startLive(log, function () { filter(); toBottom(); });
  }

  // Lange Fehlermeldungen auf sechs Zeilen kürzen, mit Knopf für den Rest
  function setupFailures() {
    if (!document.getElementById("run-failures")) { return; }
    function measure() {
      document.querySelectorAll(".fail-msg").forEach(function (msg) {
        var btn = msg.nextElementSibling;
        if (btn.getAttribute("aria-expanded") === "true") { return; }
        msg.classList.add("is-short");
        btn.hidden = msg.scrollHeight <= msg.clientHeight + 1;
      });
    }
    document.addEventListener("click", function (e) {
      var btn = e.target.closest(".fail-more");
      if (!btn) { return; }
      var open = btn.getAttribute("aria-expanded") !== "true";
      btn.setAttribute("aria-expanded", open ? "true" : "false");
      btn.textContent = btn.getAttribute(open ? "data-less" : "data-more");
      btn.previousElementSibling.classList.toggle("is-short", !open);
    });
    document.body.addEventListener("htmx:oobAfterSwap", measure);
    window.addEventListener("resize", measure);
    measure();
  }

  // Live-Ausgabe: zuerst WebSocket, sonst (oder nach einem Abbruch) Polling über htmx wie bisher
  function startLive(log, afterAppend) {
    var poller = document.getElementById("poller");
    if (!poller || !poller.hasAttribute("data-live")) { return; }
    var last = parseInt(poller.getAttribute("data-last") || "0", 10);
    var done = false;
    function poll() {
      if (done || poller.hasAttribute("hx-get") || !window.htmx) { return; }
      poller.setAttribute("hx-get", poller.getAttribute("data-lines-url") + "?nach=" + last);
      poller.setAttribute("hx-trigger", "every 1s");
      poller.setAttribute("hx-target", "#log");
      poller.setAttribute("hx-swap", "beforeend");
      window.htmx.process(poller);
    }
    if (!("WebSocket" in window)) { poll(); return; }
    var proto = window.location.protocol === "https:" ? "wss://" : "ws://";
    var ws;
    try { ws = new WebSocket(proto + window.location.host + poller.getAttribute("data-ws") + "?nach=" + last); }
    catch (err) { poll(); return; }
    ws.onmessage = function (ev) {
      var msg;
      try { msg = JSON.parse(ev.data); } catch (err) { return; }
      if (msg.lines && msg.lines.length) {
        var frag = document.createDocumentFragment();
        msg.lines.forEach(function (row) {
          var div = document.createElement("div");
          div.className = "ln " + (row[2] || "");
          div.setAttribute("data-n", row[0]);
          div.textContent = row[1];
          frag.appendChild(div);
          last = row[0];
        });
        log.appendChild(frag);
        afterAppend();
      }
      if (msg.done) {
        done = true;
        document.body.dispatchEvent(new CustomEvent("run-finished", { bubbles: true }));
      }
    };
    ws.onclose = function () { if (!done) { poll(); } };
  }

  // Bei mehreren Einträgen steht im Dialog, welche betroffen sind
  function listNames(list, names) {
    list.hidden = !names.length;
    list.replaceChildren();
    names.slice(0, 8).concat(names.length > 8 ? [t(names.length === 9 ? "more-one" : "more-many", "{n} weitere").replace("{n}", names.length - 8)] : []).forEach(function (name) {
      var li = document.createElement("li");
      li.textContent = name;
      list.appendChild(li);
    });
  }

  // Kritische Aktionen (Apply, Löschen, Stoppen …): erst nach Bestätigung im eigenen Dialog absenden
  document.addEventListener("submit", function (e) {
    var form = e.target;
    var src = (e.submitter && e.submitter.hasAttribute("data-confirm")) ? e.submitter : form;
    var msg = src.getAttribute("data-confirm");
    if (!msg) { return; }
    if (form.dataset.confirmed === "1") { delete form.dataset.confirmed; return; }
    e.preventDefault();
    e.stopImmediatePropagation();
    var dlg = document.getElementById("confirm-dialog");
    if (!dlg || typeof dlg.showModal !== "function") {
      if (window.confirm(msg)) { form.dataset.confirmed = "1"; form.requestSubmit(e.submitter || undefined); }
      return;
    }
    var ok = document.getElementById("confirm-ok");
    // Ohne eigene Beschriftung das Verb aus der Frage nehmen: «… löschen?» -> Löschen
    var verb = document.documentElement.lang !== "de" ? null : (msg.match(/\b(löschen|entfernen|zurücksetzen|sperren|deaktivieren)\b/i) || [])[1];
    verb = verb ? verb.charAt(0).toUpperCase() + verb.slice(1).toLowerCase() : "";
    document.getElementById("confirm-title").textContent = src.getAttribute("data-confirm-title") || verb || t("confirm", "Bestätigen");
    document.getElementById("confirm-text").textContent = msg;
    listNames(document.getElementById("confirm-list"), JSON.parse(src.getAttribute("data-confirm-list") || "[]"));
    ok.textContent = src.getAttribute("data-confirm-ok") || verb || t("confirm", "Bestätigen");
    ok.className = "btn " + (src.getAttribute("data-confirm-tone") === "primary" ? "btn-primary" : "btn-danger-solid");
    var submitter = e.submitter || undefined;
    dlg.returnValue = "";
    dlg.addEventListener("close", function onClose() {
      dlg.removeEventListener("close", onClose);
      if (dlg.returnValue !== "ok") { return; }
      // Auf der Job-Seite ersetzt die Aktualisierung den Bereich mit dem Knopf, während der Dialog offen ist.
      // Das alte Formular hängt dann nicht mehr in der Seite und würde nichts senden: das neue nehmen
      if (!form.isConnected) {
        var action = form.getAttribute("action"), same = Array.prototype.filter.call(document.querySelectorAll("form"), function (f) {
          return f.getAttribute("action") === action && f.getAttribute("data-confirm-title") === form.getAttribute("data-confirm-title");
        })[0];
        if (!same) { window.location.reload(); return; }
        form = same; submitter = undefined;
      }
      form.dataset.confirmed = "1"; form.requestSubmit(submitter);
    });
    dlg.showModal();
  }, true);

  // Security-Keys (FIDO2/WebAuthn): Optionen holen, Key fragen, Antwort an den Server
  function b64urlToBuf(s) {
    s = s.replace(/-/g, "+").replace(/_/g, "/");
    while (s.length % 4) { s += "="; }
    var bin = atob(s), out = new Uint8Array(bin.length);
    for (var i = 0; i < bin.length; i++) { out[i] = bin.charCodeAt(i); }
    return out.buffer;
  }
  function bufToB64url(buf) {
    var bytes = new Uint8Array(buf), bin = "";
    for (var i = 0; i < bytes.length; i++) { bin += String.fromCharCode(bytes[i]); }
    return btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  }
  function post(url, token, body) {
    return fetch(url, {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-CSRFToken": token },
      body: JSON.stringify(body || {})
    }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (data) {
        if (!r.ok) { throw new Error(data.error || t("request-failed", "Anfrage fehlgeschlagen") + " (" + r.status + ")"); }
        return data;
      });
    });
  }
  function keyError(err) {
    if (err && err.name === "NotAllowedError") { return t("wa-cancelled", "Abgebrochen, Zeit abgelaufen oder Key nicht registriert. Erneut versuchen"); }
    if (err && err.name === "InvalidStateError") { return t("wa-registered", "Dieser Security-Key ist bereits registriert"); }
    if (err && err.name === "SecurityError") {
      // Browser erlauben Security-Keys nur unter einem Namen, nie unter einer IP-Adresse (WebAuthn-Spezifikation)
      var host = window.location.hostname;
      if (/^[0-9.]+$/.test(host) || host.indexOf(":") >= 0) {
        return t("wa-ip", "Security-Keys funktionieren nicht mit einer IP-Adresse. Tachyon über den Namen öffnen, lokal: http://localhost:8000");
      }
      return t("wa-origin", "Adresse passt nicht zur Konfiguration (TACHYON_WEBAUTHN_ORIGINS)") + ": " + window.location.origin;
    }
    return (err && err.message) || t("wa-rejected", "Security-Key nicht akzeptiert");
  }
  function credentialJson(cred) {
    var r = cred.response, out = {
      id: cred.id, rawId: bufToB64url(cred.rawId), type: cred.type,
      clientExtensionResults: cred.getClientExtensionResults ? cred.getClientExtensionResults() : {},
      authenticatorAttachment: cred.authenticatorAttachment || null,
      response: { clientDataJSON: bufToB64url(r.clientDataJSON) }
    };
    if (r.attestationObject) {
      out.response.attestationObject = bufToB64url(r.attestationObject);
      out.response.transports = r.getTransports ? r.getTransports() : [];
    } else {
      out.response.authenticatorData = bufToB64url(r.authenticatorData);
      out.response.signature = bufToB64url(r.signature);
      out.response.userHandle = r.userHandle ? bufToB64url(r.userHandle) : null;
    }
    return out;
  }
  function setupSecurityKeys() {
    document.querySelectorAll("[data-webauthn]").forEach(function (el) {
      var form = el.closest("form"), status = form.querySelector(".key-status");
      var token = form.querySelector("input[name=csrfmiddlewaretoken]").value;
      var button = el.tagName === "FORM" ? el.querySelector("button[type=submit]") : el;
      var register = el.dataset.webauthn === "register";
      // Zustand für die Anzeige auf der Anmeldeseite: wait (berühren), check (prüfen), ok, error
      var box = status ? status.closest(".auth-key") : null;
      function show(text, isError, state) {
        if (!status) { return; }
        status.textContent = text;
        status.classList.toggle("err", !!isError);
        if (box) { box.setAttribute("data-state", isError ? "error" : (state || "wait")); }
      }
      if (!window.PublicKeyCredential || !navigator.credentials) {
        button.disabled = true;
        show(t("wa-unsupported", "Dieser Browser unterstützt keine Security-Keys. Nutze einen aktuellen Browser über https oder localhost"), true);
        return;
      }
      function start(ev) {
        if (ev) { ev.preventDefault(); }
        button.disabled = true;
        show(register ? t("wa-insert", "Key einstecken und berühren, wenn er blinkt") : t("wa-touch", "Key berühren, wenn er blinkt"));
        post(el.dataset.options, token).then(function (o) {
          o.challenge = b64urlToBuf(o.challenge);
          (o.excludeCredentials || o.allowCredentials || []).forEach(function (c) { c.id = b64urlToBuf(c.id); });
          if (register) {
            o.user.id = b64urlToBuf(o.user.id);
            return navigator.credentials.create({ publicKey: o });
          }
          return navigator.credentials.get({ publicKey: o });
        }).then(function (cred) {
          var body = { credential: credentialJson(cred) };
          if (register) { body.name = form.querySelector("input[name=name]").value; }
          show(t("checking", "Prüfe …"), false, "check");
          return post(el.dataset.submit, token, body);
        }).then(function (data) {
          show(t("wa-ok", "Bestätigt"), false, "ok");
          // Bestätigung kurz stehen lassen, dann weiter (nur auf der Anmeldeseite mit Statusfeld)
          window.setTimeout(function () { window.location.assign(data.redirect); }, box ? 1200 : 0);
        }).catch(function (err) {
          button.disabled = false;
          show(keyError(err), true);
        });
      }
      if (el.tagName === "FORM") { el.addEventListener("submit", start); } else { el.addEventListener("click", start); }
    });
  }


  // Wenige feste Werte: alle Möglichkeiten sichtbar statt einer Liste. data-choice="color" zeigt Farbfelder, "dash" und
  // "width" eine Linie, sonst Text. Das echte <select> bleibt im Formular
  function setupChoices() {
    document.querySelectorAll("select[data-choice]").forEach(function (sel) {
      if (sel.dataset.enhanced) { return; }
      sel.dataset.enhanced = "1";
      var kind = sel.getAttribute("data-choice"), box = document.createElement("div"), label = sel.id ? document.querySelector('label[for="' + sel.id + '"]') : null;
      box.className = kind === "color" ? "swatches" : "seg choice";
      box.setAttribute("role", "radiogroup");
      if (label) { label.id = label.id || sel.id + "-label"; box.setAttribute("aria-labelledby", label.id); }
      var buttons = Array.prototype.map.call(sel.options, function (opt) {
        var b = document.createElement("button"), drawn = kind && !(kind === "color" && !opt.value);
        b.type = "button";
        b.setAttribute("role", "radio");
        if (drawn) {
          b.setAttribute("aria-label", opt.text); b.setAttribute("data-tip", opt.text);
          var i = document.createElement("i"); i.className = "pick-" + kind + "-" + opt.value; b.appendChild(i);
        } else { b.textContent = opt.text; }
        b.addEventListener("click", function () { set(opt.value); });
        box.appendChild(b);
        return b;
      });
      function set(value) {
        if (sel.value === value) { return; }
        sel.value = value;
        sel.dispatchEvent(new Event("input", { bubbles: true }));
        sel.dispatchEvent(new Event("change", { bubbles: true }));
      }
      function sync() {
        buttons.forEach(function (b, i) { var on = i === sel.selectedIndex; b.classList.toggle("on", on); b.setAttribute("aria-checked", on ? "true" : "false"); b.tabIndex = on ? 0 : -1; });
      }
      box.addEventListener("keydown", function (e) {
        var step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key];
        if (!step) { return; }
        e.preventDefault();
        var n = (sel.selectedIndex + step + buttons.length) % buttons.length;
        set(sel.options[n].value); buttons[n].focus();
      });
      sel.addEventListener("change", sync);
      sel.parentNode.insertBefore(box, sel);
      sel.classList.add("dd-native"); sel.tabIndex = -1; sel.setAttribute("aria-hidden", "true");
      sync();
    });
  }

  // Auswahlfelder: eigene Liste nach WAI-ARIA «Select-only Combobox», in allen Browsern gleich.
  // Das echte <select> bleibt im Formular (Absenden, Pflichtfeld, change-Ereignisse), nur unsichtbar
  var ddCount = 0;
  function setupSelects() {
    document.querySelectorAll("form select:not([multiple]):not([data-native]):not([data-choice])").forEach(function (sel) {
      if (sel.dataset.enhanced) { return; }
      sel.dataset.enhanced = "1";
      var n = ++ddCount;
      var wrap = document.createElement("div");
      wrap.className = "dd";
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "dd-btn";
      btn.id = "dd-btn-" + n;
      btn.setAttribute("role", "combobox");
      btn.setAttribute("aria-haspopup", "listbox");
      btn.setAttribute("aria-expanded", "false");
      btn.setAttribute("aria-controls", "dd-list-" + n);
      var text = document.createElement("span");
      text.className = "dd-text";
      btn.appendChild(text);
      var pop = document.createElement("div");
      pop.className = "dd-pop";
      pop.hidden = true;
      var search = null;
      if (sel.options.length > 8) {
        search = document.createElement("input");
        search.type = "search";
        search.className = "dd-search";
        search.placeholder = t("search", "Suchen");
        search.setAttribute("aria-label", t("search", "Suchen"));
        search.setAttribute("aria-controls", "dd-list-" + n);
        pop.appendChild(search);
      }
      var list = document.createElement("ul");
      list.className = "dd-list";
      list.id = "dd-list-" + n;
      list.setAttribute("role", "listbox");
      pop.appendChild(list);
      var label = sel.id ? document.querySelector('label[for="' + sel.id + '"]') : null;
      if (label) {
        if (!label.id) { label.id = "dd-label-" + n; }
        btn.setAttribute("aria-labelledby", label.id + " " + btn.id);
        list.setAttribute("aria-labelledby", label.id);
        label.setAttribute("for", btn.id);
      } else if (sel.getAttribute("aria-label")) {
        btn.setAttribute("aria-label", sel.getAttribute("aria-label"));
      }
      sel.parentNode.insertBefore(wrap, sel);
      wrap.appendChild(sel);
      wrap.appendChild(btn);
      wrap.appendChild(pop);
      sel.classList.add("dd-native");
      sel.tabIndex = -1;
      sel.setAttribute("aria-hidden", "true");

      var items = [];
      var active = -1;
      function build() {
        list.textContent = "";
        items = [];
        Array.prototype.forEach.call(sel.options, function (opt, i) {
          var li = document.createElement("li");
          li.id = "dd-" + n + "-" + i;
          li.setAttribute("role", "option");
          li.textContent = opt.text;
          li.dataset.index = String(i);
          if (opt.disabled) { li.setAttribute("aria-disabled", "true"); }
          if (opt.value === "") { li.classList.add("dd-placeholder"); }
          list.appendChild(li);
          items.push(li);
        });
      }
      function sync() {
        var opt = sel.options[sel.selectedIndex];
        text.textContent = opt ? opt.text : "";
        btn.classList.toggle("dd-empty", !opt || opt.value === "");
        btn.disabled = sel.disabled;
        items.forEach(function (li, i) { li.setAttribute("aria-selected", i === sel.selectedIndex ? "true" : "false"); });
      }
      function visible() { return items.filter(function (li) { return !li.hidden && li.getAttribute("aria-disabled") !== "true"; }); }
      function setActive(i) {
        items.forEach(function (li) { li.classList.remove("dd-active"); });
        active = i;
        if (i < 0 || !items[i]) { btn.removeAttribute("aria-activedescendant"); return; }
        items[i].classList.add("dd-active");
        btn.setAttribute("aria-activedescendant", items[i].id);
        if (search) { search.setAttribute("aria-activedescendant", items[i].id); }
        items[i].scrollIntoView({ block: "nearest" });
      }
      function open() {
        if (btn.disabled || !pop.hidden) { return; }
        document.querySelectorAll(".dd-pop:not([hidden])").forEach(function (p) { p.dispatchEvent(new Event("dd-close")); });
        pop.hidden = false;
        wrap.classList.add("dd-open");
        btn.setAttribute("aria-expanded", "true");
        place();
        if (search) { search.value = ""; filter(""); search.focus(); }
        setActive(sel.selectedIndex >= 0 ? sel.selectedIndex : 0);
        // Erst danach, das Öffnen selbst kann die Seite noch rollen
        window.requestAnimationFrame(function () { if (!pop.hidden) { place(); document.addEventListener("scroll", away, true); window.addEventListener("resize", away); } });
      }
      // Fest am Fenster ausgerichtet: so schneidet kein Dialog und keine Karte die Liste ab. Sie öffnet dorthin, wo mehr
      // Platz ist, und wird so hoch, wie es geht
      function place() {
        var z = parseFloat(window.getComputedStyle(document.documentElement).zoom) || 1, r = btn.getBoundingClientRect();
        pop.style.cssText = "position:fixed;left:0;top:0;right:auto;bottom:auto;width:" + r.width / z + "px";
        list.style.maxHeight = "none";
        var need = pop.getBoundingClientRect().height + 12, below = window.innerHeight - r.bottom, above = r.top, up = need > below && above > below;
        var room = Math.min(need, (up ? above : below)) - 12, rest = pop.offsetHeight - list.offsetHeight;
        list.style.maxHeight = Math.max(80, room / z - rest) + "px";
        var at = pop.getBoundingClientRect(), top = up ? r.top - 4 - at.height : r.bottom + 4;
        pop.style.left = (r.left - at.left) / z + "px";
        pop.style.top = (top - at.top) / z + "px";
      }
      function away(e) { if (!pop.contains(e.target)) { close(false); } }
      function close(refocus) {
        if (pop.hidden) { return; }
        pop.hidden = true;
        document.removeEventListener("scroll", away, true);
        window.removeEventListener("resize", away);
        wrap.classList.remove("dd-open");
        btn.setAttribute("aria-expanded", "false");
        btn.removeAttribute("aria-activedescendant");
        if (refocus) { btn.focus(); }
      }
      pop.addEventListener("dd-close", function () { close(false); });
      function choose(i) {
        if (i < 0 || !items[i] || items[i].getAttribute("aria-disabled") === "true") { return; }
        if (sel.selectedIndex !== i) {
          sel.selectedIndex = i;
          sel.dispatchEvent(new Event("input", { bubbles: true }));
          sel.dispatchEvent(new Event("change", { bubbles: true }));
        }
        sync();
        close(true);
      }
      function move(step) {
        var vis = visible();
        if (!vis.length) { return; }
        var pos = vis.indexOf(items[active]);
        var next = pos < 0 ? 0 : Math.min(vis.length - 1, Math.max(0, pos + step));
        setActive(Number(vis[next].dataset.index));
      }
      function filter(q) {
        q = q.trim().toLowerCase();
        items.forEach(function (li) { li.hidden = q !== "" && li.textContent.toLowerCase().indexOf(q) < 0; });
        var vis = visible();
        setActive(vis.length ? Number(vis[0].dataset.index) : -1);
      }
      var typed = "", typedAt = 0;
      function typeahead(ch) {
        var now = Date.now();
        typed = now - typedAt > 700 ? ch : typed + ch;
        typedAt = now;
        var hit = items.findIndex(function (li) { return !li.hidden && li.textContent.toLowerCase().indexOf(typed) === 0; });
        if (hit >= 0) { if (pop.hidden) { choose(hit); } else { setActive(hit); } }
      }
      function keys(e) {
        var k = e.key;
        if (pop.hidden) {
          if (k === "ArrowDown" || k === "ArrowUp" || k === "Enter" || k === " " || (k === "ArrowDown" && e.altKey)) { e.preventDefault(); open(); }
          else if (k.length === 1 && !e.ctrlKey && !e.metaKey && !e.altKey) { typeahead(k.toLowerCase()); }
          return;
        }
        if (k === "ArrowDown") { e.preventDefault(); move(1); }
        else if (k === "ArrowUp") { e.preventDefault(); move(-1); }
        else if (k === "Home") { e.preventDefault(); var v = visible(); if (v.length) { setActive(Number(v[0].dataset.index)); } }
        else if (k === "End") { e.preventDefault(); var w = visible(); if (w.length) { setActive(Number(w[w.length - 1].dataset.index)); } }
        else if (k === "Enter" || (k === " " && e.target === btn)) { e.preventDefault(); choose(active); }
        else if (k === "Escape") { e.preventDefault(); e.stopPropagation(); close(true); }
        else if (k === "Tab") { close(false); }
        else if (e.target === btn && k.length === 1 && !e.ctrlKey && !e.metaKey && !e.altKey) { typeahead(k.toLowerCase()); }
      }
      btn.addEventListener("click", function () { if (pop.hidden) { open(); } else { close(true); } });
      btn.addEventListener("keydown", keys);
      if (search) {
        search.addEventListener("keydown", keys);
        search.addEventListener("input", function () { filter(search.value); });
      }
      list.addEventListener("mousedown", function (e) { e.preventDefault(); });
      list.addEventListener("click", function (e) {
        var li = e.target.closest("li[role=option]");
        if (li) { choose(Number(li.dataset.index)); }
      });
      list.addEventListener("mousemove", function (e) {
        var li = e.target.closest("li[role=option]");
        if (li && !li.hidden && Number(li.dataset.index) !== active) { setActive(Number(li.dataset.index)); }
      });
      document.addEventListener("click", function (e) { if (!wrap.contains(e.target)) { close(false); } });
      sel.addEventListener("change", sync);
      sel.addEventListener("dd-refresh", function () { build(); sync(); });
      sel.addEventListener("invalid", function () { wrap.classList.add("dd-invalid"); btn.focus(); });
      sel.addEventListener("change", function () { wrap.classList.remove("dd-invalid"); });
      build();
      sync();
    });
  }

  // Eckdaten stehen immer auf einer Zeile; passt ein Wert nicht, zeigt der Hinweis ihn ganz
  function factTips() {
    document.querySelectorAll(".facts-strip > div > b").forEach(function (b) {
      var cell = b.parentElement;
      if (b.scrollWidth > b.clientWidth + 1) { cell.setAttribute("data-tip", b.textContent.trim()); cell.tabIndex = 0; } else { cell.removeAttribute("data-tip"); cell.removeAttribute("tabindex"); }
    });
  }
  factTips();
  window.addEventListener("resize", factTips);
  document.addEventListener("htmx:afterSettle", factTips);

  // Rückmeldung nach dem Speichern: verschwindet nach sechs Sekunden, ausser man zeigt gerade darauf
  document.querySelectorAll(".toasts > li").forEach(function (li) {
    var timer = 0;
    function gone() { li.classList.add("is-gone"); window.setTimeout(function () { li.remove(); }, 260); }
    function wait() { window.clearTimeout(timer); timer = window.setTimeout(gone, 6000); }
    li.addEventListener("pointerenter", function () { window.clearTimeout(timer); });
    li.addEventListener("pointerleave", wait);
    li.addEventListener("focusin", function () { window.clearTimeout(timer); });
    li.querySelector("button").addEventListener("click", gone);
    wait();
  });

  // Erklärungen: zugeklappt bleibt zugeklappt (nur in diesem Browser)
  document.querySelectorAll("details[data-remember]").forEach(function (d) {
    var key = "tachyon-closed-" + d.getAttribute("data-remember");
    try {
      if (window.localStorage.getItem(key) === "1") { d.open = false; }
      // Einmal gelesen genügt: beim nächsten Besuch ist die Erklärung zu
      else if (d.hasAttribute("data-once")) { window.localStorage.setItem(key, "1"); }
    } catch (e) { /* privat */ }
    d.addEventListener("toggle", function () {
      try { if (d.open) { window.localStorage.removeItem(key); } else { window.localStorage.setItem(key, "1"); } } catch (e) { /* privat oder voll */ }
    });
  });

  // Umgekehrt: zu, bis jemand öffnet. Danach bleibt es offen. Der Inhalt kann auch erst später nachgeladen werden
  function keepOpen() {
    document.querySelectorAll("details[data-keep-open]:not([data-kept])").forEach(function (d) {
      var key = "tachyon-open-" + d.getAttribute("data-keep-open");
      d.setAttribute("data-kept", "");
      try { if (window.localStorage.getItem(key) === "1") { d.open = true; } } catch (e) { /* privat */ }
      d.addEventListener("toggle", function () {
        try { if (d.open) { window.localStorage.setItem(key, "1"); } else { window.localStorage.removeItem(key); } } catch (e) { /* privat oder voll */ }
      });
    });
  }
  keepOpen();
  document.body.addEventListener("htmx:afterSettle", keepOpen);

  // Datei laden: gleich nach der Wahl. Leeren, damit dieselbe Datei nach «Zurück» noch einmal geht
  document.addEventListener("change", function (e) {
    if (!e.target.matches("[data-submit-on-change]") || !e.target.files.length) { return; }
    e.target.form.requestSubmit();
  });

  // Suchfeld über einer Liste: blendet aus, was nicht passt
  document.querySelectorAll("input[data-filter]").forEach(function (input) {
    function run() {
      var words = input.value.toLowerCase().split(/\s+/).filter(Boolean), shown = 0;
      document.querySelectorAll(input.getAttribute("data-filter")).forEach(function (el) {
        var text = el.textContent.toLowerCase(), hit = words.every(function (w) { return text.indexOf(w) >= 0; });
        el.hidden = !hit; if (hit) { shown += 1; }
      });
      var none = document.querySelector("[data-filter-empty]");
      if (none) { none.hidden = shown > 0; }
    }
    input.addEventListener("input", run);
    if (input.value) { run(); }
  });

  // Navigation: Gruppen bleiben, wie man sie auf- und zuklappt. Der Server merkt es sich (ui/nav.py) und liefert sie schon so
  (function () {
    var secs = Array.prototype.slice.call(document.querySelectorAll(".nav-sec")), nav = document.querySelector(".nav");
    if (!secs.length) { return; }
    var csrf = document.querySelector("input[name=csrfmiddlewaretoken]");
    secs.forEach(function (sec) {
      var head = sec.querySelector("button.nav-group");
      head.addEventListener("click", function () {
        var open = !sec.classList.toggle("closed"), body = new FormData();
        head.setAttribute("aria-expanded", open ? "true" : "false");
        if (!csrf) { return; }
        body.append("key", sec.getAttribute("data-sec")); body.append("open", open ? "1" : "0");
        // keepalive: auch wenn gleich danach eine Seite geöffnet wird
        fetch(nav.getAttribute("data-group-url"), { method: "POST", credentials: "same-origin", keepalive: true, headers: { "X-CSRFToken": csrf.value }, body: body }).catch(function () { /* offline */ });
      });
    });
    // Die Leiste bleibt beim Seitenwechsel an derselben Stelle, die aktuelle Seite ist zu sehen
    var KEY = "tachyon-nav-scroll", here = nav.querySelector('.nav-sec:not(.closed) [aria-current="page"]');
    try { nav.scrollTop = Number(window.sessionStorage.getItem(KEY)) || 0; } catch (e) { /* privat */ }
    if (here) {
      var a = here.getBoundingClientRect(), b = nav.getBoundingClientRect();
      if (a.top < b.top || a.bottom > b.bottom) { nav.scrollTop += a.top - b.top - b.height / 2; }
    }
    window.addEventListener("pagehide", function () { try { window.sessionStorage.setItem(KEY, String(nav.scrollTop)); } catch (e) { /* privat */ } });

    // Seiten anheften: auf dem Server gespeichert, gilt also auf jedem Gerät
    var pins = nav.querySelector("[data-sec=pins]"), token = document.querySelector("input[name=csrfmiddlewaretoken]");
    nav.addEventListener("click", function (e) {
      var btn = e.target.closest(".nav-pin");
      if (!btn || !pins || !token) { return; }
      var item = btn.closest(".nav-item"), key = item.getAttribute("data-key"), on = btn.getAttribute("aria-pressed") !== "true";
      var body = new FormData();
      body.append("key", key); body.append("on", on ? "1" : "0");
      fetch(nav.getAttribute("data-pin-url"), { method: "POST", credentials: "same-origin", headers: { "X-CSRFToken": token.value }, body: body })
        .then(function (r) {
          if (r.status === 409) { return r.text().then(function (text) { window.alert(text); }); }
          if (!r.ok) { return; }
          var list = pins.querySelector(".nav-items"), same = '[data-key="' + key + '"]';
          nav.querySelectorAll(same + " .nav-pin").forEach(function (b) { b.setAttribute("aria-pressed", on ? "true" : "false"); });
          if (on) { list.appendChild(item.cloneNode(true)); } else { var old = list.querySelector(same); if (old) { old.remove(); } }
          pins.hidden = !list.children.length;
          if (!on) { var next = nav.querySelector(same + " .nav-pin"); if (next) { next.focus(); } }
        }).catch(function () { /* offline: nichts ändern */ });
    });
  })();

  // Mini-Navigation: Beschriftung als festes Feld neben dem Symbol (wird von der scrollbaren Leiste nicht abgeschnitten)
  (function () {
    var nav = document.querySelector(".nav");
    if (!nav) { return; }
    var tip = null;
    function show(a) {
      if (!document.body.classList.contains("nav-collapsed")) { return; }
      if (!tip) { tip = document.createElement("div"); tip.className = "nav-tip"; tip.setAttribute("aria-hidden", "true"); document.body.appendChild(tip); }
      var r = a.getBoundingClientRect();
      // Auf grossen Bildschirmen ist die Seite per CSS-zoom vergrössert: Koordinaten zurückrechnen
      var z = parseFloat(window.getComputedStyle(document.documentElement).zoom) || 1;
      tip.textContent = a.getAttribute("data-label") || "";
      tip.style.left = ((r.right + 10) / z) + "px";
      tip.style.top = ((r.top + r.height / 2) / z) + "px";
      tip.hidden = false;
    }
    function hide() { if (tip) { tip.hidden = true; } }
    nav.addEventListener("mouseover", function (e) { var a = e.target.closest("a[data-label]"); if (a) { show(a); } });
    nav.addEventListener("mouseout", function (e) { if (!nav.contains(e.relatedTarget)) { hide(); } else if (!e.relatedTarget.closest("a[data-label]")) { hide(); } });
    nav.addEventListener("focusin", function (e) { var a = e.target.closest("a[data-label]"); if (a) { show(a); } });
    nav.addEventListener("focusout", hide);
    nav.addEventListener("scroll", hide, { passive: true });
    // Mini-Navigation ohne Bildlauf: passt sie nicht, Abstände verkleinern (dense), notfalls noch enger (denser)
    function fit() {
      document.body.classList.remove("nav-dense", "nav-denser");
      if (!document.body.classList.contains("nav-collapsed")) { return; }
      if (nav.scrollHeight > nav.clientHeight + 1) { document.body.classList.add("nav-dense"); }
      if (nav.scrollHeight > nav.clientHeight + 1) { document.body.classList.add("nav-denser"); }
    }
    fit();
    window.addEventListener("resize", fit);
    // Nur beim Umschalten der Navigation neu messen (fit ändert selbst Klassen am body)
    var wasMini = document.body.classList.contains("nav-collapsed");
    new MutationObserver(function () {
      var mini = document.body.classList.contains("nav-collapsed");
      if (mini !== wasMini) { wasMini = mini; fit(); }
    }).observe(document.body, { attributes: true, attributeFilter: ["class"] });
  })();

  // Kopieren-Knöpfe: Wert aus data-copy, kurze Bestätigung im Tooltip
  document.addEventListener("click", function (e) {
    var btn = e.target.closest("[data-copy], [data-copy-from]");
    if (!btn) { return; }
    var text = btn.getAttribute("data-copy");
    var from = btn.getAttribute("data-copy-from");
    if (from) {
      // Ganzer Job-Output, auch Zeilen, die der Filter gerade ausblendet
      var src = document.querySelector(from);
      text = src ? Array.prototype.map.call(src.querySelectorAll(".ln"), function (ln) { return ln.textContent; }).join("\n") : "";
    }
    var tip = btn.getAttribute("data-tip");
    function done(ok) {
      btn.setAttribute("data-tip", ok ? t("copied", "Kopiert") : t("copy-failed", "Kopieren nicht möglich, bitte markieren"));
      btn.classList.add("copied");
      setTimeout(function () { btn.setAttribute("data-tip", tip); btn.classList.remove("copied"); }, 1600);
    }
    if (navigator.clipboard && window.isSecureContext) {
      navigator.clipboard.writeText(text).then(function () { done(true); }, function () { done(false); });
    } else { done(false); }
  });

  // Zeitraum-Auswahl: Klappliste schließt bei Klick daneben und mit Esc
  document.addEventListener("click", function (e) {
    document.querySelectorAll("details.range-pick[open]").forEach(function (d) { if (!d.contains(e.target)) { d.open = false; } });
  });
  document.addEventListener("keydown", function (e) {
    if (e.key !== "Escape") { return; }
    document.querySelectorAll("details.range-pick[open]").forEach(function (d) { d.open = false; d.querySelector("summary").focus(); });
  });

  // Rückmeldung beim Absenden: Spinner im Knopf, Warte-Mauszeiger, kein doppeltes Absenden.
  // Läuft nach der Bestätigung (Bubble-Phase): abgebrochene Bestätigungen setzen nichts
  document.addEventListener("submit", function (e) {
    var form = e.target;
    if (e.defaultPrevented || (form.method || "").toLowerCase() !== "post" || form.hasAttribute("hx-post")) { return; }
    if (form.dataset.submitting === "1") { e.preventDefault(); return; }
    form.dataset.submitting = "1";
    var btn = e.submitter || form.querySelector("button[type=submit], button:not([type])");
    document.body.classList.add("busy");
    if (btn) {
      btn.classList.add("is-busy");
      btn.setAttribute("aria-busy", "true");
      var busyText = btn.getAttribute("data-busy");
      if (busyText) {
        Array.prototype.forEach.call(btn.childNodes, function (node) {
          if (node.nodeType === 3 && node.textContent.trim()) { btn.dataset.idleText = node.textContent; node.textContent = busyText; }
        });
      }
    }
  });
  window.addEventListener("pageshow", function () {
    document.body.classList.remove("busy");
    document.querySelectorAll("form[data-submitting]").forEach(function (f) { delete f.dataset.submitting; });
    document.querySelectorAll(".is-busy").forEach(function (b) {
      b.classList.remove("is-busy");
      b.removeAttribute("aria-busy");
      if (b.dataset.idleText) {
        Array.prototype.forEach.call(b.childNodes, function (node) {
          if (node.nodeType === 3 && node.textContent.trim()) { node.textContent = b.dataset.idleText; }
        });
      }
    });
  });

  // Dateivorschau zu einem Befund: die markierte Zeile ins Bild holen
  document.addEventListener("htmx:afterSettle", function (e) {
    var hit = e.target.id === "file-view" && e.target.querySelector(".fl.is-hit"), code = hit && hit.closest(".file-code");
    if (!hit) { return; }
    code.scrollTop = Math.max(0, hit.offsetTop - code.offsetTop - code.clientHeight / 2);
    e.target.scrollIntoView({ block: "nearest" });
  });

  // YAML-Felder: Prüfung während der Eingabe, gleiche Regeln wie beim Speichern
  function setupYamlCheck() {
    var url = document.body.getAttribute("data-yaml-check");
    if (!url || !window.fetch) { return; }
    document.querySelectorAll("textarea[data-yaml]").forEach(function (area) {
      var form = area.form;
      var tokenInput = form && form.querySelector("input[name=csrfmiddlewaretoken]");
      if (!tokenInput) { return; }
      var fmtSelect = area.getAttribute("data-yaml") === "inventory" && form.querySelector("[name=fmt]");
      var box = document.createElement("div");
      box.className = "yaml-status";
      box.id = (area.id || "yaml") + "-check";
      box.setAttribute("aria-live", "polite");
      area.insertAdjacentElement("afterend", box);
      var described = area.getAttribute("aria-describedby");
      area.setAttribute("aria-describedby", described ? described + " " + box.id : box.id);
      var timer = null, seq = 0;

      function jump(line) {
        var lines = area.value.split("\n"), pos = 0;
        for (var i = 0; i < line - 1 && i < lines.length; i++) { pos += lines[i].length + 1; }
        area.focus();
        area.setSelectionRange(pos, pos + (lines[line - 1] || "").length);
      }
      function show(data) {
        box.textContent = "";
        area.classList.remove("yaml-bad");
        if (!area.value.trim() || (fmtSelect && fmtSelect.value !== "yaml")) { return; }
        var problems = data.problems || [];
        if (!problems.length) {
          box.className = "yaml-status is-ok";
          box.textContent = t("yaml-ok", "YAML gültig");
          return;
        }
        box.className = "yaml-status";
        if (!data.ok) { area.classList.add("yaml-bad"); }
        problems.forEach(function (p) {
          var row = document.createElement(p.line ? "button" : "div");
          row.className = "yaml-problem is-" + p.level;
          row.textContent = p.message;
          if (p.line) {
            row.type = "button";
            row.addEventListener("click", function () { jump(p.line); });
          }
          box.appendChild(row);
        });
      }
      function run() {
        var mine = ++seq;
        if (!area.value.trim() || (fmtSelect && fmtSelect.value !== "yaml")) { show({}); return; }
        fetch(url, {
          method: "POST",
          credentials: "same-origin",
          headers: { "Content-Type": "application/json", "X-CSRFToken": tokenInput.value },
          body: JSON.stringify({ kind: area.getAttribute("data-yaml"), text: area.value, fmt: fmtSelect ? fmtSelect.value : "" })
        }).then(function (r) { return r.json(); }).then(function (data) {
          if (mine === seq) { show(data); }
        }).catch(function () {
          if (mine === seq) { box.className = "yaml-status"; box.textContent = t("yaml-unreachable", "Prüfung nicht erreichbar"); }
        });
      }
      function later() { clearTimeout(timer); timer = setTimeout(run, 500); }
      area.addEventListener("input", later);
      if (fmtSelect) { fmtSelect.addEventListener("change", run); }
      if (area.value.trim()) { run(); }
    });
  }

  // Rollen-Liste: Klick auf eine Task-Datei füllt Rolle und Task-Datei aus
  function setupRolePick() {
    function mark() {
      var role = document.getElementById("id_role_path"), tasks = document.getElementById("id_role_tasks");
      document.querySelectorAll(".role-file").forEach(function (b) {
        var file = tasks && tasks.value.trim() ? tasks.value.trim() : "main";
        b.classList.toggle("is-selected", !!role && b.getAttribute("data-role") === role.value.trim() && b.getAttribute("data-tasks") === file);
      });
    }
    document.addEventListener("click", function (e) {
      var b = e.target.closest && e.target.closest(".role-file");
      if (!b) { return; }
      var role = document.getElementById("id_role_path"), tasks = document.getElementById("id_role_tasks");
      if (role) { role.value = b.getAttribute("data-role"); role.dispatchEvent(new Event("input", { bubbles: true })); }
      if (tasks) { tasks.value = b.getAttribute("data-tasks") === "main" ? "" : b.getAttribute("data-tasks"); tasks.dispatchEvent(new Event("input", { bubbles: true })); }
      mark();
    });
    document.addEventListener("input", function (e) {
      if (e.target && (e.target.id === "id_role_path" || e.target.id === "id_role_tasks")) { mark(); }
    });
    document.body.addEventListener("htmx:afterSwap", mark);
  }

  // Job-Template: Auswahlwerte aus dem Repository (htmx-Antwort) an die passenden Felder setzen.
  // Elemente mit data-for kommen unter das Feld mit dieser id; ältere Fassungen werden ersetzt
  function setupRepoOptions() {
    var box = document.getElementById("repo-options");
    if (!box) { return; }
    function rowOf(el) { return el.closest(".fld, .form-grid > div") || el.parentElement; }
    function tokens(input, sep) {
      return input.value.split(sep).map(function (x) { return x.trim(); }).filter(Boolean);
    }
    function markChips() {
      document.querySelectorAll(".pick-chips").forEach(function (c) {
        var input = document.getElementById(c.getAttribute("data-for"));
        if (!input) { return; }
        var have = tokens(input, c.getAttribute("data-sep"));
        c.querySelectorAll(".pick-chip").forEach(function (b) {
          b.classList.toggle("is-selected", have.indexOf(b.getAttribute("data-value")) >= 0);
        });
      });
    }
    function checkPlaybook() {
      var input = document.getElementById("id_playbook"), list = document.getElementById("repo-playbooks");
      var note = document.querySelector(".pick-check[data-for='id_playbook']");
      if (!input || !list || !note) { return; }
      var known = Array.prototype.map.call(list.options, function (o) { return o.value; });
      var v = input.value.trim();
      note.hidden = !v || !known.length || known.indexOf(v) >= 0;
      note.textContent = note.getAttribute("data-msg");
      input.classList.toggle("is-unknown", !note.hidden);
    }
    // Nur zeigen, was für das gewählte Playbook wirklich gilt: seine Tags und wie viele Hosts gleichzeitig laufen
    function scope() {
      var target = chosenTarget(), tags = document.getElementById("id_tags"), note = document.querySelector(".pick-check[data-for='id_tags']");
      document.querySelectorAll(".pick-open-wrap[data-title-own]").forEach(function (w) {
        w.querySelector(".pick-count").textContent = target ? target.tags.length : w.querySelectorAll(".pick-items span").length;
      });
      if (tags && note) {
        var special = ["all", "always", "never", "tagged", "untagged"];
        var wrong = target && !target.open ? tokens(tags, ",").filter(function (v) { return special.indexOf(v) < 0 && target.tags.indexOf(v) < 0; }) : [];
        note.hidden = !wrong.length;
        note.textContent = wrong.length ? note.getAttribute("data-msg").replace("{p}", target.name).replace("{t}", wrong.join(", ")) : "";
      }
      var skip = document.getElementById("id_skip_tags"), plan = document.querySelector(".tag-plan[data-for='id_tags']");
      if (tags && plan) { tagPlan(plan, plan, target, tokens(tags, ","), (skip && skip.value.trim()) || !note.hidden); }
      var forks = document.getElementById("id_forks"), batch = document.querySelector(".batch-note[data-for='id_forks']");
      if (forks && batch) {
        var serial = target ? target.serial : "", one = serial === "one", row = rowOf(forks), tip = row.querySelector(".info-tip");
        forks.hidden = one;
        batch.hidden = !serial;
        batch.classList.toggle("is-field", one);
        batch.textContent = !serial ? "" : one ? batch.getAttribute("data-one") : serial === "?" ? batch.getAttribute("data-open") : batch.getAttribute("data-some").replace("{n}", serial);
        if (tip) {
          if (!tip.dataset.own) { tip.dataset.own = tip.getAttribute("data-tip"); }
          var text = one ? batch.getAttribute("data-one-tip") : serial ? batch.getAttribute("data-some-tip") : tip.dataset.own;
          tip.setAttribute("data-tip", text); tip.setAttribute("aria-label", text);
        }
      }
    }
    function place() {
      box.querySelectorAll("[data-for]").forEach(function (el) {
        var id = el.getAttribute("data-for"), target = document.getElementById(id);
        document.querySelectorAll("[data-for='" + id + "']").forEach(function (old) {
          if (old !== el && !box.contains(old) && old.className === el.className) { old.remove(); }
        });
        if (!target) { el.remove(); return; }
        if (el.classList.contains("pick-slot-fill")) { target.replaceChildren(el); return; }
        rowOf(target).appendChild(el);
      });
      // Felder ohne neue Werte: alte Vorschläge entfernen (z. B. anderes Inventory ohne Gruppen)
      ["id_tags", "id_skip_tags", "id_limit"].forEach(function (id) {
        var all = document.querySelectorAll(".pick-chips[data-for='" + id + "']");
        if (all.length > 1) { for (var i = 0; i < all.length - 1; i++) { all[i].remove(); } }
      });
      markChips();
      checkPlaybook();
      scope();
    }
    document.body.addEventListener("htmx:beforeSwap", function (e) {
      if (e.detail.target !== box) { return; }
      // Vorschläge der vorigen Antwort weg, die neue Antwort bringt die aktuellen
      document.querySelectorAll(".repo-read, .pick-chips, .pick-check, .os-warn, .pick-open-wrap, .batch-note").forEach(function (el) { el.remove(); });
    });
    document.body.addEventListener("htmx:afterSwap", function (e) {
      if (e.detail.target !== box) { return; }
      var fresh = document.getElementById("repo-refresh");
      if (fresh) { fresh.value = ""; }
      place();
    });
    document.addEventListener("click", function (e) {
      var chip = e.target.closest && e.target.closest(".pick-chip");
      if (chip) {
        var wrap = chip.closest(".pick-chips"), input = document.getElementById(wrap.getAttribute("data-for"));
        var sep = wrap.getAttribute("data-sep"), v = chip.getAttribute("data-value"), have = tokens(input, sep);
        var i = have.indexOf(v);
        if (i >= 0) { have.splice(i, 1); } else { have.push(v); }
        input.value = have.join(sep === "," ? ", " : sep);
        input.dispatchEvent(new Event("input", { bubbles: true }));
        markChips();
        return;
      }
      if (e.target.closest && e.target.closest("[data-repo-reload]")) {
        var fresh = document.getElementById("repo-refresh");
        if (fresh) { fresh.value = "1"; }
        if (window.htmx) { window.htmx.trigger(box, "repo-reload"); }
      }
    });
    document.addEventListener("input", function (e) {
      if (!e.target) { return; }
      if (e.target.id === "id_playbook") { checkPlaybook(); }
      if (["id_tags", "id_skip_tags", "id_limit"].indexOf(e.target.id) >= 0) { markChips(); }
      if (["id_tags", "id_playbook", "id_role_path", "id_role_tasks"].indexOf(e.target.id) >= 0) { scope(); }
    });
    document.addEventListener("change", function (e) { if (["id_kind", "id_playbook", "id_role_path", "id_role_tasks"].indexOf(e.target.id) >= 0) { scope(); } });
  }

  // Tabellen: Spalten ohne jeden Inhalt ausblenden (z. B. «Beschreibung», wenn keine Zeile eine hat).
  // Erste und letzte Spalte bleiben immer
  function tidyTables(root) {
    (root || document).querySelectorAll("table.table").forEach(function (table) {
      var head = table.tHead && table.tHead.rows[0];
      var rows = table.tBodies[0] ? Array.prototype.slice.call(table.tBodies[0].rows) : [];
      if (!head || !rows.length) { return; }
      var n = head.cells.length;
      for (var i = 1; i < n - 1; i++) {
        var empty = rows.every(function (r) {
          if (r.cells.length !== n) { return true; }
          var c = r.cells[i];
          return !c.textContent.trim() && !c.querySelector("img, svg, input, button, select, a");
        });
        // Zeilen mit anderer Spaltenzahl (z. B. «keine Einträge») zählen nicht
        if (rows.every(function (r) { return r.cells.length !== n; })) { empty = false; }
        head.cells[i].classList.toggle("col-empty", empty);
        rows.forEach(function (r) { if (r.cells.length === n) { r.cells[i].classList.toggle("col-empty", empty); } });
      }
      // Beschriftung für die Kartenansicht
      rows.forEach(function (r) {
        if (r.cells.length !== n) { return; }
        for (var j = 1; j < n; j++) { r.cells[j].setAttribute("data-label", head.cells[j].textContent.trim()); }
      });
      fitTable(table);
      if (!table._fitWatch && window.ResizeObserver) {
        table._fitWatch = new ResizeObserver(function () { fitTable(table); });
        table._fitWatch.observe(table.parentElement);
      }
    });
  }

  // Passt eine Tabelle auch mit umbrochenem Text nicht in die Breite (schmales Fenster, Browser-Zoom),
  // wird jede Zeile zu einer Karte mit Beschriftung. Kein waagrechtes Scrollen, nichts abgeschnitten
  function fitTable(table) {
    var box = table.parentElement;
    if (!box || !box.clientWidth) { return; }
    table.classList.remove("table-stack");
    var avail = box.clientWidth;
    function wide() {
      var before = table.style.width;
      table.style.width = "min-content";
      var need = table.offsetWidth; // nicht getBoundingClientRect: das rechnet den Zoom der Fläche mit
      table.style.width = before;
      return need > avail + 1;
    }
    var head = table.tHead && table.tHead.rows[0];
    if (head && table.closest(".dash-widget") && window.matchMedia("(min-width: 761px)").matches) { dropColumns(table, head, wide); return; }
    table.classList.toggle("table-stack", wide());
  }

  // Im Dashboard ist die Höhe fest: statt Karten fallen Spalten weg, zuerst die unwichtigen (opt), dann die
  // mittleren von rechts, zuletzt die letzte. Der Name und ein Symbol davor bleiben
  function dropColumns(table, head, wide) {
    function show(i, on) {
      Array.prototype.forEach.call(table.rows, function (r) { if (r.cells.length === head.cells.length) { r.cells[i].classList.toggle("col-cut", !on); } });
    }
    var opt = [], rest = [], name = 0;
    // Der Name ist die erste Spalte mit Text, davor kann ein Symbol stehen (Status, Modus)
    while (name < head.cells.length - 1 && /(^| )c( |$)/.test(head.cells[name].className)) { name++; }
    for (var i = head.cells.length - 1; i > name; i--) {
      show(i, true);
      (/\bopt/.test(head.cells[i].className) ? opt : rest).push(i);
    }
    var order = opt.concat(rest.slice(1), rest.slice(0, 1));
    while (order.length && wide()) { show(order.shift(), false); }
  }

  // Browser ohne «field-sizing: content» (z. B. Firefox): Textfelder per Skript mitwachsen lassen,
  // die Grenze setzt max-height im CSS
  function setupAutoGrow() {
    if (window.CSS && CSS.supports && CSS.supports("field-sizing", "content")) { return; }
    function grow(a) { a.style.height = "auto"; a.style.height = (a.scrollHeight + 2) + "px"; }
    document.querySelectorAll(".form textarea").forEach(grow);
    // In einem zugeklappten Abschnitt ist die Höhe 0: beim Öffnen neu messen
    document.addEventListener("toggle", function (e) {
      if (e.target.open && e.target.matches("details.form-fold")) { e.target.querySelectorAll("textarea").forEach(grow); }
    }, true);
    document.addEventListener("input", function (e) {
      if (e.target && e.target.matches && e.target.matches(".form textarea")) { grow(e.target); }
    });
  }

  // Auswahlliste unter einem Textfeld (data-suggest = id einer datalist): öffnet beim Klick ins Feld, filtert
  // beim Tippen, Pfeiltasten und Enter wählen, Escape schliesst. Eigene Werte bleiben möglich
  function setupSuggest() {
    var box = null, input = null, active = -1;
    function options(inp) {
      var list = document.getElementById(inp.getAttribute("data-suggest"));
      // Task-Dateien: nur die der gewählten Rolle
      if (inp.id === "id_role_tasks") {
        var role = document.getElementById("id_role_path");
        var v = role ? role.value.trim().replace(/\/+$/, "") : "";
        var own = v && Array.prototype.find.call(document.querySelectorAll("datalist.role-task-list"), function (d) { return d.getAttribute("data-role") === v; });
        if (own) { list = own; } else if (v) { return []; }
      }
      var all = list ? Array.prototype.map.call(list.options, function (o) { return o.value; }) : [];
      if (inp.id !== "id_playbook" && inp.id !== "id_role_path") { return all; }
      // Zum Zielsystem Passendes zuerst, dann was sich nicht zuordnen lässt. Was sicher nicht passt, fehlt
      var own = {};
      document.querySelectorAll("#repo-systems span").forEach(function (x) { own[x.getAttribute("data-path")] = true; });
      var fits = all.filter(function (v) { return !otherSystem(v); });
      return fits.filter(function (v) { return own[v]; }).concat(fits.filter(function (v) { return !own[v]; }));
    }
    function close() { if (box) { box.remove(); } box = null; input = null; active = -1; }
    function pick(v) {
      var inp = input;
      inp.value = v;
      inp.dispatchEvent(new Event("input", { bubbles: true }));
      inp.dispatchEvent(new Event("change", { bubbles: true }));
      close();
    }
    function mark() {
      if (!box) { return; }
      var items = box.querySelectorAll(".suggest-item");
      items.forEach(function (it, i) { it.classList.toggle("is-active", i === active); });
      if (items[active]) { items[active].scrollIntoView({ block: "nearest" }); }
    }
    function open(inp) {
      var all = options(inp);
      if (!all.length) { close(); return; }
      var q = inp.value.trim().toLowerCase();
      var exact = all.indexOf(inp.value.trim()) >= 0;
      var shown = (!q || exact) ? all : all.filter(function (v) { return v.toLowerCase().indexOf(q) >= 0; });
      if (box && input !== inp) { close(); }
      input = inp;
      if (!box) {
        box = document.createElement("div");
        box.className = "suggest-box";
        box.setAttribute("role", "listbox");
        box.addEventListener("mousedown", function (e) { e.preventDefault(); });
        box.addEventListener("click", function (e) {
          var it = e.target.closest(".suggest-item");
          if (it) { pick(it.getAttribute("data-value")); }
        });
        inp.insertAdjacentElement("afterend", box);
      }
      box.style.top = (inp.offsetTop + inp.offsetHeight + 2) + "px";
      box.replaceChildren();
      var head = document.createElement("div");
      head.className = "suggest-head";
      head.textContent = shown.length + " / " + all.length;
      box.appendChild(head);
      shown.forEach(function (v) {
        var it = document.createElement("div");
        it.className = "suggest-item" + (v === inp.value.trim() ? " is-current" : "");
        it.setAttribute("role", "option");
        it.setAttribute("data-value", v);
        var cut = v.lastIndexOf("/");
        var dir = document.createElement("span"); dir.className = "suggest-dir"; dir.textContent = cut >= 0 ? v.slice(0, cut + 1) : "";
        var base = document.createElement("span"); base.className = "suggest-base"; base.textContent = cut >= 0 ? v.slice(cut + 1) : v;
        it.appendChild(dir); it.appendChild(base);
        box.appendChild(it);
      });
      if (!shown.length) {
        var none = document.createElement("div");
        none.className = "suggest-none";
        none.textContent = t("suggest-none", "Kein Treffer");
        box.appendChild(none);
      }
      active = -1;
    }
    document.addEventListener("focusin", function (e) {
      if (e.target.matches && e.target.matches("input[data-suggest]")) { open(e.target); }
    });
    document.addEventListener("click", function (e) {
      if (e.target.matches && e.target.matches("input[data-suggest]")) { open(e.target); }
    });
    document.addEventListener("input", function (e) {
      if (e.target.matches && e.target.matches("input[data-suggest]") && document.activeElement === e.target) { open(e.target); }
    });
    document.addEventListener("focusout", function (e) { if (e.target === input) { close(); } });
    document.addEventListener("keydown", function (e) {
      if (!box || e.target !== input) { return; }
      var n = box.querySelectorAll(".suggest-item").length;
      if (e.key === "ArrowDown") { active = Math.min(n - 1, active + 1); mark(); e.preventDefault(); }
      else if (e.key === "ArrowUp") { active = Math.max(0, active - 1); mark(); e.preventDefault(); }
      else if (e.key === "Enter" && active >= 0) { pick(box.querySelectorAll(".suggest-item")[active].getAttribute("data-value")); e.preventDefault(); }
      else if (e.key === "Escape") { close(); }
    });
    // Neue Werte aus dem Repository: offene Liste aktualisieren
    document.body.addEventListener("htmx:afterSwap", function () { if (input && document.activeElement === input) { open(input); } });
  }

  // Auswahlfenster für Tags, Skip-Tags und Limit. Gruppen lassen sich aufklappen; ist eine Gruppe gewählt, sind ihre Hosts
  // schon dabei. Eigene Werte im Feld (z. B. «web:!web-03») bleiben erhalten
  function setupPickDialog() {
    var dlg = document.getElementById("pick-dialog");
    if (!dlg) { return; }
    var list = dlg.querySelector(".pick-list"), filter = dlg.querySelector(".pick-filter");
    var count = dlg.querySelector(".pick-dialog-count");
    var current = null, groups = [], loose = [], offered = [], chosen = {}, opened = {}, rest = "";
    var scopeRow = dlg.querySelector(".pick-scope"), scopeBox = scopeRow.querySelector("input"), source = null, hints = {};
    function tokens(input, sep) { return input.value.split(sep).map(function (x) { return x.trim(); }).filter(Boolean); }
    function query() { return filter.value.trim().toLowerCase(); }
    function hit(v, q) { return !q || v.toLowerCase().indexOf(q) >= 0; }
    function el(tag, cls, text) { var x = document.createElement(tag); x.className = cls; if (text !== undefined) { x.textContent = text; } return x; }
    function updateCount() {
      count.textContent = Object.keys(chosen).length + " / " + offered.length;
      var words = document.querySelector(".tag-plan[data-for='id_tags']"), plan = dlg.querySelector(".tag-plan");
      plan.hidden = true;
      if (words && current && current.input.id === "id_tags") { tagPlan(plan, words, chosenTarget(), offered.filter(function (v) { return chosen[v]; })); }
    }
    function row(v, covered) {
      var label = el("label", "pick-row"), cb = document.createElement("input"), txt = el("span", "", v);
      label.setAttribute("data-value", v);
      cb.type = "checkbox"; cb.value = v; cb.checked = covered || !!chosen[v]; cb.disabled = !!covered;
      cb.setAttribute("form", "repo-none");
      txt.title = v;
      label.append(cb, txt);
      if (hints[v]) { label.classList.add("has-hint"); label.appendChild(el("small", "", hints[v])); }
      return label;
    }
    function rows(values, covered) {
      var box = el("div", "pick-rows");
      values.forEach(function (v) { box.appendChild(row(v, covered)); });
      return box;
    }
    function render() {
      var q = query(), top = list.scrollTop, frag = document.createDocumentFragment();
      groups.forEach(function (g) {
        var hosts = q ? g.hosts.filter(function (h) { return hit(h, q); }) : g.hosts;
        if (!hit(g.name, q) && !hosts.length) { return; }
        var open = q ? hosts.length > 0 : !!opened[g.name], node = el("div", "pick-node"), head = el("div", "pick-node-head");
        var btn = el("button", "pick-toggle");
        btn.type = "button"; btn.disabled = !g.hosts.length;
        btn.setAttribute("aria-expanded", open ? "true" : "false");
        btn.setAttribute("aria-label", t("group-open", "Hosts der Gruppe anzeigen") + ": " + g.name);
        btn.setAttribute("data-toggle", g.name);
        head.append(btn, row(g.name), el("span", "pick-node-count", g.hosts.length));
        node.appendChild(head);
        if (open) { node.appendChild(rows(hosts, !!chosen[g.name])); }
        frag.appendChild(node);
      });
      var free = loose.filter(function (v) { return hit(v, q); });
      if (free.length) {
        if (groups.length) { frag.appendChild(el("div", "pick-group-title", rest)); }
        frag.appendChild(rows(free));
      }
      if (!frag.childNodes.length) { frag.appendChild(el("p", "suggest-none", offered.length ? t("suggest-none", "Kein Treffer") : list.getAttribute("data-none"))); }
      if (hints.open) { frag.appendChild(el("p", "pick-more", hints.open)); }
      list.replaceChildren(frag);
      list.scrollTop = top;
      updateCount();
    }
    // Tags: zuerst nur die des gewählten Playbooks, auf Wunsch alle des Repositorys
    function own(wrap) {
      var target = wrap.hasAttribute("data-title-own") ? chosenTarget() : null;
      scopeRow.hidden = !target;
      return target && !scopeBox.checked ? target : null;
    }
    function open(wrap) { source = wrap; scopeBox.checked = false; if (fill(wrap)) { dlg.showModal(); (dlg.classList.contains("is-short") && list.querySelector("input") || filter).focus(); } }
    scopeBox.addEventListener("change", function () { var keep = chosen; fill(source); Object.keys(keep).forEach(function (v) { if (offered.indexOf(v) >= 0) { chosen[v] = true; } }); render(); });
    function fill(wrap) {
      var input = document.getElementById(wrap.getAttribute("data-for")), box = wrap.querySelector(".pick-items");
      if (!input) { return false; }
      current = { input: input, sep: wrap.getAttribute("data-sep") };
      var target = own(wrap);
      hints = {};
      dlg.querySelector("#pick-title").textContent = target ? wrap.getAttribute("data-title-own").replace("{p}", target.name) : wrap.getAttribute("data-title");
      groups = []; loose = []; offered = []; chosen = {}; opened = {}; rest = box.getAttribute("data-rest") || "";
      var grouped = {};
      box.querySelectorAll("span").forEach(function (item) {
        var v = item.getAttribute("data-value"), hosts = item.getAttribute("data-hosts");
        offered.push(v);
        if (hosts === null) { loose.push(v); return; }
        hosts = hosts.split(" ").filter(Boolean);
        hosts.forEach(function (h) { grouped[h] = true; });
        groups.push({ name: v, hosts: hosts });
      });
      loose = loose.filter(function (v) { return !grouped[v]; });
      if (target) { loose = target.tags.slice(); if (target.open) { hints.open = list.getAttribute("data-open"); } }
      var played = wrap.hasAttribute("data-title-own") ? chosenTarget() : null;
      if (played) {
        played.never.forEach(function (v) { hints[v] = list.getAttribute("data-never"); });
        // Ein Tag, der nur auf Wunsch läuft, schliesst alles andere aus. «all» dazu heisst: beides
        if (played.never.length && input.id === "id_tags") { loose = ["all"].concat(loose.filter(function (v) { return v !== "all"; })); hints.all = list.getAttribute("data-all"); }
        offered = loose.slice();
      }
      var have = tokens(input, current.sep);
      offered.forEach(function (v) { if (have.indexOf(v) >= 0) { chosen[v] = true; } });
      // Gruppen mit einzeln gewählten Hosts gleich zeigen
      groups.forEach(function (g) { opened[g.name] = g.hosts.some(function (h) { return chosen[h]; }); });
      filter.value = "";
      list.scrollTop = 0;
      // Wenige Einträge brauchen weder Filter noch grosses Fenster
      dlg.classList.toggle("is-short", !groups.length && offered.length <= 10);
      dlg.classList.toggle("is-tags", !groups.length);
      render();
      return true;
    }
    function apply() {
      if (!current) { return; }
      // Werte, die nicht aus der Liste stammen, behalten (Muster wie web-0* oder !web-03)
      var own = tokens(current.input, current.sep).filter(function (v) { return offered.indexOf(v) < 0; });
      var picked = offered.filter(function (v) { return chosen[v]; });
      current.input.value = own.concat(picked).join(current.sep === "," ? ", " : current.sep);
      current.input.dispatchEvent(new Event("input", { bubbles: true }));
      current.input.dispatchEvent(new Event("change", { bubbles: true }));
      dlg.close();
    }
    document.addEventListener("click", function (e) {
      var btn = e.target.closest && e.target.closest(".pick-open");
      if (btn) { open(btn.closest(".pick-open-wrap")); }
    });
    list.addEventListener("click", function (e) {
      var btn = e.target.closest(".pick-toggle");
      if (!btn) { return; }
      var name = btn.getAttribute("data-toggle");
      opened[name] = btn.getAttribute("aria-expanded") !== "true";
      if (query()) { filter.value = ""; }
      render();
      var again = Array.prototype.filter.call(list.querySelectorAll(".pick-toggle"), function (b) { return b.getAttribute("data-toggle") === name; })[0];
      if (again) { again.focus(); }
    });
    list.addEventListener("change", function (e) {
      var v = e.target.value;
      if (e.target.checked) { chosen[v] = true; } else { delete chosen[v]; }
      render();
      var again = Array.prototype.filter.call(list.querySelectorAll("input"), function (c) { return c.value === v; })[0];
      if (again) { again.focus({ preventScroll: true }); }
    });
    filter.addEventListener("input", render);
    filter.addEventListener("keydown", function (e) { if (e.key === "Enter") { e.preventDefault(); apply(); } });
    dlg.querySelector(".pick-all").addEventListener("click", function () {
      var q = query();
      groups.forEach(function (g) {
        if (hit(g.name, q)) { chosen[g.name] = true; }
        else { g.hosts.forEach(function (h) { if (hit(h, q)) { chosen[h] = true; } }); }
      });
      loose.forEach(function (v) { if (hit(v, q)) { chosen[v] = true; } });
      render();
    });
    dlg.querySelector(".pick-none").addEventListener("click", function () { chosen = {}; render(); });
    dlg.querySelector(".pick-cancel").addEventListener("click", function () { dlg.close(); });
    dlg.querySelector(".pick-apply").addEventListener("click", apply);
  }

  // Ungespeicherte Formulare: vor dem Verlassen der Seite fragt der Browser nach. Verglichen wird mit dem Stand vor der
  // ersten Eingabe, wer alles zurücknimmt, wird also nicht gefragt
  function setupUnsaved() {
    var forms = Array.prototype.filter.call(document.querySelectorAll("form.form"), function (f) { return f.method === "post"; });
    if (!forms.length) { return; }
    var before = null, leaving = false;
    function state(form) {
      var out = [];
      new FormData(form).forEach(function (v, k) { if (k !== "csrfmiddlewaretoken") { out.push([k, typeof v === "string" ? v : v.name + v.size]); } });
      return JSON.stringify(out);
    }
    // Nach einem Fehler beim Speichern sind die gezeigten Werte noch nicht gespeichert
    function first() { if (!before) { before = forms.map(function (f) { return f.querySelector(".errorlist, .alert[role=alert]") ? "" : state(f); }); } }
    document.addEventListener("pointerdown", first, true);
    document.addEventListener("focusin", first, true);
    document.addEventListener("submit", function (e) {
      if (e.defaultPrevented) { return; }
      var asked = e.target.hasAttribute("data-confirm") || (e.submitter && e.submitter.hasAttribute("data-confirm"));
      if (asked || forms.indexOf(e.target) >= 0) { leaving = true; }
    });
    document.addEventListener("click", function (e) {
      var cancel = e.target.closest && e.target.closest("form.form .actions a[href]");
      if (cancel && !e.ctrlKey && !e.metaKey && !e.shiftKey) { leaving = true; }
    });
    window.addEventListener("beforeunload", function (e) {
      if (leaving || !before || forms.every(function (f, i) { return !f.isConnected || state(f) === before[i]; })) { return; }
      e.preventDefault();
      e.returnValue = "";
    });
    document.addEventListener("form-leave", function () { leaving = true; });
    document.addEventListener("leave-check", function (e) {
      if (!leaving && before && forms.some(function (f, i) { return f.isConnected && state(f) !== before[i]; })) { e.preventDefault(); }
    });
    window.addEventListener("pageshow", function (e) { if (e.persisted) { leaving = false; } });
  }

  // Links in Tachyon fragen im eigenen Dialog nach. Das Fenster des Browsers lässt sich nicht gestalten, es bleibt nur
  // beim Schliessen und Neuladen. Wer etwas Ungespeichertes hat, meldet sich mit preventDefault auf «leave-check»
  function setupLeave() {
    document.addEventListener("click", function (e) {
      var a = e.target.closest && e.target.closest("a[href]"), dlg = document.getElementById("confirm-dialog");
      if (!a || !dlg || !dlg.showModal || e.defaultPrevented || e.button || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) { return; }
      if (a.target || a.hasAttribute("download") || a.origin !== window.location.origin || a.getAttribute("href").charAt(0) === "#") { return; }
      if (document.dispatchEvent(new Event("leave-check", { cancelable: true }))) { return; }
      e.preventDefault();
      var ok = document.getElementById("confirm-ok");
      document.getElementById("confirm-title").textContent = t("leave-title", "Änderungen verwerfen");
      document.getElementById("confirm-text").textContent = t("leave", "Nicht gespeicherte Änderungen gehen verloren");
      document.getElementById("confirm-list").hidden = true;
      ok.textContent = t("leave-ok", "Verwerfen");
      ok.className = "btn btn-danger-solid";
      dlg.returnValue = "";
      dlg.addEventListener("close", function () {
        if (dlg.returnValue !== "ok") { return; }
        document.dispatchEvent(new Event("form-leave"));
        window.location.assign(a.href);
      }, { once: true });
      dlg.showModal();
    });
  }

  // Sprachwahl: ein <details>, das ohne JavaScript geht. Hier nur Pfeiltasten, Escape und Klick daneben
  function setupLanguage() {
    document.querySelectorAll(".lang-menu").forEach(function (menu) {
      var items = Array.prototype.slice.call(menu.querySelectorAll("button")), head = menu.querySelector("summary");
      menu.addEventListener("toggle", function () {
        if (menu.open) { (menu.querySelector("[aria-current]") || items[0]).focus({ preventScroll: true }); }
      });
      menu.addEventListener("keydown", function (e) {
        if (!menu.open) { return; }
        var step = { ArrowDown: 1, ArrowUp: -1 }[e.key], at = items.indexOf(document.activeElement);
        if (e.key === "Escape") { menu.open = false; head.focus(); }
        else if (step) { items[(at + step + items.length) % items.length].focus(); }
        else if (e.key === "Home" || e.key === "End") { items[e.key === "Home" ? 0 : items.length - 1].focus(); }
        else { return; }
        e.preventDefault();
      });
      document.addEventListener("pointerdown", function (e) { if (!menu.contains(e.target)) { menu.open = false; } });
      menu.addEventListener("focusout", function (e) { if (e.relatedTarget && !menu.contains(e.relatedTarget)) { menu.open = false; } });
    });
  }

  // Mehrere Zeilen auswählen: Leiste unten an der Tabelle, Umschalt+Klick wählt den Bereich dazwischen
  function setupBulk() {
    var bar = document.getElementById("bulk"), last = null;
    if (!bar) { return; }
    var all = bar.querySelector("[data-bulk-all]"), text = bar.querySelector(".bulk-count");
    function boxes() { return Array.prototype.slice.call(document.querySelectorAll(".row-pick")); }
    function update() {
      var list = boxes(), on = list.filter(function (b) { return b.checked; });
      bar.hidden = !on.length;
      all.checked = on.length === list.length;
      all.indeterminate = !all.checked;
      text.textContent = t("picked", "{n} ausgewählt").replace("{n}", on.length);
      bar.querySelectorAll("button[name=action]").forEach(function (btn) {
        var fit = on.filter(function (b) { return b.getAttribute("data-kind") === btn.value; });
        btn.disabled = !fit.length;
        btn.hidden = !fit.length && btn.value !== "rerun" && btn.value !== "off";
        btn.querySelector("span").textContent = fit.length ? "(" + fit.length + ")" : "";
        btn.setAttribute("data-confirm-list", JSON.stringify(fit.map(function (b) { return b.getAttribute("data-name"); })));
      });
      list.forEach(function (b) { b.closest("tr").classList.toggle("is-picked", b.checked); });
    }
    document.addEventListener("click", function (e) {
      var box = e.target.closest && e.target.closest(".row-pick");
      // Die ganze Zelle zählt, das Kästchen allein ist für Finger zu klein
      if (!box && e.target.matches && e.target.matches("td") && e.target.querySelector(":scope > .row-pick")) { box = e.target.querySelector(".row-pick"); box.checked = !box.checked; }
      if (!box) { return; }
      var list = boxes(), a = list.indexOf(last), b = list.indexOf(box);
      if (e.shiftKey && a >= 0) { list.slice(Math.min(a, b), Math.max(a, b) + 1).forEach(function (x) { x.checked = box.checked; }); }
      last = box;
      update();
    });
    all.addEventListener("change", function () { boxes().forEach(function (b) { b.checked = all.checked; }); update(); });
    // Nur senden, wofür die Aktion gilt: laufende Jobs lassen sich nicht neu starten, beendete nicht stoppen
    bar.addEventListener("submit", function (e) {
      if (e.defaultPrevented || !e.submitter) { return; }
      boxes().forEach(function (b) { if (b.getAttribute("data-kind") !== e.submitter.value) { b.checked = false; } });
    });
    window.addEventListener("pageshow", update);
    update();
  }

  // Suche oben: Treffer schon beim Tippen, mit den Pfeiltasten wählen. Ein Job-Template öffnet gleich das Start-Formular
  function setupQuick() {
    var input = document.getElementById("global-search"), box = document.getElementById("quick");
    if (!input || !box) { return; }
    var timer = 0, no = 0, active = -1;
    function items() { return Array.prototype.slice.call(box.querySelectorAll(".quick-item")); }
    function show(on) {
      box.hidden = !on;
      input.setAttribute("aria-expanded", on ? "true" : "false");
      if (!on) { active = -1; input.removeAttribute("aria-activedescendant"); }
    }
    function mark() {
      items().forEach(function (a, i) { a.classList.toggle("is-active", i === active); a.setAttribute("aria-selected", i === active ? "true" : "false"); });
      var now = items()[active];
      if (now) { input.setAttribute("aria-activedescendant", now.id); now.scrollIntoView({ block: "nearest" }); } else { input.removeAttribute("aria-activedescendant"); }
    }
    function load() {
      var q = input.value.trim(), mine = ++no;
      if (q.length < 2) { show(false); return; }
      fetch(input.form.action + "?kurz=1&q=" + encodeURIComponent(q), { credentials: "same-origin" })
        .then(function (r) { return r.ok && !r.redirected ? r.text() : ""; })
        .then(function (html) {
          if (mine !== no || document.activeElement !== input) { return; }
          box.innerHTML = html;
          items().forEach(function (a, i) { a.id = "quick-" + i; a.tabIndex = -1; });
          active = -1;
          show(html.trim() !== "");
        }).catch(function () { show(false); });
    }
    input.addEventListener("input", function () { window.clearTimeout(timer); timer = window.setTimeout(load, 180); });
    input.addEventListener("focus", function () { if (input.value.trim().length > 1 && box.hidden) { load(); } });
    input.addEventListener("blur", function () { no++; show(false); });
    box.addEventListener("mousedown", function (e) { e.preventDefault(); });
    input.addEventListener("keydown", function (e) {
      var n = items().length;
      if (box.hidden) { return; }
      if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); active = (active + (e.key === "ArrowDown" ? 1 : active < 0 ? 0 : -1) + n) % n; mark(); }
      else if (e.key === "Enter" && active >= 0) { e.preventDefault(); items()[active].click(); }
      else if (e.key === "Escape") { e.preventDefault(); show(false); }
    });
  }

  // Job fertig: Zeichen im Titel des Tabs und, wenn eingeschaltet, eine Meldung des Browsers. Die Seite des Jobs muss
  // offen sein, darf aber im Hintergrund liegen. Meldungen gibt es nur über https oder localhost
  function setupJobDone() {
    var state = document.getElementById("run-state"), btn = document.getElementById("job-notify");
    if (!state || state.hasAttribute("data-final") || !btn) { return; }
    var able = "Notification" in window && window.isSecureContext, KEY = "tachyon-notify";
    function wanted() { try { return able && window.localStorage.getItem(KEY) === "1" && Notification.permission === "granted"; } catch (e) { return false; } }
    function draw() { btn.setAttribute("aria-pressed", wanted() ? "true" : "false"); }
    function store(on) { try { window.localStorage.setItem(KEY, on ? "1" : "0"); } catch (e) { /* privat */ } draw(); }
    btn.hidden = !able;
    draw();
    btn.addEventListener("click", function () {
      if (wanted()) { store(false); return; }
      Notification.requestPermission().then(function (answer) {
        store(answer === "granted");
        if (answer !== "granted") { window.alert(t("notify-denied", "Meldungen sind im Browser gesperrt. Erlaube sie in den Einstellungen der Seite")); }
      });
    });
    document.body.addEventListener("htmx:afterSettle", function once() {
      var now = document.getElementById("run-state"), result = now && now.getAttribute("data-final");
      if (!result) { return; }
      document.body.removeEventListener("htmx:afterSettle", once);
      document.title = (result === "ok" ? "✓ " : "✗ ") + document.title;
      btn.hidden = true;
      if (wanted() && document.hidden) {
        var note = new Notification(btn.getAttribute("data-title"), { body: now.textContent.trim(), tag: "job-" + window.location.pathname });
        note.onclick = function () { window.focus(); note.close(); };
      }
    });
  }

  // Job-Output über das ganze Fenster: Knopf oder Esc schaltet zurück
  function setupLogMax() {
    var btn = document.getElementById("log-max");
    var card = btn && btn.closest(".card.live");
    if (!card) { return; }
    var use = btn.querySelector("use");
    function set(on) {
      card.classList.toggle("is-max", on);
      document.body.classList.toggle("log-max-open", on);
      btn.setAttribute("aria-pressed", on ? "true" : "false");
      if (use) { use.setAttribute("href", use.getAttribute("href").replace(on ? "#maximize" : "#minimize", on ? "#minimize" : "#maximize")); }
    }
    btn.addEventListener("click", function () { set(!card.classList.contains("is-max")); });
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && card.classList.contains("is-max") && !document.querySelector("dialog[open]")) { set(false); }
    });
  }

  document.addEventListener("DOMContentLoaded", function () {
    tidyTables();
    setupLogMax();
    setupPickDialog();
    setupBulk();
    setupQuick();
    setupJobDone();
    setupSuggest();
    setupAutoGrow();
    document.body.addEventListener("htmx:afterSettle", function (e) { tidyTables(e.target && e.target.closest ? (e.target.closest("table") || e.target).parentNode : null); });
    try { window.localStorage.removeItem("tachyon.nav.collapsed"); } catch (e) { /* alter Speicherort */ }
    setupDrawer();
    setupSlug();
    setupFieldKinds();
    var btn = document.getElementById("nav-toggle");
    if (btn) { btn.addEventListener("click", toggleNav); }
    document.addEventListener("keydown", function (e) {
      if ((e.ctrlKey || e.metaKey) && (e.key === "b" || e.key === "B")) { e.preventDefault(); toggleNav(); }
    });
    setupLog();
    setupFailures();
    setupCodes();
    setupInventoryKind();
    setupTemplateKind();
    setupPlatform();
    setupAdhoc();
    setupProjectIcon();
    setupStart();
    setupFolds();
    setupChannelKind();
    setupStoreKind();
    setupCredentialKind();
    setupChoices();
    setupSelects();
    setupSecurityKeys();
    setupYamlCheck();
    setupRolePick();
    setupRepoOptions();
    setupTheme();
    setupSearchKey();
    setupTips();
    setupUnsaved(); setupLeave();
    setupLanguage();
    // Sprache: Auswahl sendet sofort, der Knopf ist nur ohne JavaScript nötig
    document.querySelectorAll("select[data-autosubmit]").forEach(function (sel) {
      var b = sel.form && sel.form.querySelector(".js-hide");
      if (b) { b.hidden = true; }
      sel.addEventListener("change", function () { sel.form.submit(); });
    });
    // Werte aus dem Repository waren schon in der Seite: gleich einsetzen, noch vor dem ersten Bild
    var ready = document.querySelector("#repo-options[data-ready]");
    if (ready) { ready.dispatchEvent(new CustomEvent("htmx:afterSwap", { bubbles: true, detail: { target: ready, elt: ready } })); }
  });
})();
