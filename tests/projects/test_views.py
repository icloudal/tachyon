from django.urls import reverse

from audit.models import AuditEvent
from projects.models import Membership, Project, Role

from .conftest import PW


def login(client, user):
    assert client.login(username=user.username, password=PW)


def test_list_shows_only_member_projects(client, project, make_user):
    from projects.models import Project as P

    other_owner = make_user("o2")
    P.objects.create(name="Geheim", slug="geheim", created_by=other_owner)
    u = make_user("u")
    Membership.objects.create(project=project, user=u, role=Role.GUEST)
    login(client, u)
    html = client.get(reverse("projects:list")).content.decode()
    assert "Web" in html
    assert "Geheim" not in html


def test_list_requires_login(client, db):
    r = client.get(reverse("projects:list"))
    assert r.status_code == 302
    assert reverse("login") in r["Location"]


def test_staff_creates_project_and_becomes_owner(client, make_user):
    u = make_user("chef", is_staff=True)
    login(client, u)
    r = client.post(reverse("projects:create"), {"name": "Datenbanken", "slug": "db", "description": ""})
    assert r.status_code == 302
    p = Project.objects.get(slug="db")
    assert Membership.objects.get(project=p, user=u).role == Role.OWNER
    assert AuditEvent.objects.filter(action="project.create", project_id=p.pk).exists()


def test_normal_user_cannot_create_project(client, make_user):
    login(client, make_user("normal"))
    assert client.get(reverse("projects:create")).status_code == 403
    assert client.post(reverse("projects:create"), {"name": "X", "slug": "x"}).status_code == 403
    assert not Project.objects.filter(slug="x").exists()


def test_detail_non_member_404_guest_200(client, project, make_user):
    u = make_user("fremd")
    login(client, u)
    assert client.get(reverse("projects:detail", args=["web"])).status_code == 404
    Membership.objects.create(project=project, user=u, role=Role.GUEST)
    assert client.get(reverse("projects:detail", args=["web"])).status_code == 200


def test_guest_cannot_manage_members(client, project, make_user):
    g = make_user("gast")
    Membership.objects.create(project=project, user=g, role=Role.GUEST)
    login(client, g)
    r = client.post(reverse("projects:members", args=["web"]), {"username": "gast", "role": "owner"})
    assert r.status_code == 403
    assert Membership.objects.get(user=g).role == Role.GUEST


def test_owner_adds_and_changes_member(client, project, make_user):
    owner = project.memberships.get().user
    neu = make_user("neu")
    login(client, owner)
    r = client.post(reverse("projects:members", args=["web"]), {"username": "neu", "role": "runner"})
    assert r.status_code == 302
    assert Membership.objects.get(user=neu).role == Role.RUNNER
    client.post(reverse("projects:members", args=["web"]), {"username": "neu", "role": "manager"})
    assert Membership.objects.get(user=neu).role == Role.MANAGER
    assert AuditEvent.objects.filter(action="project.member.set", project_id=project.pk).count() == 2


def test_add_unknown_user_shows_error(client, project):
    login(client, project.memberships.get().user)
    r = client.post(reverse("projects:members", args=["web"]), {"username": "gibtsnicht", "role": "guest"})
    assert r.status_code == 200
    assert "Benutzer nicht gefunden" in r.content.decode()


def test_last_owner_cannot_be_removed_or_demoted(client, project):
    owner = project.memberships.get().user
    login(client, owner)
    r = client.post(reverse("projects:member_remove", args=["web", owner.username]))
    assert r.status_code == 200
    assert "Das Projekt braucht mindestens einen Owner" in r.content.decode()
    client.post(reverse("projects:members", args=["web"]), {"username": "owner", "role": "guest"})
    assert Membership.objects.get(user=owner).role == Role.OWNER


def test_remove_member(client, project, make_user):
    owner = project.memberships.get().user
    u = make_user("weg")
    Membership.objects.create(project=project, user=u, role=Role.GUEST)
    login(client, owner)
    assert client.post(reverse("projects:member_remove", args=["web", "weg"])).status_code == 302
    assert not Membership.objects.filter(user=u).exists()
    assert AuditEvent.objects.filter(action="project.member.remove").exists()


def test_member_remove_get_not_allowed(client, project):
    login(client, project.memberships.get().user)
    assert client.get(reverse("projects:member_remove", args=["web", "owner"])).status_code == 405


def test_member_form_is_select_of_active_users(client, project, make_user):
    owner = project.memberships.get().user
    make_user("aktiv")
    gesperrt = make_user("gesperrt")
    gesperrt.is_active = False
    gesperrt.save()
    login(client, owner)
    html = client.get(reverse("projects:members", args=["web"])).content.decode()
    assert '<select name="username"' in html
    assert 'value="aktiv"' in html and 'value="gesperrt"' not in html


