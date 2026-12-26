/* Sign-in page: draws the background and handles the fields. Signing in also works without this script. Background:
   three abstract racks on a grid of 44 px, eight lines per side run around the window. Input sends a light pulse
   through a line, an error briefly colors all LEDs, success lights up everything */
(function () {
  "use strict";
  var NS = "http://www.w3.org/2000/svg";
  var calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var UNIT = 44, WIRES = 8, PITCH = 12, WIDTH = 8;
  var LED = { ok: "var(--ok)", work: "var(--work)", warn: "var(--warn)", off: "var(--off)" };
  // Colors are in login.css, so that light and dark change without drawing again. BACK: the racks next to it
  function shades(prefix) { return ["face", "part", "hole", "light", "line", "grip"].reduce(function (all, k) { all[k] = "var(--" + prefix + k + ")"; return all; }, {}); }
  var FRONT = shades(""), BACK = shades("b-");
  var COLORS = [1, 2, 3, 4, 5, 6, 2, 3].map(function (n) { return "var(--w" + n + ")"; });
  var UNITS = ["bays", "patch", "disk", "bays", "vent", "load", "bays", "disk", "patch", "bays", "load", "vent", "disk", "bays"];
  var art, wires = [], leds = [], edge = null, size = "", next = 0, started = false;

  // Randomness with a fixed seed: the picture looks the same every time it loads
  function noise(a, b) { var v = Math.sin(a * 127.1 + (b || 0) * 311.7 + 7.3) * 43758.5453; return v - Math.floor(v); }
  function n1(v) { return +v.toFixed(1); }
  function rect(x, y, w, h, fill, more) {
    return '<rect x="' + n1(x) + '" y="' + n1(y) + '" width="' + n1(Math.max(0, w)) + '" height="' + n1(Math.max(0, h)) + '" fill="' + fill + '" ' + (more || "") + "/>";
  }
  function led(x, y, color, s) { return rect(x - s / 2, y - s / 2, s, s, color, 'rx="1" class="led"'); }
  function state(a, b) { var v = noise(a, b); return v < 0.1 ? LED.off : v < 0.15 ? LED.warn : v < 0.55 ? LED.work : LED.ok; }
  function repeat(count, draw) { var out = ""; for (var i = 0; i < count; i++) { out += draw(i); } return out; }

  // A rack unit: area with a light edge, only rectangles inside
  var DRAW = {
    bays: function (x, y, w, h, n, c) {
      var count = Math.max(3, Math.round(w / 132)), step = w / count, mid = y + h / 2;
      return repeat(count, function (i) {
        var X = x + i * step, W = step - 6;
        return rect(X, y + 7, W, h - 14, c.part) + rect(X, y + 7, W, 1, c.light) + led(X + 12, mid, state(n, i), 4) +
          repeat(Math.floor((W - 54) / 5), function (q) { return rect(X + 24 + q * 5, mid - 5, 2, 10, c.line); }) +
          rect(X + W - 18, mid - 7, 10, 14, c.face) + rect(X + W - 18, mid - 7, 10, 1.5, c.grip);
      });
    },
    patch: function (x, y, w, h, n, c) {
      var count = Math.floor((w - 6) / 21), mid = y + h / 2;
      return repeat(count, function (i) {
        var X = x + i * 21 + (i >= count / 2 ? 6 : 0);
        return rect(X, mid - 3, 14, 11, c.hole, 'stroke="' + c.line + '"') + led(X + 4, mid - 9, state(n, i), 3) + led(X + 10, mid - 9, noise(n, i + 50) > 0.4 ? LED.work : LED.off, 3);
      });
    },
    vent: function (x, y, w, h, n, c) {
      return repeat(Math.floor(w / 9), function (q) { return rect(x + q * 9, y + 10, 3, h - 20, c.hole); }) +
        rect(x + w * 0.38, y + 8, w * 0.24, h - 16, c.face) + rect(x + w * 0.38 + 12, y + h / 2 - 1, w * 0.24 - 24, 2, c.line);
    },
    disk: function (x, y, w, h, n, c) {
      var count = Math.max(4, Math.round(w / 88)), step = w / count, row = (h - 14) / 2;
      return repeat(2 * count, function (k) {
        var r = Math.floor(k / count), i = k % count, X = x + i * step, Y = y + 7 + r * row, mid = Y + row / 2 - 2;
        return rect(X, Y, step - 5, row - 4, c.part) + rect(X, Y, step - 5, 1, c.light) + led(X + 10, mid, state(n * 3 + r, i), 4) +
          rect(X + 20, mid - 1, step - 44, 2, c.line) + rect(X + 20, mid + 3, (step - 44) * 0.6, 2, c.line) + rect(X + step - 15, Y + 5, 4, row - 14, c.grip);
      });
    },
    load: function (x, y, w, h, n, c) {
      var bars = Math.floor(w * 0.34 / 7) - 2, mid = y + h / 2;
      return rect(x, y + 7, w * 0.34, h - 14, c.hole) + repeat(bars, function (q) {
        var v = (0.25 + 0.7 * Math.abs(Math.sin(q * 0.33 + n))) * (h - 24);
        return rect(x + 8 + q * 7, y + h - 12 - v, 4, v, q > bars - 4 ? "var(--load)" : c.grip);
      }) + repeat(Math.max(2, Math.floor(w * 0.6 / 70)), function (i) {
        var X = x + w * 0.4 + i * 70;
        return led(X, mid, state(n, i), 4) + rect(X + 10, mid - 3, 40, 2, c.line) + rect(X + 10, mid + 1, 24, 2, c.line);
      });
    }
  };
  // Units on top of each other, from y upwards (dir -1) or downwards (dir 1)
  function stack(x, w, y, dir, end, n, c) {
    var out = "";
    while (dir > 0 ? y < end : y > end) {
      var kind = UNITS[n++ % UNITS.length], h = (kind === "disk" ? 2 : 1) * UNIT - 5, top = dir > 0 ? y : y - h, mid = top + h / 2;
      out += rect(x, top, w, h, c.face) + rect(x, top, w, 1, c.light) + rect(x + 7, mid - 5, 2, 10, c.line) + rect(x + w - 9, mid - 5, 2, 10, c.line) +
        DRAW[kind](x + 18, top, w - 36, h, n, c);
      y += dir * (h + 5);
    }
    return out;
  }

  function wide(W, H, box) {
    var cx = box.x + box.w / 2, cy = box.y + box.h / 2, frame = 22, w = box.w + 2 * frame, x = cx - w / 2, block = 138;
    var top = box.y - frame - block, bottom = box.y + box.h + frame, gap = 60 + WIRES * PITCH, near = x - gap - 14;
    var side = Math.max(320, Math.min(720, near + 40)), out = "", lines = "", plugs = "", straps = "";
    // Neighboring racks, darker
    [[near - side, 3], [W - near, 10]].forEach(function (s) { out += stack(s[0], side, cy, -1, -100, s[1], BACK) + stack(s[0], side, cy + 5, 1, H + 100, s[1] + 5, BACK); });
    // Rails with holes and height units
    [x - 24, x + w + 8].forEach(function (X) {
      out += rect(X, 0, 16, H, "var(--rail)") + rect(X, 0, 1, H, "var(--rail-line)") + rect(X + 15, 0, 1, H, "var(--rail-line)");
      for (var y = ((top % UNIT) + UNIT) % UNIT - UNIT, u = 42; y < H; y += UNIT, u--) {
        out += rect(X + 5, y + 6, 6, 6, "var(--slot)") + rect(X + 5, y + 32, 6, 6, "var(--slot)") + '<text x="' + n1(X + 8) + '" y="' + n1(y + 25) + '">' + u + "</text>";
      }
    });
    out += stack(x, w, top - 6, -1, -100, 1, FRONT) + stack(x, w, bottom + block + 6, 1, H + 100, 6, FRONT);
    // Panels above and below the window
    var first = 34, step = 25, reach = first + WIRES * step + 34, vent = w - 2 * reach;
    [[top, 6], [bottom, block - 40]].forEach(function (b) {
      out += rect(x, b[0], w, block, "var(--b-part)") + rect(x, b[0], w, 1, "var(--light)");
      [x + first - 7, x + w - first - WIRES * step - 1].forEach(function (X) { out += rect(X, b[0] + b[1], WIRES * step + 8, 34, "var(--hole)", 'stroke="var(--rail-line)"'); });
      out += repeat(vent > 60 ? Math.floor(vent / 10) : 0, function (q) { return rect(x + reach + q * 10, b[0] + 18, 3, block - 36, "var(--hole)"); });
    });
    // Frame around the window
    out += rect(x, box.y - frame, w, box.h + 2 * frame, "var(--frame)") + rect(x, box.y - frame, w, 1, "var(--line)") + rect(x, bottom - 1, w, 1, "var(--slot)");
    [x + 11, x + w - 11].forEach(function (X) {
      [box.y - 11, box.y + box.h + 11].forEach(function (Y) { out += '<circle cx="' + n1(X) + '" cy="' + n1(Y) + '" r="4" fill="var(--hole)" stroke="var(--line)"/><path d="M' + n1(X - 2) + " " + n1(Y) + 'h4" stroke="var(--screw)"/>'; });
    });
    out += rect(box.x - 5, box.y - 5, box.w + 10, box.h + 10, "var(--slot)");
    // Lines: concentric arcs around one point, so none crosses another. Mirrored at the bottom
    var inner = 20, bend = top + 48 + inner + (WIRES - 1) * PITCH, port = top + 23;
    [0, 1].forEach(function (mirror) {
      function X(v) { return n1(mirror ? 2 * cx - v : v); }
      function Y(v) { return n1(2 * cy - v); }
      for (var i = 0; i < WIRES; i++) {
        var r = inner + (WIRES - 1 - i) * PITCH, lane = bend - r, outer = x - 32 - r, turn = outer + r, p = x + first + i * step + step / 2 - 4, sweep = mirror ? 1 : 0;
        var arc = "A" + r + " " + r + " 0 0 " + sweep + " ", color = COLORS[(i + mirror * 3) % WIRES];
        var d = "M" + X(p) + " " + n1(port) + "V" + n1(lane - 7) + "Q" + X(p) + " " + n1(lane) + " " + X(p - 7) + " " + n1(lane) + "H" + X(turn) + arc + X(outer) + " " + n1(bend) +
          "V" + Y(bend) + arc + X(turn) + " " + Y(lane) + "H" + X(p - 7) + "Q" + X(p) + " " + Y(lane) + " " + X(p) + " " + Y(lane - 7) + "V" + Y(port);
        lines += [["var(--w-gap)", WIDTH + 4, 1], [color, WIDTH, 1], ["#fff", 1.5, 0.2]].map(function (s) { return '<path d="' + d + '" stroke="' + s[0] + '" stroke-width="' + s[1] + '" stroke-opacity="' + s[2] + '" pathLength="1"/>'; }).join("");
        wires.push({ d: d, side: mirror, i: i });
        [[port, 1], [2 * cy - port, -1]].forEach(function (e) {
          var px = X(p), y = e[0], s = e[1];
          plugs += rect(px - 8, y - 10, 16, 20, "var(--slot)", 'stroke="var(--line)"') + rect(px - 6, s > 0 ? y - 8 : y - 7, 12, 15, color) + rect(px - 6, s > 0 ? y - 8 : y + 4, 12, 3, "#fff", 'opacity=".28"') +
            rect(px - 4.5, y + s * 11 - 2, 9, 4, color) + rect(px - 6, y + s * 11 - (s > 0 ? 3.5 : -2.5), 12, 1, "var(--w-gap)");
        });
      }
      // Straps around the bundles
      var bw = (WIRES - 1) * PITCH + WIDTH + 10, left = x - 32 - inner - (WIRES - 1) * PITCH - WIDTH / 2 - 5, L = mirror ? 2 * cx - left - bw : left;
      [0.2, 0.5, 0.8].forEach(function (k, j) {
        var y = bend + 2 * (cy - bend) * k - 7;
        straps += rect(L - 2, y - 2, bw + 4, 18, "var(--ground)") + rect(L, y, bw, 14, "var(--part)") + rect(L, y, bw, 1, "var(--grip)") + rect(L + bw / 2 - 9, y + 3, 18, 8, "var(--hole)") +
          '<text class="tag" x="' + n1(L + bw / 2) + '" y="' + n1(y + 10) + '">' + (mirror ? "B" : "A") + (j + 1) + "</text>";
      });
    });
    return out + '<g fill="none" class="wires">' + lines + '</g><g class="run"></g>' + plugs + straps;
  }

  function paint() {
    var auth = document.getElementById("auth"), zoom = parseFloat(window.getComputedStyle(document.documentElement).zoom) || 1;
    var a = auth.getBoundingClientRect(), b = document.querySelector(".auth-window").getBoundingClientRect(), W = auth.clientWidth, H = auth.clientHeight;
    var box = { x: (b.left - a.left) / zoom, y: (b.top - a.top) / zoom, w: b.width / zoom, h: b.height / zoom }, now = [W, H, Math.round(box.y), Math.round(box.h)].join();
    if (now === size) { return; }
    size = now; wires = [];
    var body = W < 900 ? stack(14, W - 28, box.y - 12, -1, -90, 2, FRONT) + stack(14, W - 28, box.y + box.h + 12, 1, H + 90, 5, FRONT) + '<g class="run"></g>' : wide(W, H, box);
    var x = box.x - 3, y = box.y - 3, x2 = box.x + box.w + 3, y2 = box.y + box.h + 3, half = W / 2;
    art.setAttribute("viewBox", "0 0 " + W + " " + H);
    art.innerHTML = body + '<path class="edge" pathLength="1" d="M' + n1(half) + " " + n1(y) + "H" + n1(x2) + "V" + n1(y2) + "H" + n1(x) + "V" + n1(y) + 'Z" fill="none" stroke="var(--glow)" stroke-width="2" stroke-dasharray="1" stroke-dashoffset="1"/>';
    edge = art.querySelector(".edge");
    leds = Array.prototype.map.call(art.querySelectorAll(".led"), function (el) { return { el: el, color: el.getAttribute("fill"), far: Math.abs(+el.getAttribute("y") - box.y - box.h / 2) }; });
    wires.forEach(function (w) { var p = document.createElementNS(NS, "path"); p.setAttribute("d", w.d); w.length = p.getTotalLength(); });
    if (!started && !calm && document.querySelector("#auth-password:not(:has(.auth-alert))")) { build(); }
    started = true;
  }
  function run(d, color, width, opacity) {
    var p = document.createElementNS(NS, "path"), at = { d: d, stroke: color, "stroke-width": width, "stroke-opacity": opacity };
    Object.keys(at).forEach(function (k) { p.setAttribute(k, at[k]); });
    art.querySelector(".run").appendChild(p);
    return p;
  }
  // On the first load the lines grow from the middle, then the LEDs turn on
  function build() {
    art.querySelectorAll(".wires path").forEach(function (p, i) {
      p.animate([{ strokeDasharray: "0 1", strokeDashoffset: "-.5" }, { strokeDasharray: "1 0", strokeDashoffset: "0" }],
        { duration: 950, delay: 60 + Math.floor(i / 3) * 32, easing: "cubic-bezier(.6,0,.15,1)", fill: "backwards" });
    });
    leds.forEach(function (l) { l.el.animate([{ fill: LED.off }, { fill: LED.off, offset: 0.8 }, { fill: l.color }], { duration: 500 + l.far * 2.2 }); });
  }
  function pulse(wire, time) {
    if (!wire || calm) { return; }
    [[70, 0.25], [38, 0.5], [12, 1]].forEach(function (s) {
      var p = run(wire.d, "var(--beam)", 4, s[1]);
      p.setAttribute("stroke-dasharray", s[0] + " " + (wire.length + 200));
      p.animate([{ strokeDashoffset: s[0] }, { strokeDashoffset: s[0] - wire.length - 70 }], { duration: time || 1100, easing: "cubic-bezier(.4,.1,.5,.95)" }).onfinish = function () { p.remove(); };
    });
  }
  function typed(side) {
    var own = wires.filter(function (w) { return w.side === side; }), lit = leds.filter(function (l) { return l.far < 330 && l.color !== LED.off; });
    if (calm) { return; }
    if (own.length) { next += 3; pulse(own[next % own.length]); }
    if (lit.length) { var l = lit[Math.floor(Math.random() * lit.length)]; l.el.animate([{ fill: "var(--lit-led)" }, { fill: l.color }], 350); }
  }
  function fail() {
    if (calm) { return; }
    leds.forEach(function (l) { l.el.animate([{ fill: l.color }, { fill: "var(--alarm)", offset: 0.25 }, { fill: "var(--alarm)", offset: 0.7 }, { fill: l.color }], { duration: 1200, delay: l.far * 0.7 }); });
    edge.animate([{ strokeDashoffset: 0, stroke: "var(--alarm)", opacity: 1 }, { strokeDashoffset: 0, stroke: "var(--alarm)", opacity: 0 }], 1300);
  }
  function win() {
    if (calm) { return; }
    edge.animate([{ strokeDashoffset: 1 }, { strokeDashoffset: 0 }], { duration: 800, easing: "cubic-bezier(.6,0,.2,1)", fill: "forwards" });
    wires.forEach(function (w) {
      var p = run(w.d, "var(--lit)", 4, 1);
      p.setAttribute("pathLength", "1");
      p.animate([{ strokeDasharray: "0 1", strokeDashoffset: "-.5" }, { strokeDasharray: "1 0", strokeDashoffset: "0" }], { duration: 850, delay: w.i * 40, easing: "cubic-bezier(.5,0,.2,1)", fill: "both" });
    });
    leds.forEach(function (l) { l.el.animate([{ fill: l.color }, { fill: "var(--lit-led)", offset: 0.4 }, { fill: LED.ok }], { duration: 600, delay: 250 + l.far * 0.9, fill: "forwards" }); });
  }

  // Two lines from the middle of the left side around the button to the middle of the right side, see .auth-trace
  function trace(button) {
    var svg = document.createElementNS(NS, "svg");
    svg.setAttribute("class", "auth-trace"); svg.setAttribute("aria-hidden", "true");
    button.appendChild(svg);
    new ResizeObserver(function () {
      var w = button.offsetWidth, h = button.offsetHeight, start = "M1 " + h / 2 + "V";
      if (!w) { return; }
      svg.setAttribute("viewBox", "0 0 " + w + " " + h);
      svg.innerHTML = [[1, 4], [h - 1, h - 4]].map(function (y) {
        var d = 'pathLength="100" d="' + start + y[1] + "Q1 " + y[0] + " 4 " + y[0] + "H" + (w - 4) + "Q" + (w - 1) + " " + y[0] + " " + (w - 1) + " " + y[1] + "V" + h / 2 + '"/>';
        return '<path class="line" ' + d + '<path class="beam" ' + d;
      }).join("");
    }).observe(button);
  }
  function wrong(form) {
    fail(); form.classList.add("is-wrong");
    window.setTimeout(function () { form.classList.remove("is-wrong"); }, 1300);
  }

  function setupPassword(form) {
    var user = document.getElementById("id_username"), pass = document.getElementById("id_password"), eye = document.getElementById("auth-eye"), caps = document.getElementById("auth-caps");
    eye.hidden = false;
    eye.addEventListener("click", function () {
      var show = pass.type === "password";
      pass.type = show ? "text" : "password";
      eye.setAttribute("aria-pressed", show ? "true" : "false");
    });
    ["keydown", "keyup"].forEach(function (k) {
      pass.addEventListener(k, function (e) { if (e.getModifierState) { caps.textContent = e.getModifierState("CapsLock") ? caps.getAttribute("data-text") : ""; } });
    });
    user.addEventListener("input", function () { typed(0); });
    pass.addEventListener("input", function () { typed(1); });
    form.addEventListener("submit", function () {
      pass.type = "password";
      form.classList.add("is-busy");
      wires.forEach(function (w, i) { if (w.i % 2) { window.setTimeout(function () { pulse(w); }, i * 40); } });
    });
    window.addEventListener("pageshow", function (e) { if (e.persisted) { form.classList.remove("is-busy"); } });
    if (form.querySelector(".auth-alert")) { wrong(form); }
  }

  function setupCode(form) {
    var input = document.getElementById("id_code"), box = input.parentNode, label = form.querySelector("label[for=id_code]"), left = document.getElementById("auth-left"), error = document.getElementById("auth-error");
    var tabs = form.querySelector(".auth-tabs"), buttons = Array.prototype.slice.call(tabs.querySelectorAll("button")), cells = [], way = "";
    for (var i = 0; i < 6; i++) {
      if (i === 3) { box.appendChild(document.createElement("i")); }
      cells.push(box.appendChild(document.createElement("span")));
    }
    box.querySelectorAll("i, span").forEach(function (el) { el.setAttribute("aria-hidden", "true"); el.hidden = true; });
    function cellsUpdate() {
      if (way !== "app") { return; }
      var v = input.value = input.value.replace(/\D/g, "").slice(0, 6), on = document.activeElement === input;
      cells.forEach(function (c, k) { c.textContent = v[k] || ""; c.className = (v[k] ? "is-full " : "") + (on && k === v.length ? "is-next" : ""); });
    }
    function say(text) {
      error.hidden = !text; error.querySelector("span").textContent = text || "";
      if (left) { left.hidden = !!text || way !== "app"; }  // the message takes the place of the remaining time
    }
    function choose(name, focus) {
      way = name;
      buttons.forEach(function (b) { b.setAttribute("aria-pressed", b.getAttribute("data-way") === name ? "true" : "false"); });
      form.querySelectorAll("[data-panel]").forEach(function (p) { p.hidden = (p.getAttribute("data-panel") === "key") !== (name === "key"); });
      var app = name === "app";
      box.classList.toggle("is-cells", app);
      box.querySelectorAll("i, span").forEach(function (el) { el.hidden = !app; });
      if (left) { left.hidden = !app; }
      label.textContent = label.getAttribute(app ? "data-app" : "data-recovery");
      input.placeholder = app ? "" : "XXXXX-XXXXX";
      input.inputMode = app ? "numeric" : "text";
      if (focus) { input.value = ""; say(""); if (name !== "key") { input.focus({ preventScroll: true }); } }
      cellsUpdate();
    }
    function send() {
      if (form.matches(".is-busy, .is-done")) { return; }
      form.classList.remove("is-wrong"); form.classList.add("is-busy"); say("");
      window.fetch(window.location.href, { method: "POST", body: new FormData(form), headers: { Accept: "application/json" }, credentials: "same-origin" }).then(function (r) { return r.json(); }).then(function (r) {
        if (r.redirect) { form.classList.replace("is-busy", "is-done"); win(); window.setTimeout(function () { window.location.assign(r.redirect); }, calm ? 0 : 1150); return; }
        form.classList.remove("is-busy"); say(r.error); wrong(form);
        input.value = ""; input.focus({ preventScroll: true }); cellsUpdate();
      }).catch(function () { form.submit(); });  // Answer not readable: submit in the normal way
    }
    tabs.hidden = false;
    buttons.forEach(function (b) { b.addEventListener("click", function () { choose(b.getAttribute("data-way"), true); }); });
    ["focus", "blur"].forEach(function (k) { input.addEventListener(k, cellsUpdate); });
    input.addEventListener("input", function () { say(""); cellsUpdate(); typed(next % 2); if (way === "app" && input.value.length === 6) { send(); } });
    form.addEventListener("submit", function (e) { e.preventDefault(); if (input.value) { send(); } else { input.focus(); } });
    if (left) {
      var tick = function () { var s = 30 - Math.floor(Date.now() / 1000) % 30; left.style.setProperty("--left", (s - 1) / 29); left.querySelector("span").textContent = left.getAttribute("data-text").replace("{n}", s); };
      tick(); window.setInterval(tick, 1000);
    }
    var key = form.querySelector(".auth-key");
    if (key) { new MutationObserver(function () { var s = key.getAttribute("data-state"); if (s === "ok") { form.classList.add("is-done"); win(); } else if (s === "error") { wrong(form); } }).observe(key, { attributes: true, attributeFilter: ["data-state"] }); }
    choose(buttons[0].getAttribute("data-way"));
    if (!error.hidden) { choose(left ? "app" : "recovery"); if (left) { left.hidden = true; } wrong(form); }
  }

  document.addEventListener("DOMContentLoaded", function () {
    art = document.getElementById("auth-art");
    paint();
    new ResizeObserver(paint).observe(document.getElementById("auth"));
    var password = document.getElementById("auth-password"), code = document.getElementById("auth-code");
    document.querySelectorAll(".auth-submit").forEach(trace);
    if (password) { setupPassword(password); }
    if (code) { setupCode(code); }
    if (calm) { return; }
    // When idle, a slow pulse now and then
    window.setInterval(function () {
      if (document.hidden) { return; }
      pulse(wires[Math.floor(Math.random() * wires.length)], 2600);
      var l = leds[Math.floor(Math.random() * leds.length)];
      if (l && l.color !== LED.off) { l.el.animate([{ fill: l.color }, { fill: LED.off }, { fill: l.color }], 420); }
    }, 1700);
  });
})();
