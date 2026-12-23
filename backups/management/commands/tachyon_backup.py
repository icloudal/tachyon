from django.core.management.base import BaseCommand, CommandError

from audit.record import record
from backups import offsite, service


class Command(BaseCommand):
    help = "Create an encrypted backup, copy it to the backup targets and delete the oldest ones (for CronJob or cron)"

    def add_arguments(self, parser):
        parser.add_argument(
            "--if-due",
            action="store_true",
            help="Only if the configured time has been reached and there was no automatic backup today",
        )

    def handle(self, *args, **options):
        try:
            if options["if_due"]:
                info = offsite.tick()
                if info is None:
                    self.stdout.write("No backup due")
                    return
            else:
                info = service.create("automatisch")
                record("backup.created", target=info.name, data={"reason": "automatisch", "size": info.size})
                offsite.copy_all(info)
        except service.BackupError as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(f"Backup {info.name} created ({info.size} bytes)")
