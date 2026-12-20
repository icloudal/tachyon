from components import osv
from components.models import Scan

KEEP_SCANS = 30


def run_scan() -> Scan:
    try:
        report = osv.scan()
    except osv.SourceError as exc:
        scan = Scan.objects.create(ok=False, error=str(exc))
    else:
        scan = Scan.objects.create(ok=True, results=report)
    old = Scan.objects.values_list("pk", flat=True)[KEEP_SCANS:]
    Scan.objects.filter(pk__in=list(old)).delete()
    return scan


def latest_ok() -> Scan | None:
    return Scan.objects.filter(ok=True).first()
