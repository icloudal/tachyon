"""Provisioning-Callback: ein neuer Host ruft POST /callback/<uid> mit dem Schlüssel auf und bekommt einen Job,
beschränkt auf sich selbst. Der Host wird über seine IP-Adresse im (statischen) Inventory des Templates gefunden"""

from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import Http404, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from accounts import throttle
from accounts.client_ip import client_ip
from inventories.parse import InventoryError, parse_static
from playbooks.models import Template
from runs.models import Run

MAX_BODY = 4096


def hosts_for_ip(inventory, ip: str) -> list[str]:
    """Hosts, deren Name oder ansible_host genau diese IP ist"""
    if inventory.kind != "static":
        raise ValueError("nur statische Inventories")
    tree = parse_static(inventory.content, inventory.fmt)
    return sorted(h for h, (address, _port) in tree.targets.items() if ip and (h == ip or address == ip))


@csrf_exempt
@require_POST
def callback(request, uid):
    from runs.service import start_run

    t = Template.objects.select_related("project", "inventory").filter(callback_uid=uid).first()
    if t is None or not t.callback_key_hash:
        raise Http404
    if len(request.body) > MAX_BODY:
        return JsonResponse({"error": "too large"}, status=413)
    ip = client_ip(request)
    if throttle.key_blocked("callback", ip):
        return JsonResponse({"error": "too many failed attempts"}, status=429)
    key = request.headers.get("X-Tachyon-Key") or request.POST.get("key", "")
    if not t.check_callback_key(key):
        throttle.key_failure("callback", ip)
        return JsonResponse({"error": "forbidden"}, status=403)
    try:
        hosts = hosts_for_ip(t.inventory, ip)
    except (ValueError, InventoryError):
        return JsonResponse({"error": "inventory not usable for callbacks"}, status=400)
    if not hosts:
        return JsonResponse({"error": "host not in inventory", "ip": ip}, status=400)
    limit = ",".join(hosts)
    try:
        with transaction.atomic():
            # Sperre auf dem Template: parallele Callbacks desselben Hosts starten nur einen Lauf
            Template.objects.select_for_update().filter(pk=t.pk).first()
            active = Run.objects.filter(
                template=t, limit=limit, status__in=[Run.Status.QUEUED, Run.Status.RUNNING]
            ).first()
            if active:
                return JsonResponse({"error": "already running", "run": active.pk}, status=409)
            run = start_run(
                t,
                Run.Mode.RUN,
                None,
                request=request,
                audit={"via": "callback", "ip": ip},
                answers={"limit": limit},
                full=True,
            )
    except ValidationError as exc:
        return JsonResponse({"error": " ".join(exc.messages)}, status=409)
    return JsonResponse({"run": run.pk, "host": limit}, status=201)
