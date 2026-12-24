"""Prepare a new version: set the number in all places and finish the section "Unreleased" in the CHANGELOG

    python scripts/release.py 0.2.0          # changes files, does not commit or tag
    python scripts/release.py --notes 0.2.0  # text of this version, e.g. for the GitHub release

Procedure with branch, pull request and tag: docs/operations/releasing.md"""

import re
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = "https://github.com/icloudal/tachyon"
VERSION = re.compile(r"\d+\.\d+\.\d+")
# File → pattern with the number in the middle
PLACES = {
    "pyproject.toml": [r'(^version = ")([\d.]+)(")'],
    "tachyon/branding.py": [r'(^APP_VERSION = ")([\d.]+)(")'],
    "deploy/helm/tachyon/Chart.yaml": [r"(^version: )([\d.]+)()", r'(^appVersion: ")([\d.]+)(")'],
    "deploy/helm/tachyon/values.yaml": [r'(^  tag: ")(\d+\.\d+\.\d+)(")'],
}


def versions(root: Path) -> dict[str, set[str]]:
    """Which number is where?"""
    found = {}
    for name, patterns in PLACES.items():
        text = (root / name).read_text(encoding="utf-8")
        found[name] = {m[1] for p in patterns for m in re.findall(p, text, re.M)}
    return found


def notes(root: Path, version: str) -> str:
    text = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    m = re.search(rf"^## \[{re.escape(version)}\][^\n]*\n(.*?)(?=^## \[|^\[|\Z)", text, re.M | re.S)
    if not m:
        raise SystemExit(f"Version {version} is not in the CHANGELOG")
    return m[1].strip()


def prepare(root: Path, version: str, today: date) -> None:
    if not VERSION.fullmatch(version):
        raise SystemExit("Give the version number in the form 1.2.3")
    path = root / "CHANGELOG.md"
    log = path.read_text(encoding="utf-8")
    if f"## [{version}]" in log:
        raise SystemExit(f"Version {version} is already in the CHANGELOG")
    if not re.search(r"^- ", notes(root, "Unreleased"), re.M):
        raise SystemExit('There is nothing under "Unreleased"')
    before = re.findall(r"^## \[(\d+\.\d+\.\d+)\]", log, re.M)
    if before and tuple(map(int, version.split("."))) <= tuple(map(int, before[0].split("."))):
        raise SystemExit(f"The new version must be higher than {before[0]}")
    log = log.replace("## [Unreleased]\n", f"## [Unreleased]\n\n## [{version}] - {today:%Y-%m-%d}\n", 1)
    log = re.sub(r"\n\[[^\]]+\]: \S+(?=\n|\Z)", "", log).rstrip("\n") + "\n"
    known = [version, *before]
    links = [f"[Unreleased]: {REPO}/compare/v{version}...HEAD"]
    for new, old in zip(known, [*known[1:], None], strict=True):
        links.append(f"[{new}]: {REPO}/" + (f"compare/v{old}...v{new}" if old else f"releases/tag/v{new}"))
    path.write_text(log + "\n" + "\n".join(links) + "\n", encoding="utf-8")
    for name, patterns in PLACES.items():
        file = root / name
        text = file.read_text(encoding="utf-8")
        for p in patterns:
            text = re.sub(p, rf"\g<1>{version}\g<3>", text, flags=re.M)
        file.write_text(text, encoding="utf-8")


def main(args: list[str]) -> None:
    if len(args) == 2 and args[0] == "--notes":
        print(notes(ROOT, args[1]))
    elif len(args) == 1 and not args[0].startswith("-"):
        prepare(ROOT, args[0], date.today())
        print(f"Ready for {args[0]}. Look at the changes (git diff), then continue with docs/operations/releasing.md")
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