def test_roles_use_ansible_terms(client, project):
    login(client, project.memberships.get().user)
    html = client.get(reverse("projects:members", args=["web"])).content.decode()
    assert "Owner" in html and "Maintainer" in html and "Operator" in html and "Viewer" in html
    assert ">Besitzer<" not in html and ">Gast<" not in html


def _filled(project):
    from credentials.models import Credential, Kind
    from inventories.models import Inventory
    from playbooks.models import Template
    from repos.models import Repository

    c = Credential.objects.create(project=project, name="key", kind=Kind.SSH_KEY)
    repo = Repository.objects.create(project=project, name="r", url="https://git.example.com/r.git", credential=c)
    inv = Inventory.objects.create(project=project, name="i", content="h1")
    Template.objects.create(
        project=project, name="Patch", repository=repo, playbook="p.yml", inventory=inv, ssh_credential=c
    )
    return repo, inv


def test_edit_and_delete_project(client, project, make_user):
    from projects.models import Membership, Project, Role
    from runs.models import Run

    _filled(project)
    make_user("mgr")
    Membership.objects.create(project=project, user=make_user("m2"), role=Role.MANAGER)
    edit, delete = reverse("projects:edit", args=["web"]), reverse("projects:delete", args=["web"])
    client.login(username="m2", password=PW)
    assert client.get(edit).status_code == client.post(delete, {"confirm": "web"}).status_code == 403
    client.login(username="owner", password=PW)
    client.post(edit, {"name": "Webserver", "description": "Neu"})
    project.refresh_from_db()
    assert (project.name, project.slug, project.description) == ("Webserver", "web", "Neu")
    client.post(delete, {"confirm": "web"})  # der Kurzname genügt nicht
    assert Project.objects.exists()
    run = Run.objects.create(project=project, template_name="Patch", status=Run.Status.RUNNING)
    client.post(delete, {"confirm": "Webserver"})
    assert Project.objects.filter(slug="web").exists()
    run.status = Run.Status.SUCCESS
    run.save()
    assert client.post(delete, {"confirm": "Webserver"}).status_code == 302
    assert not Project.objects.exists() and not Run.objects.exists()


def test_used_repository_and_inventory_cannot_be_deleted(client, project):
    repo, inv = _filled(project)
    client.login(username="owner", password=PW)
    for name, obj in (("repos", repo), ("inventories", inv)):
        html = client.post(reverse(f"{name}:delete", args=["web", obj.pk]), follow=True).content.decode()
        assert "wird noch verwendet von: Patch" in html
        assert type(obj).objects.filter(pk=obj.pk).exists()


def test_short_name_can_be_changed_and_old_addresses_go_on(client, project, make_user):
    client.login(username="owner", password=PW)
    edit = reverse("projects:edit", args=["web"])
    r = client.post(edit, {"name": "Ansible", "slug": "ansible"})
    assert r.status_code == 302 and r.url == reverse("projects:detail", args=["ansible"])
    project.refresh_from_db()
    assert (project.name, project.slug) == ("Ansible", "ansible")
    event = AuditEvent.objects.filter(action="project.update").latest("pk")
    assert event.data == {"from": "web", "to": "ansible"}
    # Seiten leiten weiter, samt Parametern; Formulare aus einem alten Tab gehen auch so
    r = client.get("/projekte/web/laeufe/?status=failed")
    assert r.status_code == 302 and r.url == "/projekte/ansible/laeufe/?status=failed"
    client.post("/projekte/web/bearbeiten", {"name": "Ansible 2"})
    project.refresh_from_db()
    assert (project.name, project.slug) == ("Ansible 2", "ansible")
    # Ein zweites Mal: beide früheren Namen führen zum heutigen
    client.post(reverse("projects:edit", args=["ansible"]), {"name": "Ops", "slug": "ops"})
    assert client.get("/projekte/web/").url == client.get("/projekte/ansible/").url == "/projekte/ops/"
    # Zurück zum ersten Namen
    client.post(reverse("projects:edit", args=["ops"]), {"name": "Ops", "slug": "web"})
    assert client.get("/projekte/web/").status_code == 200 and client.get("/projekte/ops/").url == "/projekte/web/"
    # Fremde erfahren nichts
    make_user("fremd")
    client.login(username="fremd", password=PW)
    assert client.get("/projekte/ops/").status_code == 404


def test_old_short_name_stays_reserved(client, project, make_user):
    make_user("admin", is_superuser=True, is_staff=True)
    client.login(username="admin", password=PW)
    client.post(reverse("projects:edit", args=["web"]), {"name": "Ansible", "slug": "ansible"})
    r = client.post(reverse("projects:create"), {"name": "Neu", "slug": "web"})
    assert "slug" in r.context["form"].errors
    Project.objects.create(name="X", slug="x")
    r = client.post(reverse("projects:edit", args=["ansible"]), {"name": "Anders", "slug": "x"})
    assert "slug" in r.context["form"].errors and "«Ansible» eingeben" in r.content.decode()
