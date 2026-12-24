"""Guide next to the form: steps for each backup target. Menu names are written the way the provider shows them"""

from django.utils.translation import gettext_lazy as _

from backups.models import BackupTarget, kind_text

K = BackupTarget.Kind
SAVE = _("Save: Tachyon tests the connection with a small file")
STEPS = {
    K.AWS: [
        _("Create a bucket in S3 and note its region. Leave “Block all public access” on"),
        _("In IAM under “Users”, create a separate user without console access"),
        _("Allow it only this bucket: s3:ListBucket, s3:GetObject, s3:PutObject and s3:DeleteObject"),
        _("At the user, under “Security credentials”, click “Create access key”"),
        _("Enter region, bucket and both keys here. AWS shows the secret only once"),
        SAVE,
    ],
    K.R2: [
        _("In the dashboard open “Storage & databases › R2” and create a bucket with “Create bucket”"),
        _(
            "On the R2 page, on the right under “Account Details”, click “Manage API Tokens”, then “Create "
            "Account API token”. The tokens in the user profile do not work here"
        ),
        _("Choose “Object Read & Write” and “Apply to specific buckets only”, and tick only this bucket"),
        _("Enter the Access Key ID and Secret Access Key here. Cloudflare shows the secret only once"),
        _("Copy the address at “Account Details › S3 API” as the endpoint"),
        SAVE,
    ],
    K.S3: [
        _("Create a separate bucket for Tachyon at the provider"),
        _("Create a key that may only read, write, list and delete in this bucket"),
        _("Enter only server and port as the endpoint, without the bucket, e.g. https://s3.example.com:9000"),
        _("With an internal CA, paste its certificate under “More options”"),
        SAVE,
    ],
    K.AZURE: [
        _("In the storage account under “Containers”, create a separate private container"),
        _("At the container click “…” and “Generate SAS”, and choose the signing method “Account key”"),
        _("Under “Permissions” tick Read, Create, Write, Delete and List"),
        _("Choose an expiry date and note it in your calendar: after it the copies fail"),
        _("Click “Generate SAS token and URL” and paste the “Blob SAS URL” here. Azure shows it only once"),
        SAVE,
    ],
    K.SFTP: [
        _("On the server, create a separate user and a folder for the backups"),
        _("The user needs write access to this folder and nothing else"),
        _("Enter server, user and password, or a private SSH key without a passphrase"),
        _("Enter the folder under “More options”"),
        SAVE,
        _("After saving, compare the fingerprint: ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub"),
    ],
    K.SMB: [
        _("Share a folder on the Windows server or NAS, e.g. as “backups”"),
        _("Create a separate user and give it “Change/Modify”, on the share and on the folder"),
        _("For the server enter only the name or IP, for the share only “backups”, not \\\\server\\backups"),
        _("Enter a domain user as DOMAIN\\user"),
        _("Port 445 must be open from Tachyon to the server"),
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
