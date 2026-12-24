"""Prüft die Seiten der App in vier Fenstergrössen (auch Handy) auf abgeschnittene Hinweise und Texte ohne «…», auf
unnötiges Scrollen und auf Spaltentitel, die nicht über ihrem Inhalt stehen.
Braucht einen laufenden Server mit Daten und Playwright.

    TACHYON_URL=http://127.0.0.1:8000 TACHYON_USER=demo TACHYON_PASSWORD=... TACHYON_TOTP_SECRET=... \
        TACHYON_PROJECT=infrastructure python scripts/check_ui_clipping.py

Rückgabewert 1, wenn etwas gefunden wurde"""

import json
import os
import sys
from pathlib import Path

import pyotp
from playwright.sync_api import sync_playwright

B = os.environ.get("TACHYON_URL", "http://127.0.0.1:8000")
P = "/projekte/" + os.environ.get("TACHYON_PROJECT", "infrastructure")
PAGES = [
    "/",
    "/dashboards/standard",
    "/dashboards/neu",
    "/dashboards/neu?vorlage=errors",
    "/dashboards/jobs",
    P + "/vorlagen/",
    P + "/vorlagen/neu",
    P + "/laeufe/",
    P + "/laeufe/?tq=a",
    P + "/alarme/neu",
    P + "/inventare/",
    P + "/zugangsdaten/",
    P + "/repositories/",
    P + "/repositories/1/inhalt",
    "/hilfe",
    "/verwaltung/einstellungen/",
    P + "/zeitplaene/",
    P + "/zeitplaene/neu",
    P + "/zeitplaene/woche",
    P + "/zeitplaene/monat",
    P + "/zeitplaene/fenster/neu",
    P + "/",
    P + "/drift/",
    P + "/workflows/",
    P + "/workflows/neu",
    P + "/webhooks/",
    P + "/webhooks/neu",
    P + "/benachrichtigungen/",
    P + "/benachrichtigungen/neu",
    P + "/kanban/",
    P + "/kanban/neu",
    P + "/bearbeiten",
    P + "/environments/",
    P + "/environments/neu",
    P + "/inventare/1/",
    P + "/inventare/neu",
    P + "/zugangsdaten/neu",
    P + "/repositories/neu",
    P + "/ad-hoc/",
    P + "/pruefprotokoll/",
    "/projekte/",
    "/projekte/neu",
    P + "/mitglieder",
    P + "/updates/",
    "/suche?q=web",
    "/konto/sicherheit/",
    "/konto/api-tokens/",
    "/verwaltung/benutzer/",
    "/verwaltung/benutzer/neu",
    "/verwaltung/teams/",
    "/verwaltung/backups/",
    "/verwaltung/backups/ziele/neu",
    "/verwaltung/komponenten/",
    "/verwaltung/secret-stores/",
    "/verwaltung/credential-typen/",
    "/verwaltung/runner-profile/",
    P + "/hosts/",
]
JS = (Path(__file__).with_suffix(".js")).read_text(encoding="utf-8").split("\n", 1)[1]
ALIGN = Path(__file__).with_name("check_ui_alignment.js").read_text(encoding="utf-8").split("\n", 1)[1]
# Hinweise ausrichten lassen (wie beim Überfahren), Übergänge abwarten, dann messen
HOVER = (
    "() => { document.querySelectorAll('[data-tip]')"
    ".forEach(e => e.dispatchEvent(new MouseEvent('mouseover', {bubbles: true}))); }"
)


def measure(page):
    page.evaluate(HOVER)
    page.wait_for_timeout(400)
    res = page.evaluate(JS)
    res["cut"] += page.evaluate(ALIGN)
    return res


with sync_playwright() as p:
    b = p.chromium.launch(executable_path=os.environ.get("CHROME") or None)
    pg = b.new_context(viewport={"width": 1440, "height": 900}, locale="de-CH").new_page()
    pg.goto(B + "/anmelden")
    pg.fill("#id_username", os.environ["TACHYON_USER"])
    pg.fill("#id_password", os.environ["TACHYON_PASSWORD"])
    pg.click(".auth-submit")
    pg.wait_for_load_state("networkidle")
    if pg.locator("[data-way=app]").is_visible():
        pg.click("[data-way=app]")
    pg.locator("input[name=code]").fill(pyotp.TOTP(os.environ["TACHYON_TOTP_SECRET"]).now())
    pg.wait_for_url(lambda u: "anmelden" not in u, timeout=15000)
    found = 0
    for w, h in [(1440, 900), (960, 700), (2560, 1400), (390, 800)]:
        pg.set_viewport_size({"width": w, "height": h})
        for url in PAGES + ["RUN"]:
            if url == "RUN":
                pg.goto(B + P + "/laeufe/")
                pg.wait_for_timeout(400)
                pg.click("table.table tbody tr >> nth=3 >> a >> nth=0")
                pg.wait_for_timeout(900)
                res = measure(pg)
                report = ("run", res)
                pg.click("#log-max")
                pg.wait_for_timeout(300)
                res2 = measure(pg)
                if res2["cut"]:
                    print(w, "run-max", res2)
                    found += 1
            else:
                r = pg.goto(B + url)
                pg.wait_for_timeout(700)
                if r.status >= 400:
                    print("HTTP", r.status, url)
                    continue
                res = measure(pg)
                report = (url, res)
            if res["cut"]:
                print(w, report[0], json.dumps(res, ensure_ascii=False)[:1500])
                found += 1
    b.close()
print("Gefunden:", found or "nichts")
sys.exit(1 if found else 0)
