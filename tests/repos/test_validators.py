import pytest
from django.core.exceptions import ValidationError
from django.test import override_settings

from repos.validators import git_host, validate_git_url

GOOD = [
    ("https://gitlab.example.com/infra/ansible.git", "gitlab.example.com"),
    ("https://dev.azure.com/company/Infra/_git/ansible", "dev.azure.com"),
    ("ssh://git@gitlab.example.com:2222/infra/ansible.git", "gitlab.example.com"),
    ("git@gitlab.example.com:infra/ansible.git", "gitlab.example.com"),
    ("git@ssh.dev.azure.com:v3/company/Infra/ansible", "ssh.dev.azure.com"),
]
BAD = [
    "http://gitlab.example.com/infra/ansible.git",
    "file:///etc/passwd",
    "/srv/repos/ansible",
    "../ansible",
    "ext::sh -c touch% /tmp/pwned",
    "--upload-pack=touch /tmp/pwned",
    "https://user:token@gitlab.example.com/x.git",
    "https://gitlab.example.com/x.git --upload-pack=x",
    "ssh://-oProxyCommand=touch/x",
    "git@-oProxyCommand=x:repo",
    "https://gitlab.example.com/x\n.git",
    "",
]


@pytest.mark.parametrize(("url", "host"), GOOD)
def test_good_urls(url, host):
    validate_git_url(url)
    assert git_host(url) == host


@pytest.mark.parametrize("url", BAD)
def test_bad_urls(url):
    with pytest.raises(ValidationError):
        validate_git_url(url)


@override_settings(TACHYON_GIT_ALLOWED_HOSTS=["gitlab.example.com"])
def test_allowlist():
    validate_git_url("https://gitlab.example.com/a.git")
    with pytest.raises(ValidationError, match="is not allowed"):
        validate_git_url("https://github.com/a.git")
