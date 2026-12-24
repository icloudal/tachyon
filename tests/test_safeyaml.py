import pytest
import yaml

from tachyon import safeyaml

BOMB = "a: &a [x,x,x,x,x,x,x,x,x]\n" + "".join(
    f"{chr(98 + i)}: &{chr(98 + i)} [{','.join(['*' + chr(97 + i)] * 9)}]\n" for i in range(9)
)


def test_alias_bomb_rejected_fast():
    import time

    start = time.monotonic()
    with pytest.raises(yaml.YAMLError, match="too large"):
        safeyaml.safe_load(BOMB)
    assert time.monotonic() - start < 2


def test_normal_anchors_still_work():
    data = safeyaml.safe_load("base: &b {u: 1}\nweb:\n  <<: *b\n  p: 2\n")
    assert data["web"] == {"u": 1, "p": 2}


def test_depth_limit():
    with pytest.raises(yaml.YAMLError, match="deep"):
        safeyaml.safe_load("[" * 100 + "]" * 100)


def test_validators_use_limits(client):
    from django.core.exceptions import ValidationError

    from playbooks.models import validate_extra_vars

    with pytest.raises(ValidationError):
        validate_extra_vars(BOMB)
