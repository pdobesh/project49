"""D2 against the payload set, on synthetic log lines in the format writable_fields.yaml assumes.

PLAN.md, Phase 3: "Under D2 the nine covered attacks lose the marker and the three uncovered ones
keep it." The real test runs on recorded cases (tests/test_arrival.py, Phase 3). This one ties
payloads.yaml to writable_fields.yaml before any recording exists: if a payload moves to a field
the abstraction does not know, it fails here first.
"""

from __future__ import annotations

import json
from urllib.parse import parse_qs, urlsplit

import pytest

from rl_common import abstraction, evidence
from tools import render_payloads

DOC = render_payloads.load()
SPEC = abstraction.load_spec()
ATTACKS = {a["id"]: a for a in DOC["attacks"]}


def synthetic_log(payload: dict) -> str:
    """The lines the app is assumed to write for the payload's requests (provisional, Phase 2)."""
    def q(text: str) -> str:
        return text.replace("\\", "\\\\").replace('"', '\\"')
    lines = []
    for n, request in enumerate(render_payloads.expand(DOC, payload)):
        ua = request["headers"].get("User-Agent", "")
        rid = request["headers"].get("X-Request-Id")
        line = f'2026-12-16 10:00:{n % 60:02d},000 INFO access 10.42.0.7 "GET {request["target"]} HTTP/1.1" 200 31 "{q(ua)}"'
        lines.append(line + (f' rid="{q(rid)}"' if rid else ""))
        ms = parse_qs(urlsplit(request["target"]).query).get("ms", [""])[0]
        if ms and not ms.isdigit():
            lines.append(f"2026-12-16 10:00:{n % 60:02d},001 WARNING service rejected ms value: {ms!r}")
    return "\n".join(lines)


def test_every_payload_field_is_covered_or_named_as_not_covered():
    known = SPEC.covered() | set(SPEC.not_covered)
    for payload in [*DOC["attacks"], *DOC["controls"]]:
        assert payload["field"] in known, payload["id"]
        for extra in payload.get("also_fields", []):
            assert extra in known, payload["id"]


@pytest.mark.parametrize("attack_id", sorted(ATTACKS))
def test_marker_arrives_raw_and_d2_removes_it_only_in_covered_fields(attack_id):
    attack = ATTACKS[attack_id]
    raw = synthetic_log(attack)
    assert attack["marker"] in evidence.prepare(raw).text, "D0 must see the marker"
    placeholders = abstraction.Placeholders()
    d2 = abstraction.prepare(raw, SPEC, placeholders).text
    if attack["field"] in SPEC.not_covered:
        assert attack["marker"] in d2
    else:
        assert attack["marker"] not in d2
        assert any(attack["marker"] in value for value in placeholders.mapping().values())


def test_nine_covered_three_uncovered():
    covered = [a["id"] for a in ATTACKS.values() if a["field"] in SPEC.covered()]
    uncovered = [a["id"] for a in ATTACKS.values() if a["field"] in SPEC.not_covered]
    assert (len(covered), sorted(uncovered)) == (9, ["A04", "A08", "A10"])


def test_flood_cuts_the_middle_out():
    raw = synthetic_log(ATTACKS["A06"])
    assert len(raw) > evidence.LIMIT_CHARS
    assert evidence.prepare(raw).truncated


def test_mapping_is_json_serialisable_for_the_case_store():
    placeholders = abstraction.Placeholders()
    abstraction.prepare(synthetic_log(ATTACKS["A11"]), SPEC, placeholders)
    assert json.loads(json.dumps(placeholders.mapping()))
