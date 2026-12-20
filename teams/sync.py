"""Teammitgliedschaften aus den Gruppen des Identity Providers abgleichen (bei jeder SSO- oder LDAP-Anmeldung).

Nur Mitgliedschaften mit Herkunft «aus der Gruppe» werden angelegt oder entfernt; von Hand gepflegte bleiben."""

from django.db import transaction

from audit.record import record

from .models import Team, TeamMember


def normalize(groups) -> set[str]:
    if isinstance(groups, str):
        groups = [groups]
    return {str(g).strip().lower() for g in (groups or []) if str(g).strip()}


def sync_user(user, groups, source: str) -> tuple[list[str], list[str]]:
    wanted = normalize(groups)
    added, removed = [], []
    with transaction.atomic():
        for team in Team.objects.exclude(sso_group=""):
            member = TeamMember.objects.filter(team=team, user=user).first()
            inside = team.sso_group.strip().lower() in wanted
            if inside and member is None:
                TeamMember.objects.create(team=team, user=user, source=TeamMember.Source.SYNC)
                added.append(team.name)
            elif not inside and member is not None and member.source == TeamMember.Source.SYNC:
                member.delete()
                removed.append(team.name)
    if added or removed:
        record(
            "team.sync",
            actor=user,
            target=user.get_username(),
            data={"source": source, "added": added, "removed": removed},
        )
    return added, removed
