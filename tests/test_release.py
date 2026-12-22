"""Versionsnummer: überall dieselbe, und das Skript für eine neue Version ändert alle Stellen"""

import shutil
from datetime import date

import pytest

from scripts import release

LOG = "# Changelog\n\nText\n\n## [Unreleased]\n\n### Added\n\n- Etwas Neues\n"


@pytest.fixture
def root(tmp_path):
    for name in release.PLACES:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(release.ROOT / name, tmp_path / name)
    (tmp_path / "CHANGELOG.md").write_text(LOG, encoding="utf-8")
    return tmp_path


def test_same_version_everywhere():
    found = release.versions(release.ROOT)
    assert all(found.values()) and len(set().union(*found.values())) == 1, found


def test_prepare_and_next_version(root):
    release.prepare(root, "7.0.0", date(2030, 1, 2))
    assert set().union(*release.versions(root).values()) == {"7.0.0"}
    text = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    assert "## [Unreleased]\n\n## [7.0.0] - 2030-01-02\n\n### Added" in text
    assert "[7.0.0]: https://github.com/icloudal/tachyon/releases/tag/v7.0.0" in text
    assert release.notes(root, "7.0.0") == "### Added\n\n- Etwas Neues"

    text = text.replace("## [Unreleased]\n", "## [Unreleased]\n\n### Fixed\n\n- Ein Fehler\n", 1)
    (root / "CHANGELOG.md").write_text(text, encoding="utf-8")
    release.prepare(root, "7.1.0", date(2030, 2, 3))
    text = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    assert text.count("[Unreleased]: ") == 1 and "compare/v7.1.0...HEAD" in text
    assert "[7.1.0]: https://github.com/icloudal/tachyon/compare/v7.0.0...v7.1.0" in text
    assert release.notes(root, "7.1.0") == "### Fixed\n\n- Ein Fehler"


@pytest.mark.parametrize("version", ["1.2", "v7.0.0", "7.0.0-rc1", ""])
def test_bad_version(root, version):
    with pytest.raises(SystemExit):
        release.prepare(root, version, date(2030, 1, 1))


def test_nothing_to_release_or_too_low(root):
    release.prepare(root, "7.0.0", date(2030, 1, 1))
    for version in ("7.0.1", "7.0.0", "6.0.0"):
        with pytest.raises(SystemExit):
            release.prepare(root, version, date(2030, 1, 1))
