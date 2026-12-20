// Tachyon: Navigation ein-/ausblenden (Strg+B) und Live-Ausgabe der Läufe (Mitlaufen, Filter, Suche)
(function () {
  "use strict";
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
  function toggleNav() { var c = !document.body.classList.contains("nav-collapsed"); apply(c); write(c); }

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
      "plugin": ["id_source", "id_credential", "id_content"]
    };
    var all = ["id_content", "id_fmt", "id_repository", "id_path", "id_source", "id_credential"];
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
    tasksRow = tasksRow && (tasksRow.closest("form > div") || tasksRow.parentElement);
    if (loader && tasksRow) { tasksRow.insertAdjacentElement("afterend", loader); }
    function update() {
      Object.keys(groups).forEach(function (k) {
        groups[k].forEach(function (id) {
          var el = document.getElementById(id);
          var row = el && (el.id === "role-loader" ? el : (el.closest("form > div") || el.parentElement));
          if (row) { row.hidden = kind.value !== k; }
        });
      });
    }
    kind.addEventListener("change", update);
    update();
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
    function toBottom() { if (follow && follow.checked) { log.scrollTop = log.scrollHeight; } }
    function filter() {
      var q = search ? search.value.trim().toLowerCase() : "";
      var rows = log.querySelectorAll(".ln");
      for (var i = 0; i < rows.length; i++) {
        rows[i].classList.toggle("hidden", q !== "" && rows[i].textContent.toLowerCase().indexOf(q) === -1);
      }
    }
    log.addEventListener("scroll", function () {
      var atBottom = log.scrollHeight - log.scrollTop - log.clientHeight < 30;
      if (!atBottom && !userScrolled && follow) { userScrolled = true; follow.checked = false; }
      if (atBottom) { userScrolled = false; }
    });
    if (follow) { follow.addEventListener("change", function () { userScrolled = false; toBottom(); }); }
    if (important) { important.addEventListener("change", function () { log.classList.toggle("important", important.checked); }); }
    if (search) { search.addEventListener("input", filter); }
    document.body.addEventListener("htmx:afterSwap", function (e) { if (e.detail.target === log) { filter(); toBottom(); } });
    toBottom();
    startLive(log, function () { filter(); toBottom(); });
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
    ok.textContent = src.getAttribute("data-confirm-ok") || verb || t("confirm", "Bestätigen");
    ok.className = "btn " + (src.getAttribute("data-confirm-tone") === "primary" ? "btn-primary" : "btn-danger-solid");
    var submitter = e.submitter || undefined;
    dlg.returnValue = "";
    dlg.addEventListener("close", function onClose() {
      dlg.removeEventListener("close", onClose);
      if (dlg.returnValue === "ok") { form.dataset.confirmed = "1"; form.requestSubmit(submitter); }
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
    if (err && err.name === "SecurityError") { return t("wa-origin", "Adresse passt nicht zur Konfiguration (TACHYON_WEBAUTHN_ORIGINS)"); }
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
      function show(text, isError) {
        if (!status) { return; }
        status.textContent = text;
        status.classList.toggle("err", !!isError);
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
          show(t("checking", "Prüfe …"));
          return post(el.dataset.submit, token, body);
        }).then(function (data) {
          window.location.assign(data.redirect);
        }).catch(function (err) {
          button.disabled = false;
          show(keyError(err), true);
        });
      }
      if (el.tagName === "FORM") { el.addEventListener("submit", start); } else { el.addEventListener("click", start); }
    });
  }


  // Auswahlfelder: eigene Liste nach WAI-ARIA «Select-only Combobox», in allen Browsern gleich.
  // Das echte <select> bleibt im Formular (Absenden, Pflichtfeld, change-Ereignisse), nur unsichtbar
  var ddCount = 0;
  function setupSelects() {
    document.querySelectorAll("form select:not([multiple]):not([data-native])").forEach(function (sel) {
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
        search.placeholder = "Suchen";
        search.setAttribute("aria-label", "Liste durchsuchen");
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
        var below = window.innerHeight - btn.getBoundingClientRect().bottom;
        wrap.classList.toggle("dd-up", below < 260 && btn.getBoundingClientRect().top > below);
        if (search) { search.value = ""; filter(""); search.focus(); }
        setActive(sel.selectedIndex >= 0 ? sel.selectedIndex : 0);
      }
      function close(refocus) {
        if (pop.hidden) { return; }
        pop.hidden = true;
        wrap.classList.remove("dd-open", "dd-up");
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
      sel.addEventListener("invalid", function () { wrap.classList.add("dd-invalid"); btn.focus(); });
      sel.addEventListener("change", function () { wrap.classList.remove("dd-invalid"); });
      build();
      sync();
    });
  }

  // Navigation als Akkordeon: offen ist nur die Gruppe der aktuellen Seite; öffnet man eine andere Gruppe,
  // schliessen sich die übrigen. So passt die Navigation ohne Scrollen auf den Bildschirm
  (function () {
    var secs = Array.prototype.slice.call(document.querySelectorAll(".nav-sec"));
    function set(sec, closed) {
      sec.classList.toggle("closed", closed);
      sec.querySelector("button.nav-group").setAttribute("aria-expanded", closed ? "false" : "true");
    }
    var current = secs.filter(function (sec) { return sec.querySelector('[aria-current="page"]'); })[0];
    secs.forEach(function (sec) {
      set(sec, sec !== current && sec.getAttribute("data-sec") !== "start");
      sec.querySelector("button.nav-group").addEventListener("click", function () {
        var open = sec.classList.contains("closed");
        secs.forEach(function (other) { if (other !== sec && other.getAttribute("data-sec") !== "start") { set(other, true); } });
        set(sec, !open);
      });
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
      tip.textContent = a.getAttribute("data-label") || "";
      tip.style.left = (r.right + 10) + "px";
      tip.style.top = (r.top + r.height / 2) + "px";
      tip.hidden = false;
    }
    function hide() { if (tip) { tip.hidden = true; } }
    nav.addEventListener("mouseover", function (e) { var a = e.target.closest("a[data-label]"); if (a) { show(a); } });
    nav.addEventListener("mouseout", function (e) { if (!nav.contains(e.relatedTarget)) { hide(); } else if (!e.relatedTarget.closest("a[data-label]")) { hide(); } });
    nav.addEventListener("focusin", function (e) { var a = e.target.closest("a[data-label]"); if (a) { show(a); } });
    nav.addEventListener("focusout", hide);
    nav.addEventListener("scroll", hide, { passive: true });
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

  document.addEventListener("DOMContentLoaded", function () {
    try { window.localStorage.removeItem("tachyon.nav.collapsed"); } catch (e) { /* alter Speicherort */ }
    var btn = document.getElementById("nav-toggle");
    if (btn) { btn.addEventListener("click", toggleNav); }
    document.addEventListener("keydown", function (e) {
      if ((e.ctrlKey || e.metaKey) && (e.key === "b" || e.key === "B")) { e.preventDefault(); toggleNav(); }
    });
    setupLog();
    setupCodes();
    setupInventoryKind();
    setupTemplateKind();
    setupChannelKind();
    setupStoreKind();
    setupCredentialKind();
    setupSelects();
    setupSecurityKeys();
    setupYamlCheck();
    // Sprache: Auswahl sendet sofort, der Knopf ist nur ohne JavaScript nötig
    document.querySelectorAll("select[data-autosubmit]").forEach(function (sel) {
      var b = sel.form && sel.form.querySelector(".js-hide");
      if (b) { b.hidden = true; }
      sel.addEventListener("change", function () { sel.form.submit(); });
    });
  });
})();
