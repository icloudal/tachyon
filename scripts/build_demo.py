"""Baut aus einem laufenden Server mit Beispieldaten eine statische Live-Demo (z. B. für GitHub Pages)

    TACHYON_URL=http://127.0.0.1:8000 TACHYON_USER=demo TACHYON_PASSWORD=... TACHYON_TOTP_SECRET=... \
        python scripts/build_demo.py site

Gespeichert werden Seiten, wie sie die Person sieht. Darum nur mit Beispieldaten laufen lassen, nie mit einem echten
System. Es gibt danach keinen Server: demo/demo.js fängt alles ab, was etwas ändern oder ausführen würde"""

import hashlib
import html
import json
import os
import re
import shutil
import sys
from collections import Counter, deque
from pathlib import Path
from posixpath import dirname, relpath
from urllib.parse import parse_qsl, unquote, urlencode, urljoin, urlsplit

import pyotp
from playwright.sync_api import sync_playwright

B = os.environ.get("TACHYON_URL", "http://127.0.0.1:8000").rstrip("/")
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "site").resolve()
HERE = Path(__file__).parent / "demo"
MAX_PAGES = int(os.environ.get("DEMO_PAGES", "600"))
# Wie viele Seiten gleicher Art (Jobs, Hosts …) und wie viele Filter je Seite in die Demo kommen
PER_KIND, PER_QUERY = 40, 7
SKIP = re.compile(
    r"^/(?:abmelden|anmelden|metrics|healthz|api/|admin|callback|hooks/|sprache)"
    r"|output\.txt|/csv|/export|/status$|/zeilen|/lint$|/vergleich|loeschen|[?&]neu=1|/gelesen|/schritte|herunterladen"
)
# Facts eines echten Hosts und private Schlüssel gehören in keine öffentliche Seite
PRIVATE = re.compile(r"ansible_env|&quot;(?:HOME|PATH)&quot;|BEGIN [A-Z ]*PRIVATE KEY-----\s*[A-Za-z0-9+/]{20}")
ATTR = re.compile(r'(\s)([\w:-]+)="(/[^"]*)"')
LINKS = ("href", "hx-get", "data-tasks-url")
START = re.compile(r"/vorlagen/\d+/starten$")
OFF = "#demo"


def kind_of(path: str) -> str:
    return re.sub(r"/\d+", "/N", re.sub(r"^/projekte/[^/]+", "/projekte/S", path))


def norm(url: str) -> str:
    parts = urlsplit(url)
    query = urlencode([(k, v) for k, v in parse_qsl(parts.query) if v])
    return unquote(parts.path) + (f"?{query}" if query else "")


def file_of(url: str, kind: str = "html") -> str:
    path, _, query = url.partition("?")
    name = path.strip("/")
    name = f"{name}/index" if path.endswith("/") and name else name or "index"
    if query:
        name += "-" + hashlib.sha256(query.encode()).hexdigest()[:8]
    return f"{name}.{kind}"


