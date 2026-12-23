"""Kanban-Board pro Projekt"""

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from audit.models import AuditEvent
from board.models import Card
from projects.models import Membership, Role

from .conftest import PW

pytestmark = pytest.mark.django_db


@pytest.fixture
def anna(client, project, make_user):
    user = make_user("anna")
    Membership.objects.create(project=project, user=user, role=Role.RUNNER)
    client.login(username="anna", password=PW)
    return user


def url(name, *args):
    return reverse(f"board:{name}", args=["web", *args])


def add(project, title, column="todo", **kw):
    card = Card(project=project, title=title, column=column, **kw)
    card.place(column)
    card.save()
    return card


def order(project, column):
    return list(project.cards.filter(column=column).values_list("title", flat=True))


def test_quick_add_edit_and_delete(client, anna, project):
    assert client.post(url("quick"), {"title": " Backups prüfen ", "column": "ideas"}).status_code == 302
    card = Card.objects.get()
    assert (card.title, card.column, card.created_by) == ("Backups prüfen", "ideas", anna)
    data = {"title": "Backups testen", "text": "Restore", "column": "done", "priority": 1, "assignee": anna.pk,
            "due": "2026-12-01", "template": ""}  # fmt: skip
    assert client.post(url("edit", card.pk), data).status_code == 302
    card.refresh_from_db()
    assert card.column == "done" and card.done_at and card.assignee == anna and not card.is_late
    html = client.get(url("board")).content.decode()
    assert "Backups testen" in html and 'data-column="done"' in html
    assert client.post(url("delete", card.pk)).status_code == 302 and not Card.objects.exists()
    actions = set(AuditEvent.objects.filter(action__startswith="card.").values_list("action", flat=True))
    assert actions == {"card.create", "card.update", "card.delete"}


def test_move_keeps_the_order(client, anna, project):
    with_order = [add(project, t) for t in "ABC"]
    other = add(project, "X", "doing")
    r = client.post(
        url("move", other.pk), {"column": "todo", "before": with_order[1].pk}, HTTP_X_REQUESTED_WITH="fetch"
    )
    assert r.status_code == 204 and order(project, "todo") == ["A", "X", "B", "C"]
    assert client.post(url("move", other.pk), {"column": "todo"}).status_code == 302
    assert order(project, "todo") == ["A", "B", "C", "X"]
    shown = client.get(url("board")).context["columns"][1]["cards"]
    assert [c.title for c in shown] == ["A", "B", "C", "X"]
    client.post(url("move", with_order[2].pk), {"column": "todo", "before": with_order[0].pk})
    assert [c.title for c in client.get(url("board")).context["columns"][1]["cards"]] == ["C", "A", "B", "X"]
    client.post(url("move", other.pk), {"column": "done"})
    other.refresh_from_db()
    assert other.done_at is not None
    client.post(url("move", other.pk), {"column": "doing"})
    other.refresh_from_db()
    assert other.done_at is None
    assert client.post(url("move", other.pk), {"column": "weg"}).status_code == 400
    assert AuditEvent.objects.filter(action="card.move").count() == 3


def test_board_shows_people_labels_steps_and_late(client, anna, project):
    late = timezone.localdate() - timedelta(days=1)
    steps = [{"text": "a", "done": True}, {"text": "b", "done": False}]
    card = add(project, "Eigene Karte", "doing", assignee=anna, due=late, labels="windows", steps=steps)
    Card.objects.filter(pk=card.pk).update(moved_at=timezone.now() - timedelta(days=4))
    html = client.get(url("board")).content.decode()
    assert "kb-late" in html and "1/2" in html and 'data-label="windows"' in html and "4 Tage" in html
    assert f'data-who="{anna.pk}"' in html


def test_checklist_and_labels(client, anna, project):
    data = {"title": "x", "column": "todo", "priority": 2, "labels": "Windows, sql ,windows",
            "step": ["eins", " ", "drei"], "step_done": ["2"]}  # fmt: skip
    client.post(url("create"), data)
    card = Card.objects.get()
    assert card.labels == "windows, sql"
    assert card.steps == [{"text": "eins", "done": False}, {"text": "drei", "done": True}]
    # Fehler im Formular: die Checkliste bleibt stehen
    assert 'value="drei"' in client.post(url("edit", card.pk), data | {"title": ""}).content.decode()


def test_comments_only_own_can_be_deleted(client, anna, project, make_user):
    card = add(project, "x")
    client.post(url("comment", card.pk), {"text": " <b>Erledige ich</b> "})
    client.post(url("comment", card.pk), {"text": "  "})
    mine = card.comments.get()
    html = client.get(url("edit", card.pk)).content.decode()
    assert "&lt;b&gt;Erledige ich" in html and mine.author == anna
    other = card.comments.create(author=make_user("ben"), text="y")
    assert client.post(url("comment_delete", card.pk, other.pk)).status_code == 404
    assert client.post(url("comment_delete", card.pk, mine.pk)).status_code == 302
    assert list(card.comments.all()) == [other]


