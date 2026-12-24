"""Prüft den Kontrast aller Knopfarten (normal und beim Überfahren, im Seiteninhalt und im Bestätigungsdialog,
helles und dunkles Design) gegen WCAG AA (4.5:1). Braucht einen laufenden Server und Playwright.

    TACHYON_URL=http://127.0.0.1:8000 TACHYON_USER=demo TACHYON_PASSWORD=... TACHYON_TOTP_SECRET=... \
        python scripts/check_button_contrast.py

Rückgabewert 1, wenn eine Kombination zu wenig Kontrast hat"""

import os
import sys

import pyotp
from playwright.sync_api import sync_playwright

B = os.environ.get("TACHYON_URL", "http://127.0.0.1:8000")
CLASSES = [
    "",
    "btn-primary",
    "btn-danger",
    "btn-danger-solid",
    "btn-outline-acc",
    "btn-outline-danger",
    "btn-ghost",
    "btn-small",
    "btn-icon",
]
JS = """(cls) => {
  function rgb(s) { return s.match(/[\\d.]+/g).map(Number); }
  function lum(c) {
    const a = c.slice(0, 3).map((v) => {
      v /= 255;
      return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);
    });
    return 0.2126 * a[0] + 0.7152 * a[1] + 0.0722 * a[2];
  }
  function bgOf(el) {
    while (el) {
      const c = rgb(getComputedStyle(el).backgroundColor);
      if (c.length < 4 || c[3] > 0.5) return c;
      el = el.parentElement;
    }
    return [255, 255, 255];
  }
  const b = document.getElementById("probe");
  const L1 = lum(rgb(getComputedStyle(b).color)), L2 = lum(bgOf(b));
  return Math.round(((Math.max(L1, L2) + 0.05) / (Math.min(L1, L2) + 0.05)) * 10) / 10;
}"""
PROBE = """([cls, where]) => {
  document.getElementById("probe")?.remove();
  const btn = document.createElement("button");
  btn.id = "probe";
  btn.className = ("btn " + cls).trim();
  btn.textContent = "Bestätigen";
  if (where === "dialog") {
    const d = document.getElementById("confirm-dialog");
    if (!d.open) d.showModal();
    d.querySelector(".actions").appendChild(btn);
  } else {
    document.querySelector("main").prepend(btn);
  }
}"""
with sync_playwright() as p:
    b = p.chromium.launch(executable_path=os.environ.get("CHROME") or None)
    pg = b.new_context(viewport={"width": 1200, "height": 800}).new_page()
    pg.goto(B + "/anmelden")
    pg.fill("#id_username", os.environ["TACHYON_USER"])
    pg.fill("#id_password", os.environ["TACHYON_PASSWORD"])
    pg.click(".auth-submit")
    pg.wait_for_load_state("networkidle")
    if pg.locator("[data-way=app]").is_visible():
        pg.click("[data-way=app]")
    pg.locator("input[name=code]").fill(pyotp.TOTP(os.environ["TACHYON_TOTP_SECRET"]).now())
    pg.wait_for_url(lambda u: "anmelden" not in u, timeout=15000)
    bad = []
    for theme in ["light", "dark"]:
        pg.evaluate(f"document.documentElement.setAttribute('data-theme','{theme}')")
        for where in ["main", "dialog"]:
            for cls in CLASSES:
                pg.evaluate(PROBE, [cls, where])
                normal = pg.evaluate(JS, cls)
                pg.hover("#probe")
                pg.wait_for_timeout(250)
                hover = pg.evaluate(JS, cls)
                pg.mouse.move(0, 0)
                flag = "" if min(normal, hover) >= 4.5 else "  <-- zu wenig Kontrast"
                if flag:
                    bad.append((theme, where, cls, normal, hover))
                print(f"{theme:5} {where:6} {cls or 'btn':20} normal {normal:5} hover {hover:5}{flag}")
            pg.evaluate(
                "document.getElementById('confirm-dialog').open && document.getElementById('confirm-dialog').close()"
            )
    b.close()
print("Zu wenig Kontrast:", bad or "keine")
sys.exit(1 if bad else 0)
