"""Diagnosis: common failure patterns in the job output and what helps against them"""

from django.utils.translation import gettext_lazy as _

from runs.models import Run

# Common connection errors and what helps against them
HINTS = [
    (
        "Host key verification failed",
        _(
            "Host key verification failed: the SSH host key is missing in known_hosts or has changed. Add it in "
            "the inventory with “Scan host keys” or enter it manually"
        ),
    ),
    (
        "Permission denied (publickey",
        _(
            "Permission denied (publickey): choose the right SSH key in the job template and check that "
            "ansible_user is correct and the public key is installed on the server"
        ),
    ),
    (
        "Connection timed out",
        _(
            "Connection timed out: check ansible_host, ansible_port and the firewall, Tachyon must reach the "
            "host via SSH"
        ),
    ),
    (
        "Could not resolve hostname",
        _("DNS resolution failed: set ansible_host in the inventory to an IP address or FQDN"),
    ),
    (
        "leaves us with no hosts to target",
        _(
            "No host matches the limit: compare the spelling with the inventory. “Choose from inventory” at the "
            "Limit field shows the correct names"
        ),
    ),
    (
        "No route to host",
        _("No route to host: the host is turned off, has a different IP address, or a firewall rejects the connection"),
    ),
    (
        "port=5986",
        _(
            "WinRM over HTTPS (port 5986) does not answer. If “winrm enumerate winrm/config/listener” on the "
            "server only shows HTTP, set ansible_port: 5985 in the inventory or create an HTTPS listener"
        ),
    ),
    (
        "credentials were rejected",
        _(
            "WinRM rejects the sign-in: check user (DOMAIN\\user) and password in the credential; the account "
            "needs administrator rights on the server"
        ),
    ),
]


def hints(run) -> list[str]:
    if not run.is_final or run.status == Run.Status.SUCCESS:
        return []
    return [text for needle, text in HINTS if run.lines.filter(text__contains=needle).exists()]


def hint_for(text: str):
    """First matching solution hint for a single error message, else None"""
    return next((hint for needle, hint in HINTS if needle in text), None)
