"""Anleitung neben dem Formular: Schritte zu jedem Backup-Ziel. Menünamen stehen so, wie der Anbieter sie zeigt"""

from django.utils.translation import gettext_lazy as _

from backups.models import BackupTarget, kind_text

K = BackupTarget.Kind
SAVE = _("Speichern: Tachyon testet die Verbindung mit einer kleinen Datei")
STEPS = {
    K.AWS: [
        _("In S3 einen Bucket anlegen und die Region notieren. «Block all public access» bleibt an"),
        _("In IAM unter «Users» einen eigenen Benutzer anlegen, ohne Zugang zur Konsole"),
        _("Ihm nur diesen Bucket erlauben: s3:ListBucket, s3:GetObject, s3:PutObject und s3:DeleteObject"),
        _("Beim Benutzer unter «Security credentials» auf «Create access key» klicken"),
        _("Region, Bucket und beide Schlüssel hier eintragen. Das Secret zeigt AWS nur einmal"),
        SAVE,
    ],
    K.R2: [
        _("Im Dashboard «Storage & databases › R2» öffnen und mit «Create bucket» einen Bucket anlegen"),
        _(
            "Auf der R2-Seite rechts bei «Account Details» auf «Manage API Tokens», dann auf «Create Account API "
            "token» klicken. Die Tokens im Benutzerprofil passen nicht"
        ),
        _("«Object Read & Write» und «Apply to specific buckets only» wählen, nur diesen Bucket ankreuzen"),
        _("Access Key ID und Secret Access Key hier eintragen. Das Secret zeigt Cloudflare nur einmal"),
        _("Als Endpunkt die Adresse bei «Account Details › S3 API» kopieren"),
        SAVE,
    ],
    K.S3: [
        _("Beim Anbieter einen eigenen Bucket für Tachyon anlegen"),
        _("Einen Schlüssel erstellen, der nur diesen Bucket lesen, schreiben, auflisten und löschen darf"),
        _("Als Endpunkt nur Server und Port eintragen, ohne Bucket, z. B. https://s3.example.com:9000"),
        _("Bei einer internen CA deren Zertifikat unter «Weitere Optionen» einfügen"),
        SAVE,
    ],
    K.AZURE: [
        _("Im Storage Account unter «Containers» einen eigenen, privaten Container anlegen"),
        _("Beim Container auf «…» und «Generate SAS» klicken, Signing method «Account key» wählen"),
        _("Bei «Permissions» Read, Create, Write, Delete und List ankreuzen"),
        _("Ein Ablaufdatum wählen und im Kalender notieren: danach schlagen die Kopien fehl"),
        _("«Generate SAS token and URL» klicken und die «Blob SAS URL» hier einfügen. Azure zeigt sie nur einmal"),
        SAVE,
    ],
    K.SFTP: [
        _("Auf dem Server einen eigenen Benutzer und einen Ordner für die Backups anlegen"),
        _("Der Benutzer braucht Schreibrechte in diesem Ordner, sonst nichts"),
        _("Server, Benutzer und Passwort eintragen, oder einen privaten SSH-Schlüssel ohne Passphrase"),
        _("Den Ordner unter «Weitere Optionen» eintragen"),
        SAVE,
        _("Nach dem Speichern den Fingerprint vergleichen: ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub"),
    ],
    K.SMB: [
        _("Auf dem Windows-Server oder NAS einen Ordner freigeben, z. B. als «backups»"),
        _("Einen eigenen Benutzer anlegen und ihm «Ändern» geben, auf der Freigabe und auf dem Ordner"),
        _("Bei Server nur Name oder IP eintragen, bei Freigabe nur «backups», nicht \\\\server\\backups"),
        _("Benutzer in einer Domäne als DOMÄNE\\benutzer eintragen"),
        _("Port 445 muss von Tachyon zum Server offen sein"),
        SAVE,
    ],
}
LINKS = {
    K.AWS: "https://docs.aws.amazon.com/IAM/latest/UserGuide/id_users_create",
    K.R2: "https://developers.cloudflare.com/r2/api/tokens/",
    K.AZURE: "https://learn.microsoft.com/azure/storage/blobs/blob-containers-portal",
}


def guides(chosen: str) -> list[dict]:
    return [
        {
            "kind": k.value,
            "name": kind_text(k)[0],
            "steps": STEPS[k],
            "link": LINKS.get(k, ""),
            "shown": k.value == chosen,
        }
        for k in K
    ]
