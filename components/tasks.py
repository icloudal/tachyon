from celery import shared_task

from audit.record import record
from components.service import run_scan


@shared_task(name="components.scan")
def scheduled_scan() -> bool:
    scan = run_scan()
    record("components.checked", data={"ok": scan.ok, "vulns": scan.vuln_total, "auto": True})
    return scan.ok
