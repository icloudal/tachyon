"""Diagnose: häufige Fehlerbilder im Job-Output und was dagegen hilft"""

from django.utils.translation import gettext_lazy as _

from runs.models import Run

# Häufige Verbindungsfehler und was dagegen hilft
HINTS = [
    (
        "Host key verification failed",
        _(
            "Host key verification failed: der SSH-Host-Key fehlt in known_hosts oder hat sich geändert. Im "
            "Inventory mit «SSH-Host-Keys scannen» übernehmen oder manuell eintragen"
        ),
    ),
    (
        "Permission denied (publickey",
        _(
            "Permission denied (publickey): im Job-Template den richtigen SSH-Key wählen und prüfen, "
            "ob ansible_user stimmt und der öffentliche Schlüssel auf dem Server hinterlegt ist"
        ),
    ),
    (
        "Connection timed out",
        _(
            "Connection timed out: ansible_host, ansible_port und Firewall prüfen, "
            "Tachyon muss den Host per SSH erreichen"
        ),
    ),
    (
        "Could not resolve hostname",
        _("DNS-Auflösung fehlgeschlagen: im Inventory ansible_host als IP-Adresse oder FQDN angeben"),
    ),
    (
        "leaves us with no hosts to target",
        _(
            "Kein Host passt zum Limit: Schreibweise mit dem Inventory vergleichen. «Aus Inventory wählen» beim Feld "
            "Limit zeigt die richtigen Namen"
        ),
    ),
    (
        "No route to host",
        _("No route to host: Der Host ist ausgeschaltet, hat eine andere IP-Adresse oder eine Firewall lehnt ab"),
    ),
    (
        "port=5986",
        _(
            "WinRM über HTTPS (Port 5986) antwortet nicht. Zeigt «winrm enumerate winrm/config/listener» auf dem "
            "Server nur HTTP, im Inventory ansible_port: 5985 setzen oder einen HTTPS-Listener einrichten"
        ),
    ),
    (
        "credentials were rejected",
        _(
            "WinRM lehnt die Anmeldung ab: Benutzer (DOMÄNE\\Benutzer) und Passwort im Credential prüfen, das Konto "
            "braucht Administratorrechte auf dem Server"
        ),
    ),
]


def hints(run) -> list[str]:
    if not run.is_final or run.status == Run.Status.SUCCESS:
        return []
    return [text for needle, text in HINTS if run.lines.filter(text__contains=needle).exists()]


def hint_for(text: str):
    """Erster passender Lösungshinweis zu einer einzelnen Fehlermeldung, sonst None"""
    return next((hint for needle, hint in HINTS if needle in text), None)
