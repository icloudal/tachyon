import pytest
import yaml

from tachyon import safeyaml


@pytest.mark.parametrize("text", ["2026-99-99", "a: 2026-13-01", "- 2026-01-01T99:00:00Z"])
def test_impossible_values_are_yaml_errors(text):
    with pytest.raises(yaml.YAMLError):
        safeyaml.safe_load(text)
