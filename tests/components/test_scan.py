import pytest

from components import osv

VULN_FIXED = {
    "id": "GHSA-aaaa",
    "aliases": ["CVE-2026-0001"],
    "summary": "Denial of service in parser",
    "severity": [{"type": "CVSS_V3", "score": "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:N/I:N/A:H"}],
    "database_specific": {"severity": "HIGH"},
    "affected": [
        {
            "package": {"ecosystem": "PyPI", "name": "demo"},
            "ranges": [{"type": "ECOSYSTEM", "events": [{"introduced": "1.0"}, {"fixed": "1.4.2"}]}],
        }
    ],
}
VULN_NO_CVSS = {
    "id": "PYSEC-2026-9",
    "aliases": [],
    "summary": "",
    "details": "Lange Beschreibung ohne Zusammenfassung",
    "database_specific": {"severity": "MODERATE"},
    "affected": [
        {
            "package": {"ecosystem": "PyPI", "name": "demo"},
            "ranges": [{"type": "ECOSYSTEM", "events": [{"introduced": "0"}]}],
        }
    ],
}


@pytest.fixture
def fake_net(monkeypatch):
    calls = []

    def post(url, body):
        calls.append(("POST", url, body))
        assert url == "https://api.osv.dev/v1/querybatch"
        out = []
        for q in body["queries"]:
            out.append(
                {"vulns": [{"id": "GHSA-aaaa"}, {"id": "PYSEC-2026-9"}]} if q["package"]["name"] == "demo" else {}
            )
        return {"results": out}

    def get(url):
        calls.append(("GET", url, None))
        if url == "https://api.osv.dev/v1/vulns/GHSA-aaaa":
            return VULN_FIXED
        if url == "https://api.osv.dev/v1/vulns/PYSEC-2026-9":
            return VULN_NO_CVSS
        if url == "https://pypi.org/pypi/demo/json":
            return {
                "info": {"version": "2.1.0"},
                "releases": {"1.4.1": [{}], "1.4.2": [{}], "1.4.3rc1": [{}], "2.1.0": [{}], "1.4.9": []},
            }
        if url == "https://pypi.org/pypi/sauber/json":
            return {"info": {"version": "3.0"}, "releases": {"3.0": [{}]}}
        raise AssertionError(url)

    monkeypatch.setattr(osv, "_post_json", post)
    monkeypatch.setattr(osv, "_get_json", get)
    monkeypatch.setattr(osv, "installed", lambda: [("demo", "1.4.1"), ("sauber", "3.0")])
    return calls


def test_scan_builds_component_report(fake_net):
    report = osv.scan()
    demo = next(c for c in report["components"] if c["name"] == "demo")
    assert demo["version"] == "1.4.1" and demo["latest"] == "2.1.0" and demo["latest_patch"] == "1.4.2"
    assert demo["worst"] == "high"
    v = {x["id"]: x for x in demo["vulns"]}
    assert v["GHSA-aaaa"]["cve"] == "CVE-2026-0001" and v["GHSA-aaaa"]["score"] == 7.5
    assert v["GHSA-aaaa"]["level"] == "high" and v["GHSA-aaaa"]["fixed"] == "1.4.2"
    assert v["GHSA-aaaa"]["url"] == "https://osv.dev/vulnerability/GHSA-aaaa"
    assert v["PYSEC-2026-9"]["level"] == "medium" and v["PYSEC-2026-9"]["fixed"] is None
    assert v["PYSEC-2026-9"]["summary"].startswith("Lange Beschreibung")
    sauber = next(c for c in report["components"] if c["name"] == "sauber")
    assert sauber["vulns"] == [] and sauber["worst"] == "none" and sauber["latest"] == "3.0"
    assert report["counts"] == {"critical": 0, "high": 1, "medium": 1, "low": 0, "unknown": 0}
    assert report["components"][0]["name"] == "demo"  # betroffene zuerst


def test_only_official_endpoints_used(fake_net):
    osv.scan()
    hosts = {c[1].split("/")[2] for c in fake_net}
    assert hosts == {"api.osv.dev", "pypi.org"}


def test_pypi_failure_does_not_hide_vulns(fake_net, monkeypatch):
    real_get = osv._get_json

    def get(url):
        if "pypi.org" in url:
            raise osv.SourceError("pypi down")
        return real_get(url)

    monkeypatch.setattr(osv, "_get_json", get)
    report = osv.scan()
    demo = next(c for c in report["components"] if c["name"] == "demo")
    assert demo["latest"] is None and len(demo["vulns"]) == 2
    assert any("PyPI" in w for w in report["warnings"])


def test_http_helpers_refuse_foreign_hosts():
    with pytest.raises(osv.SourceError):
        osv._check_url("https://evil.example/x")
    with pytest.raises(osv.SourceError):
        osv._check_url("http://api.osv.dev/v1/query")
    osv._check_url("https://api.osv.dev/v1/vulns/X")


def test_same_cve_from_two_databases_counted_once(fake_net, monkeypatch):
    dup = dict(VULN_NO_CVSS, aliases=["CVE-2026-0001"], id="PYSEC-2026-9")
    real_get = osv._get_json
    monkeypatch.setattr(osv, "_get_json", lambda url: dup if url.endswith("PYSEC-2026-9") else real_get(url))
    demo = next(c for c in osv.scan()["components"] if c["name"] == "demo")
    assert [v["cve"] for v in demo["vulns"]] == ["CVE-2026-0001"]
    assert demo["vulns"][0]["level"] == "high" and demo["vulns"][0]["also"] == ["PYSEC-2026-9"]
