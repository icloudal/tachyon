#!/usr/bin/env python3
"""Clicks through Tachyon in a real browser: sign-in, all pages of the navigation, the most important forms

Expects a running server with the sample data from scripts/demo/seed.py. Environment: TACHYON_URL, TACHYON_USER,
TACHYON_PASSWORD, TACHYON_TOTP_SECRET, CHROME (path, else the browser of Playwright)"""

import os
import re
import sys
import time

import pyotp
from playwright.sync_api import expect, sync_playwright

B = os.environ["TACHYON_URL"].rstrip("/")
P = "/projects/infrastructure"
WIDTHS = ((1440, 900), (390, 844))
problems: list[str] = []


def watch(page) -> None:
    """Script errors and violations of the CSP are in the console, broken parts of a page in the network"""
    page.on("pageerror", lambda e: problems.append(f"{page.url}: {e}"))
    page.on("console", lambda m: m.type == "error" and problems.append(f"{page.url}: {m.text}"))
    page.on("response", lambda r: r.status >= 500 and problems.append(f"{r.url}: HTTP {r.status}"))


LINKS = """[...document.querySelectorAll('nav a[href^="/"], .user-menu a')]
  .map(a => a.getAttribute('href').split('#')[0])"""


def login(page) -> None:
    page.goto(B + "/login")
    page.fill("#id_username", os.environ["TACHYON_USER"])
    page.fill("#id_password", os.environ["TACHYON_PASSWORD"])
    page.click("#auth-password .auth-submit")
    page.wait_for_url("**/confirm")
    if page.locator("[data-way=app]").is_visible():
        page.click("[data-way=app]")
    code = page.locator("input[name=code]")
    code.fill(pyotp.TOTP(os.environ["TACHYON_TOTP_SECRET"]).now())  # submits itself with the sixth digit
    page.wait_for_url(lambda u: "login" not in u, timeout=15000)


def open_page(page, path: str) -> None:
    r = page.goto(B + path)
    if r is None or r.status != 200:
        problems.append(f"{path}: HTTP {r.status if r else '-'}")
    page.wait_for_load_state("load")


def every_page(page) -> int:
    """All areas in the menu, all tabs there, plus the account menu"""
    open_page(page, P + "/")
    paths = set(page.evaluate(LINKS))
    for path in sorted(paths):
        open_page(page, path)
        paths |= set(page.evaluate(LINKS))
    more = [f"{P}/schedules/week", f"{P}/schedules/month", f"{P}/templates/new", f"{P}/credentials/new"]
    more += ["/admin/backups/targets/new", "/admin/users/new"]
    for width, height in WIDTHS:
        page.set_viewport_size({"width": width, "height": height})
        for path in [*sorted(paths), *more]:
            open_page(page, path)
            wide = page.evaluate("document.documentElement.scrollWidth - innerWidth")
            if wide > 0:
                problems.append(f"{path}: {wide}px wider than the window ({width}px)")
    page.set_viewport_size({"width": 1440, "height": 900})
    return len(paths) + len(more)


def pick(page, field: str, text: str) -> None:
    box = page.locator(f".dd:has(#{field})")
    box.locator(".dd-btn").click()
    box.locator(".dd-list li", has_text=text).first.click()


def workflow(page) -> None:
    """Create with a ready-made flow, move a step, delete it again"""
    name = f"Browser {time.time_ns()}"
    open_page(page, P + "/workflows/new")
    page.fill("#id_name", name)
    pick(page, "id_template", "Install patches")
    page.click(".wf-new .btn-primary")
    steps = page.locator("#wf-edit > li")
    expect(steps).to_have_count(3)
    expect(page.locator(".wf-no")).to_have_text(["1", "2", "3"])
    steps.nth(0).locator(".wf-down button").click()
    expect(steps.nth(0).locator(".wf-kind")).to_have_class(re.compile("is-approval"))
    open_page(page, P + "/workflows/")
    page.locator("tr", has_text=name).locator(".btn-danger").click()
    page.click("#confirm-dialog button[value=ok]")
    expect(page.locator("tr", has_text=name)).to_have_count(0)


def adhoc(page) -> None:
    open_page(page, P + "/ad-hoc/")
    page.click('.seg.choice button:has-text("Windows")')
    modules = page.eval_on_selector_all("#id_module option", "all => all.map(o => o.value)")
    if not modules or not all(m.startswith("win_") for m in modules):
        problems.append(f"ad hoc for Windows offers: {modules}")
    expect(page.locator(".fld:has(#id_credential)")).to_be_hidden()


def credential_type(page) -> None:
    open_page(page, P + "/credentials/new")
    page.fill("#id_name", "srv")
    pick(page, "id_kind", "WinRM")
    page.wait_for_url("**type=*")
    expect(page.locator("#id_name")).to_have_value("srv")
    pick(page, "id_kind", "SSH")
    page.wait_for_url("**type=ssh_key*")
    expect(page.locator("#id_username")).to_be_visible()


def theme(page) -> None:
    open_page(page, "/projects/")
    page.click("#theme-toggle")
    chosen = page.get_attribute("html", "data-theme")
    page.reload()
    expect(page.locator("html")).to_have_attribute("data-theme", chosen)


def logout(page) -> None:
    page.locator('form[action="/logout"] button').first.click()
    page.wait_for_url("**/login*")
    page.goto(B + P + "/")
    page.wait_for_url(lambda u: "/login?next=" in u)


def main() -> int:
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.environ.get("CHROME") or None)
        page = browser.new_context(viewport={"width": 1440, "height": 900}, locale="de-CH").new_page()
        page.set_default_timeout(15000)
        watch(page)
        login(page)
        count = every_page(page)
        for check in (workflow, adhoc, credential_type, theme, logout):
            try:
                check(page)
            except Exception as exc:  # noqa: BLE001 (all checks run, the report comes at the end)
                problems.append(f"{check.__name__}: {str(exc).splitlines()[0]} ({page.url})")
        browser.close()
    for line in dict.fromkeys(problems):
        print("✗", line)
    print(f"{count} pages in {len(WIDTHS)} widths, {len(set(problems))} problems")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
