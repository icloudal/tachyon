"""Checks the pages of the app in four window sizes (also phone) for cut off hints and texts without "…", for
squeezed texts, unnecessary scrolling and column titles that are not above their content. Needs a running server
with data and Playwright.

    TACHYON_URL=http://127.0.0.1:8000 TACHYON_USER=demo TACHYON_PASSWORD=... TACHYON_TOTP_SECRET=... \\
        TACHYON_PROJECT=infrastructure python scripts/check_ui_clipping.py

Exit code 1 if something was found"""

import json
import os
import sys
from pathlib import Path

import pyotp
from playwright.sync_api import sync_playwright

B = os.environ.get("TACHYON_URL", "http://127.0.0.1:8000")
P = "/projects/" + os.environ.get("TACHYON_PROJECT", "infrastructure")
PAGES = [
    "/",
    "/dashboards/standard",
    "/dashboards/new",
    "/dashboards/new?template=errors",
    "/dashboards/jobs",
    P + "/templates/",
    P + "/templates/new",
    P + "/jobs/",
    P + "/jobs/?tq=a",
    P + "/alerts/new",
    P + "/inventories/",
    P + "/credentials/",
    P + "/repositories/",
    P + "/repositories/1/content",
    "/help",
    "/admin/settings/",
    P + "/schedules/",
    P + "/schedules/new",
    P + "/schedules/week",
    P + "/schedules/month",
    P + "/schedules/windows/new",
    P + "/",
    P + "/?view=hosts",
    P + "/?view=start",
    P + "/home",
    P + "/drift/",
    P + "/workflows/",
    P + "/workflows/new",
    P + "/webhooks/",
    P + "/webhooks/new",
    P + "/notifications/",
    P + "/notifications/new",
    P + "/kanban/",
    P + "/kanban/new",
    P + "/edit",
    P + "/environments/",
    P + "/environments/new",
    P + "/inventories/1/",
    P + "/inventories/new",
    P + "/credentials/new",
    P + "/repositories/new",
    P + "/ad-hoc/",
    P + "/audit-log/",
    "/projects/",
    "/projects/new",
    P + "/members",
    P + "/updates/",
    "/search?q=web",
    "/account/security/",
    "/account/api-tokens/",
    "/admin/users/",
    "/admin/users/new",
    "/admin/teams/",
    "/admin/backups/",
    "/admin/backups/targets/new",
    "/admin/components/",
    "/admin/secret-stores/",
    "/admin/credential-types/",
    "/admin/runner-profiles/",
    P + "/hosts/",
]
JS = (Path(__file__).with_suffix(".js")).read_text(encoding="utf-8").split("\n", 1)[1]
ALIGN = Path(__file__).with_name("check_ui_alignment.js").read_text(encoding="utf-8").split("\n", 1)[1]
# Let hints align (as on hover), wait for transitions, then measure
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
    pg.goto(B + "/login")
    pg.fill("#id_username", os.environ["TACHYON_USER"])
    pg.fill("#id_password", os.environ["TACHYON_PASSWORD"])
    pg.click(".auth-submit")
    pg.wait_for_load_state("networkidle")
    if pg.locator("[data-way=app]").is_visible():
        pg.click("[data-way=app]")
    pg.locator("input[name=code]").fill(pyotp.TOTP(os.environ["TACHYON_TOTP_SECRET"]).now())
    pg.wait_for_url(lambda u: "login" not in u, timeout=15000)
    found = 0
    for w, h in [(1440, 900), (960, 700), (2560, 1400), (390, 800)]:
        pg.set_viewport_size({"width": w, "height": h})
        for url in PAGES + ["RUN"]:
            if url == "RUN":
                pg.goto(B + P + "/jobs/")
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
print("Found:", found or "nothing")
sys.exit(1 if found else 0)
