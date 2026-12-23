from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count
from django.http import HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from audit.record import record
from board.forms import CardForm, read_steps
from board.models import Board, Card, Comment
from projects.permissions import can, get_project_or_404
from runs.models import Run

DONE_SHOWN = 20
ICONS = {"ideas": "bulb", "todo": "list", "doing": "play", "done": "check"}
Column = Card.Column
HELP = {
    Column.IDEAS: gettext_lazy("Alles, was besser werden könnte. Noch ohne Entscheid"),
    Column.TODO: gettext_lazy("Beschlossen und bereit. Das Wichtigste steht oben"),
    Column.DOING: gettext_lazy("Möglichst wenige Karten gleichzeitig: zuerst abschliessen, dann Neues beginnen"),
    Column.DONE: gettext_lazy("Fertig und geprüft"),
}


@login_required
@require_GET
def board(request, slug):
    project = get_project_or_404(request.user, slug, "view")
    cards = project.cards.select_related("assignee", "template").annotate(talk=Count("comments"))
    cards = cards.order_by("position", "pk")  # mit Count gilt die Reihenfolge des Modells nicht
    groups: dict[str, list] = {c: [] for c in Column.values}
    for card in cards.exclude(column=Column.DONE):
        groups[card.column].append(card)
    done = cards.filter(column=Column.DONE)
    groups[Column.DONE] = list(done.order_by("-done_at", "-pk")[:DONE_SHOWN])
    counts = {c: len(v) for c, v in groups.items()} | {Column.DONE: done.count()}
    people = {c.assignee_id: c.assignee for cards in groups.values() for c in cards if c.assignee_id}
    settings = Board.objects.filter(project=project).first()
    return render(
        request,
        "board/board.html",
        {
            "project": project,
            "columns": [
                {
                    "key": key,
                    "label": Column(key).label,
                    "help": HELP[key],
                    "icon": ICONS[key],
                    "cards": groups[key],
                    "count": counts[key],
                    "hidden": counts[key] - len(groups[key]),
                }
                for key in Column.values
            ],
            "limit": settings.limit if settings else Board.LIMIT,
            "people": sorted(people.values(), key=lambda u: (u != request.user, str(u).lower())),
            "may_edit": can(request.user, project, "run"),
            "may_limit": can(request.user, project, "edit"),
        },
    )


@login_required
@require_POST
def set_limit(request, slug):
    """Wie viele Karten gleichzeitig in Arbeit sein dürfen"""
    project = get_project_or_404(request.user, slug, "edit")
    value = request.POST.get("limit", "")
    if not value.isdecimal() or int(value) > 99:
        return HttpResponseBadRequest()
    Board.objects.update_or_create(project=project, defaults={"limit": int(value)})
    record("board.limit", actor=request.user, project=project, data={"limit": int(value)}, request=request)
    return redirect("board:board", slug=slug)


@login_required
@require_POST
def quick_add(request, slug):
    """Neue Karte nur mit Titel, direkt in der Spalte"""
    project = get_project_or_404(request.user, slug, "run")
    title, column = request.POST.get("title", "").strip(), request.POST.get("column")
    if column not in Column.values:
        return HttpResponseBadRequest()
    if title:
        card = Card(project=project, title=title[:150], created_by=request.user, column=column)
        with transaction.atomic():
            card.place(column)
            card.save()
            record("card.create", actor=request.user, project=project, target=card.title, request=request)
    return redirect("board:board", slug=slug)


def _from_run(request, project) -> dict:
    """Vorausgefüllte Karte zu einem Job (Knopf auf der Job-Seite)"""
    pk = request.GET.get("job", "")
    run = Run.objects.filter(project=project, pk=pk).first() if pk.isdecimal() and len(pk) < 18 else None
    if run is None:
        return {}
    title = _("%(name)s: Job #%(n)s prüfen") % {"name": run.template_name, "n": run.pk}
    return {"title": title[:150], "template": run.template_id, "column": Column.TODO, "run": run}


@login_required
@require_http_methods(["GET", "POST"])
def card_edit(request, slug, pk=None):
    project = get_project_or_404(request.user, slug, "run")
    card = get_object_or_404(Card, pk=pk, project=project) if pk else None
    initial = {} if card else _from_run(request, project)
    run = card.run if card else initial.pop("run", None)
    old = card.column if card else None
    form = CardForm(request.POST or None, instance=card, project=project, initial=initial)
    if request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        obj.steps = read_steps(request.POST)
        column = obj.column
        if card is None:
            obj.project, obj.created_by, obj.run = project, request.user, run
        with transaction.atomic():
            if column != old:
                obj.column = old or column
                obj.place(column)
            obj.save()
            record(
                "card.update" if card else "card.create",
                actor=request.user,
                project=project,
                target=obj.title,
                data={"column": column},
                request=request,
            )
        return redirect("board:board", slug=slug)
    steps = read_steps(request.POST) if request.method == "POST" else card.steps if card else []
    context = {"project": project, "form": form, "card": card, "run": run, "steps": steps}
    if card:
        context["comments"] = card.comments.select_related("author")
    return render(request, "board/edit.html", context)


@login_required
@require_POST
def comment_add(request, slug, pk):
    project = get_project_or_404(request.user, slug, "run")
    card = get_object_or_404(Card, pk=pk, project=project)
    if text := request.POST.get("text", "").strip()[:2000]:
        card.comments.create(author=request.user, text=text)
    return redirect(reverse("board:edit", args=[slug, pk]) + "#kommentare")


@login_required
@require_POST
def comment_delete(request, slug, pk, comment):
    """Nur die eigenen"""
    project = get_project_or_404(request.user, slug, "run")
    get_object_or_404(Comment, pk=comment, card=pk, card__project=project, author=request.user).delete()
    return redirect(reverse("board:edit", args=[slug, pk]) + "#kommentare")


@login_required
@require_POST
def move(request, slug, pk):
    """Ziehen (JavaScript, Antwort 204) oder Pfeilknöpfe (zurück zum Board)"""
    project = get_project_or_404(request.user, slug, "run")
    column, before, step = (request.POST.get(k, "") for k in ("column", "before", "dir"))
    if column not in Column.values and step not in ("back", "next"):
        return HttpResponseBadRequest()
    with transaction.atomic():
        card = get_object_or_404(Card.objects.select_for_update(), pk=pk, project=project)
        old = card.column
        if step:
            keys = Column.values
            column = keys[min(max(keys.index(old) + (1 if step == "next" else -1), 0), len(keys) - 1)]
        card.place(column, int(before) if before.isdecimal() else None)
        card.save(update_fields=["column", "position", "moved_at", "done_at"])
        if old != column:
            record(
                "card.move",
                actor=request.user,
                project=project,
                target=card.title,
                data={"from": old, "to": column},
                request=request,
            )
    if request.headers.get("X-Requested-With") == "fetch":
        return HttpResponse(status=204)
    return redirect("board:board", slug=slug)


@login_required
@require_POST
def card_delete(request, slug, pk):
    project = get_project_or_404(request.user, slug, "run")
    card = get_object_or_404(Card, pk=pk, project=project)
    title = card.title
    card.delete()
    record("card.delete", actor=request.user, project=project, target=title, request=request)
    messages.success(request, _("Karte «%(title)s» gelöscht") % {"title": title})
    return redirect("board:board", slug=slug)