class Demo:
    def __init__(self, request):
        self.request = request
        self.pages: dict[str, tuple[str, str]] = {}
        self.static: set[str] = set()
        self.runs: dict[str, str] = {}

    def get(self, url: str):
        r = self.request.get(B + url, max_redirects=5)
        kind = r.headers.get("content-type", "")
        ok = r.status == 200 and "attachment" not in r.headers.get("content-disposition", "")
        if not ok or not kind.startswith(("text/html", "application/json")) or "/anmelden" in urlsplit(r.url).path:
            return None
        if PRIVATE.search(r.text()):
            print("ausgelassen, enthält Umgebungsvariablen oder Schlüssel:", url)
            return None
        return r.text(), "json" if "json" in kind else "html"

    def crawl(self, start: list[str]) -> None:
        kinds, queries, queue, seen = Counter(), Counter(), deque(start), set(start)
        while queue and len(self.pages) < MAX_PAGES:
            url = queue.popleft()
            path, _, query = url.partition("?")
            kind = kind_of(path)
            forced = url in start
            if not forced and (kinds[kind] >= PER_KIND if not query else queries[path] >= PER_QUERY):
                continue
            got = self.get(url)
            if not got:
                continue
            (queries if query else kinds)[path if query else kind] += 1
            self.pages[url] = got
            for _s, name, value in ATTR.findall(got[0]):
                target = norm(urljoin(url, html.unescape(value)))
                if (
                    name in LINKS
                    and target not in seen
                    and not value.startswith("/static/")
                    and not SKIP.search(target)
                ):
                    seen.add(target)
                    # Unterlagen einer Seite (Tasks eines Jobs) gleich mitnehmen, sie brauchen kaum Platz
                    (queue.appendleft if name != "href" else queue.append)(target)

    def find_runs(self) -> None:
        """Zu jedem Start-Knopf ein früherer Job desselben Job-Templates"""
        for url in [u for u in self.pages if u.endswith("/vorlagen/")]:
            for row in re.findall(r"<tr.*?</tr>", self.pages[url][0], re.S):
                action = re.search(r'action="([^"]+/starten)"', row)
                name = re.search(r"<b>([^<]+)</b>", row) or re.search(r"<td[^>]*>\s*(?:<a[^>]*>)?([^<]+)", row)
                if not action or not name:
                    continue
                jobs = url.replace("/vorlagen/", "/laeufe/")
                found = self.get(
                    jobs
                    + "?"
                    + urlencode({"zeitraum": "90", "status": "success", "tq": html.unescape(name[1]).strip()})
                )
                ids = re.findall(re.escape(jobs) + r"(\d+)/", found[0]) if found else []
                for run in ids[:6]:
                    page = f"{jobs}{run}/"
                    got = self.pages.get(page) or self.get(page)
                    if got and got[0].count('class="ln') > 5:
                        self.pages[page] = got
                        tasks = f"{page}tasks"
                        if more := self.get(tasks):
                            self.pages[tasks] = more
                        self.runs[action[1]] = file_of(page)
                        break

    def widgets(self, page) -> list[dict]:
        """Jedes Widget aus dem Katalog einmal, damit «Widget hinzufügen» auch ohne Server geht"""
        page.goto(B + "/dashboards/neu?vorlage=errors")
        return page.evaluate("""() => {
          var url = document.getElementById("dash-form").dataset.widgetUrl;
          var token = document.querySelector("[name=csrfmiddlewaretoken]").value;
          return Promise.all(Array.from(document.querySelectorAll(".dash-catalog [data-type]")).map(function (b) {
            var body = new FormData();
            body.append("type", b.dataset.type); body.append("w", b.dataset.w); body.append("h", b.dataset.h);
            body.append("title", b.dataset.name || ""); body.append("opts", b.dataset.opts || "{}");
            return fetch(url, {method: "POST", headers: {"X-CSRFToken": token}, body: body}).then(r => r.text())
              .then(html => ({type: b.dataset.type, opts: JSON.parse(b.dataset.opts || "{}"), html: html}));
          }));
        }""")

    def similar(self, url: str) -> str | None:
        """Nicht jeder Job und jeder Filter ist in der Demo: dann ein anderer Job desselben Projekts oder die Seite ohne
        Filter, mit einem Hinweis"""
        path, _, query = url.partition("?")
        if query and path in self.pages and not SKIP.search(url):
            return path
        if m := re.match(r"(/projekte/[^/]+/laeufe/)(\d+)/$", path):
            jobs = sorted(u for u in self.pages if re.fullmatch(re.escape(m[1]) + r"\d+/", u))
            return jobs[int(m[2]) % len(jobs)] if jobs else None
        return None

    def rewrite(self, text: str, here: str, root: str | None = None) -> str:
        """Adressen auf Dateien der Demo umschreiben; was es nicht gibt, wird zu #demo"""
        base = dirname(here)

        def one(m):
            space, name, value = m.groups()
            value = html.unescape(value)
            if value.startswith("/static/"):
                path, _, frag = value.partition("#")
                self.static.add(path.partition("?")[0])
                target = path.lstrip("/") + (f"#{frag}" if frag else "")
            else:
                url = norm(value)
                if name == "action" and START.search(url):
                    return f'{space}data-demo-run="{html.escape(url)}" action="{OFF}"'
                if name == "href" and url not in self.pages and (near := self.similar(url)):
                    target = relpath(file_of(near), base or ".") if not root else f"@ROOT@{file_of(near)}"
                    return f'{space}{name}="{html.escape(target)}#similar"'
                if name not in LINKS or url not in self.pages:
                    return f'{space}{name}="{OFF}"' if re.search(r"href|action|hx-|url|rename", name) else m[0]
                target = file_of(url, self.pages[url][1])
                frag = urlsplit(value).fragment
                target += f"#{frag}" if frag else ""
            target = f"@ROOT@{target}" if root else relpath(target, base or ".")
            return f'{space}{name}="{html.escape(target)}"'

        text = re.sub(r'\shx-get="[^"]*"(?=[^>]*hx-trigger="(?:every|load)[^"]*")', "", text)
        text = re.sub(r'(name="csrfmiddlewaretoken" value=")[^"]*', r"\1demo", text)
        return (
            ATTR.sub(one, text)
            .replace(B, "https://tachyon.example.org")
            .replace(urlsplit(B).netloc, "tachyon.example.org")
        )

    def page(self, url: str) -> str:
        here = file_of(url)
        text = self.rewrite(self.pages[url][0], here)
        up = "../" * here.count("/")
        head = (
            '<meta name="robots" content="noindex">'
            f'<link rel="stylesheet" href="{up}demo.css">'
            f'<script src="{up}demo.js" data-root="{up or "./"}"'
            f' data-runs="{html.escape(json.dumps(self.runs))}"></script></head>'
        )
        badge = (
            '<span class="demo-badge">Live demo<span class="demo-long">: sample data, nothing is executed</span></span>'
            '<span class="push">'
        )
        return text.replace("</head>", head, 1).replace('<span class="push">', badge, 1)

    def save_static(self) -> None:
        done: set[str] = set()
        while todo := self.static - done:
            for path in todo:
                done.add(path)
                r = self.request.get(B + path)
                if r.status != 200:
                    print("fehlt:", path)
                    continue
                target = OUT / path.lstrip("/")
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(r.body())
                if path.endswith(".css"):
                    for ref in re.findall(r"url\([\"']?(?!data:)([^\"')#?]+)", r.text()):
                        self.static.add(urlsplit(urljoin(B + path, ref)).path)


