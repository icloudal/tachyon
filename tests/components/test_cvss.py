import pytest

from components.cvss import base_score, level_for


@pytest.mark.parametrize(
    "vector,score",
    [
        ("CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H", 9.8),
        ("CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:N/I:N/A:L", 5.3),
        ("CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:N/I:N/A:H", 7.5),
        ("CVSS:3.1/AV:N/AC:L/PR:L/UI:R/S:C/C:L/I:L/A:N", 5.4),
        ("CVSS:3.0/AV:N/AC:L/PR:N/UI:N/S:C/C:H/I:H/A:H", 10.0),
        ("CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:N/I:N/A:N", 0.0),
    ],
)
def test_base_score_matches_first_calculator(vector, score):
    assert base_score(vector) == score


@pytest.mark.parametrize(
    "bad", ["", "CVSS:4.0/AV:N/AC:L/AT:N/PR:N/UI:N/VC:N/VI:N/VA:L/SC:N/SI:N/SA:N", "CVSS:3.1/AV:X"]
)
def test_unknown_vectors_return_none(bad):
    assert base_score(bad) is None


@pytest.mark.parametrize(
    "score,level", [(9.8, "critical"), (9.0, "critical"), (7.5, "high"), (5.3, "medium"), (3.9, "low"), (0.0, "none")]
)
def test_levels(score, level):
    assert level_for(score) == level