def test_limit_needs_edit_rights(client, anna, project):
    assert client.post(url("limit"), {"limit": 5}).status_code == 403
    Membership.objects.filter(user=anna).update(role=Role.MANAGER)
    assert client.get(url("board")).context["limit"] == 3
    assert client.post(url("limit"), {"limit": 5}).status_code == 302
    assert client.get(url("board")).context["limit"] == 5
    for bad in ("-1", "x", "100"):
        assert client.post(url("limit"), {"limit": bad}).status_code == 400


def test_arrows_stop_at_the_ends(client, anna, project):
    card = add(project, "x", "ideas")
    for step, column in (("back", "ideas"), ("next", "todo"), ("next", "doing"), ("next", "done"), ("next", "done")):
        assert client.post(url("move", card.pk), {"dir": step}).status_code == 302
        card.refresh_from_db()
        assert card.column == column


def test_guests_only_read_and_strangers_see_nothing(client, project, make_user):
    guest = make_user("gast")
    Membership.objects.create(project=project, user=guest, role=Role.GUEST)
    make_user("fremd")
    card = add(project, "Karte")
    client.login(username="gast", password=PW)
    html = client.get(url("board")).content.decode()
    assert "Karte" in html and "kb-move" not in html and "data-url=" not in html and url("create") not in html
    for name, args in (
        ("quick", ()),
        ("limit", ()),
        ("comment", (card.pk,)),
        ("move", (card.pk,)),
        ("delete", (card.pk,)),
        ("edit", (card.pk,)),
    ):
        assert client.post(url(name, *args), {"column": "done", "title": "x"}).status_code == 403
    client.login(username="fremd", password=PW)
    assert client.get(url("board")).status_code == 404


def test_only_members_can_be_assigned(client, anna, project, make_user):
    stranger = make_user("fremd")
    r = client.post(url("create"), {"title": "x", "column": "todo", "priority": 2, "assignee": stranger.pk})
    assert r.status_code == 200 and "assignee" in r.context["form"].errors


def test_card_of_another_project_is_not_reachable(client, anna, project):
    from projects.models import Project

    other = Project.objects.create(name="Andere", slug="andere", created_by=anna)
    card = add(other, "Geheim")
    assert client.get(url("edit", card.pk)).status_code == 404
    assert client.post(url("move", card.pk), {"column": "done"}).status_code == 404


def test_old_done_cards_are_counted_not_shown(client, anna, project):
    for n in range(23):
        add(project, f"Fertig {n}", "done")
    col = client.get(url("board")).context["columns"][-1]
    assert (len(col["cards"]), col["count"], col["hidden"]) == (20, 23, 3)


def test_card_from_a_job(client, anna, project):
    from inventories.models import Inventory
    from playbooks.models import Template
    from repos.models import Repository
    from runs.models import Run

    repo = Repository.objects.create(project=project, name="r", url="https://git.example.com/r.git")
    inv = Inventory.objects.create(project=project, name="i", content="h1")
    tpl = Template.objects.create(project=project, name="Patch", repository=repo, playbook="p.yml", inventory=inv)
    run = Run.objects.create(project=project, template=tpl, template_name="Patch", status=Run.Status.FAILED)
    link = url("create") + f"?job={run.pk}"
    assert link in client.get(reverse("runs:detail", args=["web", run.pk])).content.decode()
    form = client.get(link).context["form"]
    assert f"#{run.pk}" in form["title"].value() and form["template"].value() == tpl.pk
    client.post(link, {"title": "Patch prüfen", "column": "todo", "priority": 2, "template": tpl.pk})
    assert Card.objects.get().run == run
    assert client.get(url("create") + "?job=99999").context["run"] is None


def test_dashboard_widget(client, anna, project):
    import json

    from projects.models import Project

    today = timezone.localdate()
    add(project, "Ohne Termin", "ideas")
    add(project, "Bald", due=today + timedelta(days=2), assignee=anna)
    add(project, "Zu spät", "doing", due=today - timedelta(days=1))
    add(project, "Fertig", "done", due=today - timedelta(days=1))
    add(Project.objects.create(name="Fremd", slug="fremd", created_by=anna), "Geheim")
    html = client.post(reverse("dashboards:widget"), {"type": "cards", "opts": json.dumps({})}).content.decode()
    assert "Geheim" not in html and "Fertig" not in html
    assert html.index("Zu spät") < html.index("Bald") < html.index("Ohne Termin")
    assert "<b>3</b>" in html and '<b class="is-late">1</b>' in html
