"""Callback: collects the facts from setup/gather_facts per host and writes them into a JSON file at the end

Only active if the job template has "Store facts" (TACHYON_FACTS_FILE set)"""

import json
import os

from ansible.plugins.callback import CallbackBase

DOCUMENTATION = """
name: tachyon_facts
type: aggregate
short_description: Collect facts for Tachyon
description: Writes the collected facts per host to TACHYON_FACTS_FILE
"""

FACT_ACTIONS = {"setup", "ansible.builtin.setup", "gather_facts", "ansible.builtin.gather_facts"}


class CallbackModule(CallbackBase):
    CALLBACK_VERSION = 2.0
    CALLBACK_TYPE = "aggregate"
    CALLBACK_NAME = "tachyon_facts"
    CALLBACK_NEEDS_ENABLED = True

    def __init__(self):
        super().__init__()
        self._facts: dict[str, dict] = {}

    def v2_runner_on_ok(self, result):
        if getattr(result._task, "action", "") not in FACT_ACTIONS:
            return
        facts = result._result.get("ansible_facts")
        if isinstance(facts, dict):
            self._facts.setdefault(result._host.get_name(), {}).update(facts)

    def v2_playbook_on_stats(self, stats):
        path = os.environ.get("TACHYON_FACTS_FILE")
        if not path or not self._facts:
            return
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(self._facts, fh, default=str)