def login(page) -> None:
    page.goto(B + "/anmelden")
    page.fill("#id_username", os.environ["TACHYON_USER"])
    page.fill("#id_password", os.environ["TACHYON_PASSWORD"])
    page.click(".auth-submit")
    page.wait_for_load_state("networkidle")
    if secret := os.environ.get("TACHYON_TOTP_SECRET"):
        # Mit Security-Key steht zuerst dessen Reiter offen. Sechs Ziffern schicken das Formular von selbst ab
        app = page.locator("[data-way=app]")
        if app.is_visible():
            app.click()
        page.locator("input[name=code]").fill(pyotp.TOTP(secret).now())
        page.wait_for_url(lambda u: "anmelden" not in u, timeout=15000)


def main() -> None:
    if OUT.exists() and not (OUT / "demo.js").exists() and any(OUT.iterdir()):
        sys.exit(f"{OUT} ist nicht leer und keine frühere Demo")
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.environ.get("CHROME") or None)
        context = browser.new_context(viewport={"width": 1440, "height": 900}, locale="en-US")
        page = context.new_page()
        login(page)
        demo = Demo(context.request)
        demo.crawl(["/", *filter(None, os.environ.get("DEMO_START", "").split(","))])
        demo.find_runs()
        widgets = demo.widgets(page)
        shutil.rmtree(OUT, ignore_errors=True)
        OUT.mkdir(parents=True)
        for url, (text, kind) in demo.pages.items():
            target = OUT / file_of(url, kind)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(demo.page(url) if kind == "html" else text, encoding="utf-8")
        for w in widgets:
            w["html"] = demo.rewrite(w["html"], "", root="@ROOT@")
        (OUT / "demo-widgets.json").write_text(json.dumps(widgets, ensure_ascii=False), encoding="utf-8")
        demo.save_static()
        browser.close()
    for name in ("demo.js", "demo.css"):
        shutil.copyfile(HERE / name, OUT / name)
    size = sum(f.stat().st_size for f in OUT.rglob("*") if f.is_file())
    print(
        f"{len(demo.pages)} Seiten, {len(demo.static)} statische Dateien, {len(demo.runs)} Starts, {size / 1e6:.1f} MB"
    )


if __name__ == "__main__":
    main()
