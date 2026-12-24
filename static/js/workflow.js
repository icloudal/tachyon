// Workflow: drag steps by the handle or move them with the arrow keys. Without JavaScript the arrow buttons do the
// job
(function () {
  "use strict";
  var list = document.getElementById("wf-edit");
  if (!list) { return; }
  var token = list.querySelector("input[name=csrfmiddlewaretoken]").value, flow = document.querySelector(".wf-flow"), busy = false;
  function rows() { return Array.prototype.slice.call(list.children).filter(function (el) { return el.tagName === "LI"; }); }
  if (rows().length < 2 || list.querySelector(".is-open")) { return; }
  list.querySelectorAll(".wf-grip").forEach(function (g) { g.hidden = false; });

  function number() {
    rows().forEach(function (li, i, all) {
      li.querySelector(".wf-num").textContent = String(i + 1);
      li.querySelector(".wf-up button").disabled = i === 0;
      li.querySelector(".wf-down button").disabled = i === all.length - 1;
    });
  }
  function place(li, before) { list.insertBefore(li, before); number(); }
  // The picture at the top has the same order
  function redraw(from, to) {
    if (!flow || from === to) { return; }
    var node = flow.children[from], rest = Array.prototype.filter.call(flow.children, function (n) { return n !== node; });
    flow.insertBefore(node, rest[to] || null);
    flow.querySelectorAll(".wf-no").forEach(function (n, i) { n.textContent = String(i + 1); });
  }
  function save(li, from, next) {
    var to = rows().indexOf(li), body = new FormData();
    if (to === from) { return; }
    redraw(from, to);
    busy = true;
    body.append("to", String(to + 1));
    fetch(li.getAttribute("data-url"), { method: "POST", credentials: "same-origin", body: body, redirect: "error", headers: { "X-CSRFToken": token, "X-Requested-With": "fetch" } })
      .then(function (r) { if (r.status !== 204) { throw new Error(String(r.status)); } })
      .catch(function () { place(li, next); redraw(to, from); window.alert(list.getAttribute("data-failed")); })
      .then(function () { busy = false; });
  }

  list.addEventListener("pointerdown", function (e) {
    var grip = e.target.closest(".wf-grip"), li = grip && grip.closest("li");
    if (!li || e.button !== 0 || busy || list.querySelector(".is-drag")) { return; }
    e.preventDefault(); grip.focus({ preventScroll: true });
    var from = rows().indexOf(li), next = li.nextElementSibling, y0 = e.clientY;
    var id = e.pointerId;
    li.classList.add("is-drag");
    function move(ev) {
      if (ev.pointerId !== id || (li.nextElementSibling === next && Math.abs(ev.clientY - y0) < 4)) { return; }
      var at = null;
      rows().some(function (other) {
        var r = other.getBoundingClientRect();
        if (other !== li && ev.clientY < r.top + r.height / 2) { at = other; return true; }
        return false;
      });
      if (li.nextElementSibling !== at) { place(li, at); }
      // Long list: scroll along at the edge
      var box = document.querySelector(".content"), h = window.innerHeight, dy = ev.clientY < 90 ? -10 : ev.clientY > h - 60 ? 10 : 0;
      if (dy) { box.scrollTop += dy; window.scrollBy(0, dy); }
    }
    function end(ev) {
      if (ev.pointerId !== undefined && ev.pointerId !== id) { return; }
      window.removeEventListener("pointermove", move); window.removeEventListener("pointerup", end); window.removeEventListener("pointercancel", end); document.removeEventListener("touchmove", still); window.removeEventListener("keydown", esc);
      li.classList.remove("is-drag");
      if (ev.type === "pointerup") { save(li, from, next); } else { place(li, next); }
    }
    function esc(ev) { if (ev.key === "Escape") { ev.preventDefault(); end(ev); } }
    function still(ev) { ev.preventDefault(); }
    // On the window instead of the handle: otherwise the handle loses the pointer when the row is moved
    window.addEventListener("pointermove", move); window.addEventListener("pointerup", end); window.addEventListener("pointercancel", end); document.addEventListener("touchmove", still, { passive: false }); window.addEventListener("keydown", esc);
  });

  function step(li, up) {
    var from = rows().indexOf(li), next = li.nextElementSibling;
    var target = up ? li.previousElementSibling : next;
    if (busy || !target || target.tagName !== "LI") { return; }
    place(li, up ? target : target.nextElementSibling);
    save(li, from, next);
  }
  list.addEventListener("keydown", function (e) {
    var grip = e.target.closest(".wf-grip");
    if (!grip || (e.key !== "ArrowUp" && e.key !== "ArrowDown")) { return; }
    e.preventDefault();
    step(grip.closest("li"), e.key === "ArrowUp");
    grip.focus();
  });
  list.addEventListener("submit", function (e) {
    var form = e.target.closest(".wf-up, .wf-down");
    if (!form) { return; }
    e.preventDefault();
    step(form.closest("li"), form.classList.contains("wf-up"));
    form.querySelector("button").focus();
  });
})();
