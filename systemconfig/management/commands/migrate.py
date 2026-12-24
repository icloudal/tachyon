from django.core.management.commands import migrate
from django.db import connections

from tachyon.migration_names import align


class Command(migrate.Command):
    help = "Update the database, also if migration files were renamed since the last time"

    def handle(self, *args, **options):
        if not (options["plan"] or options["check_unapplied"]):
            align(connections[options["database"]])
        return super().handle(*args, **options)
