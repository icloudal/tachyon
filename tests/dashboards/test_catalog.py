"""Katalog nach Themen und Vorlagen für neue Dashboards"""

import pytest
from django.urls import reverse

from dashboards import catalog
from dashboards.widgets import CATALOG, MAX_WIDGETS
from tests.runs.conftest import PW, make_user, project  # noqa: F401
from tests.runs.test_views import tpl  # noqa: F401

pytestmark = pytest.mark.django_db


def test_every_widget_and_preset_has_a_topic_and_a_text():
    assert set(catalog.WIDGET_TOPICS) == set(CATALOG) - {"chart"}
    items = [e for g in catalog.groups() for e in g["items"]]
    assert len(items) == len(CATALOG) - 1 + len(catalog.PRESETS) and all(str(e["text"]) for e in items)
    assert len({str(p.title) for p in catalog.PRESETS}) == len(catalog.PRESETS) == len(catalog.BY_TITLE)


def test_catalog_options_survive_the_check():
    """clean_opts darf keine Voreinstellung umbiegen, sonst passt der Titel nicht zum Diagramm"""
    for p in catalog.PRESETS:
        assert catalog.query.clean_opts(p.opts) == p.opts, p.title


@pytest.mark.parametrize("key", [k for k in catalog.TEMPLATES if k != "empty"])
def test_templates_leave_no_gap(key):
    taken = set()
    for w in catalog.template_layout(key):
        r = 0
        while True:
            c = next(
                (
                    c
                    for c in range(13 - w["w"])
                    if not any((r + y, c + x) in taken for y in range(w["h"]) for x in range(w["w"]))
                ),
                None,
            )
            if c is not None:
                break
            r += 1
        taken |= {(r + y, c + x) for y in range(w["h"]) for x in range(w["w"])}
    assert len(taken) == 12 * (1 + max(y for y, _x in taken))
    assert len(catalog.template_layout(key)) <= MAX_WIDGETS


def test_choose_then_edit(client, tpl):  # noqa: F811
    client.login(username="owner", password=PW)
    url = reverse("dashboards:create")
    html = client.get(url).content.decode()
    assert all(f'href="?vorlage={k}"' in html for k in catalog.TEMPLATES) and 'id="dash-form"' not in html
    assert 'id="dash-form"' not in client.get(url + "?vorlage=gibtsnicht").content.decode()
    for key in catalog.TEMPLATES:
        html = client.get(url + f"?vorlage={key}").content.decode()
        grid = html.split('id="dash-grid"')[1]
        assert grid.count("data-min-w=") == len(catalog.template_layout(key)), key
    assert 'data-topic="errors"' in html and 'data-dash="fill"' in html
