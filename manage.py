#!/usr/bin/env python
"""Verwaltungsbefehle von Tachyon"""

import os
import sys


def main() -> None:
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "tachyon.settings")
    from django.core.management import execute_from_command_line

    # Befehle, die in den Anleitungen stehen, fragen und melden auf Englisch (Quelltexte sind deutsch)
    if len(sys.argv) > 1 and sys.argv[1] in ("createsuperuser", "changepassword", "tachyon_backup", "tachyon_restore"):
        import django
        from django.utils import translation

        django.setup()
        translation.activate("en")

    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
