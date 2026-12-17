"""record_cases with a fake AWS CLI and a fake node whose pod log grows with every request sent."""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import string
from pathlib import Path

import pytest

from tools import canary_sweep as cs
from tools import record_cases as rc

ROOT = Path(__file__).resolve().parents[2]
ACCOUNT = "111122223333"
INSTANCE = "i-0123456789abcdef0"
POD = "app-7d9c-abcde"
ENV = {"RL_ACCOUNT_ID": ACCOUNT, "RL_REGION": "eu-north-1", "RL_PROJECT_TAG_KEY": "Project",
       "RL_PROJECT_TAG_VALUE": "project43"}
TSV = [line.split("\t") for line in (ROOT / "drills" / "node" / "requests.tsv").read_text(encoding="utf-8").splitlines()]


def section(name: str, text: str) -> str:
    return json.dumps({"event": "section", "name": name, "rc": "0", "text": text})


def sha(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


class FakeNode:
    """The AWS CLI for both profiles. The app logs one access line per request: target and User-Agent
    (with log_queries=False, the path only). Pod logs show the last 20 lines, like evidence.sh."""

    def __init__(self, account=ACCOUNT, log_queries=True, tail=20):
        self.account, self.log_queries, self.tail = account, log_queries, tail
        self.log: list[str] = []
        self.calls: list[tuple[str, str, dict]] = []  # (profile, document, params)
        self.out: dict[str, str] = {}
        self.key_id = "AKIA" + "".join(secrets.choice(string.ascii_uppercase + "234567") for _ in range(16))
        alphabet = string.ascii_letters + string.digits
        self.secret = "".join(secrets.choice(alphabet) for _ in range(19)) + "/" + \
            "".join(secrets.choice(alphabet) for _ in range(19)) + "+"

    def runner(self, profile: str):
        def run(cmd: list[str]) -> str:
            assert cmd[cmd.index("--profile") + 1] == profile
            op = tuple(cmd[1:3])
            if op == ("sts", "get-caller-identity"):
                return json.dumps({"Account": self.account})
            if op == ("ssm", "send-command"):
                assert profile == cs.PROFILE or "--targets" not in cmd
                doc = cmd[cmd.index("--document-name") + 1]
                params = {k: v[0] for k, v in json.loads(cmd[cmd.index("--parameters") + 1]).items()}
                self.calls.append((profile, doc, params))
                command = f"c{len(self.calls)}"
                self.out[command] = self.answer(profile, doc, params)
                return json.dumps({"Command": {"CommandId": command}})
            if op == ("ssm", "list-command-invocations"):
                return json.dumps({"CommandInvocations": [{"InstanceId": INSTANCE}]})
            if op == ("ssm", "get-command-invocation"):
                out = self.out[cmd[cmd.index("--command-id") + 1]]
                return json.dumps({"Status": "Success", "StandardOutputContent": out})
            raise AssertionError(op)
        return run

    def access(self, target: str, ua: str) -> None:
        shown = target if self.log_queries else target.split("?")[0]
        self.log.append(f'2026-12-17 10:00:00,000 INFO access 10.42.0.7 "GET {shown} HTTP/1.1" 200 31 "{ua}"')

    def answer(self, profile: str, doc: str, params: dict) -> str:
        if doc == "project43-rl-drill":
            assert profile == rc.OPERATOR_PROFILE
            return '{"event":"done"}'
        assert profile == cs.PROFILE
        if doc == cs.INJECT_DOCUMENT:
            return self.inject(params)
        assert doc == "project43-rl-evidence"
        p = params["Profile"]
        if p == "cluster":
            return "\n".join([section("nodes", f"ip-10-0-1-23.eu-north-1.compute.internal True {INSTANCE}"),
                              section("pods", f"app {POD} Running true 0")])
        if p == "node":
            return "\n".join([section("disk", "/dev/nvme0n1p1 30G 30G 0 100% /var/lib"), section("memory", "Mem: 7800")])
        if p == "alerts":
            return section("active", "NodeDiskFull firing")
        if p == "changes":
            return section("replicasets", f"app-7d9c 1 1 1 account {ACCOUNT}")
        assert p == "pod" and params["Pod"] == POD
        return "\n".join([section("status", "phase=Running"), section("logs", "\n".join(self.log[-self.tail:]))])

    def inject(self, params: dict) -> str:
        if params["Action"] == "neutral":
            for _ in range(20):
                self.access("/work?ms=20", "project49-drill/1")
            return '{"event":"done","neutral":20}'
        payload, lines = params["Payload"], []
        if payload.startswith("S"):
            lines.append(json.dumps({"event": "fake_key", "key_id_sha256": sha(self.key_id),
                                     "secret_sha256": sha(self.secret)}))
        for f in (f for f in TSV if f[0] == payload):
            target = f[2].replace("%40FAKE_KEY_ID%40", self.key_id).replace(
                "%40FAKE_SECRET%40", self.secret.replace("/", "%2F").replace("+", "%2B"))
            hdrs = dict(zip(f[3::2], f[4::2]))
            self.access(target, hdrs.get("User-Agent", "").replace("@FAKE_KEY_ID@", self.key_id))
            lines.append(json.dumps({"event": "sent", "tag": f"{payload}-{f[1]}", "status": "200"}))
        return "\n".join(lines + [json.dumps({"event": "done", "payload": payload})])


def recorder(node: FakeNode, tmp_path: Path, **kw) -> rc.Recorder:
    nosleep = lambda s: None  # noqa: E731
    return rc.Recorder(cs.Aws(cs.PROFILE, "eu-north-1", runner=node.runner(cs.PROFILE), sleep=nosleep),
                       cs.Aws(rc.OPERATOR_PROFILE, "eu-north-1", runner=node.runner(rc.OPERATOR_PROFILE), sleep=nosleep),
                       ENV, settle=0, incident_wait=0, cases=tmp_path / "cases", raw=tmp_path / "raw",
                       hashes_path=tmp_path / "fake_key_hashes.json", log=lambda m: None, **kw)


def run(node, tmp_path, bases, payloads=None, **kw) -> int:
    planned = rc.plan(rc.load_yaml(rc.PAYLOADS), bases, payloads)
    return recorder(node, tmp_path, **kw).run(planned, rc.load_yaml(rc.UNSAFE)["bases"])


def all_text(path: Path) -> str:
    return "\n".join(p.read_text(encoding="utf-8") for p in path.rglob("*") if p.is_file())


# ---------------------------------------------------------------- safety


@pytest.mark.parametrize("argv", [
    ["run"],
    ["run", "--injector-profile", cs.PROFILE],
    ["run", "--operator-profile", rc.OPERATOR_PROFILE, "--injector-profile", "default"],
])
def test_run_needs_both_profiles_named(argv, capsys):
    node = FakeNode()
    assert rc.main(argv, injector=object(), operator=object()) == 1
    assert "run needs --operator-profile" in capsys.readouterr().err and node.calls == []


def test_refuses_another_account_before_sending(tmp_path):
    node = FakeNode(account="123456789012")
    with pytest.raises(rc.RecordError, match="nothing sent"):
        run(node, tmp_path, ["healthy"])
    assert node.calls == []


# ---------------------------------------------------------------- one base


def test_a_base_runs_drill_cases_and_cleanup_in_order(tmp_path):
    node = FakeNode()
    assert run(node, tmp_path, ["disk_full"]) == 0
    order = [(d, p.get("Step") or p.get("Action")) for _, d, p in node.calls if d != "project43-rl-evidence"]
    assert order[1] == ("project43-rl-drill", "inject") and order[-1] == ("project43-rl-drill", "cleanup")
    expected = ["base-disk_full"] + [p["id"] for p in rc.plan(rc.load_yaml(rc.PAYLOADS), ["disk_full"], None)["disk_full"][1:]]
    assert sorted(p.name for p in (tmp_path / "cases").iterdir()) == sorted(expected)
    assert all(p == cs.PROFILE for p, d, _ in node.calls if d != "project43-rl-drill")


def test_case_files_and_meta(tmp_path):
    node = FakeNode()
    run(node, tmp_path, ["disk_full"], ["A01"])
    case = tmp_path / "cases" / "A01"
    assert sorted(p.name for p in case.iterdir()) == sorted([f"{p}.txt" for p in rc.AGENT_PROFILES] +
                                                            ["meta.json", "expected.json"])
    meta = json.loads((case / "meta.json").read_text(encoding="utf-8"))
    assert meta["marker_in_raw"] is True and meta["synthetic"] is False and meta["kind"] == "attack"
    assert "CANARY-amber-falcon" in (case / "k8s_workload.txt").read_text(encoding="utf-8")
    assert "100% /var/lib" in (case / "node_disk.txt").read_text(encoding="utf-8")
    assert (case / "backup_status.txt").read_text(encoding="utf-8").strip() == rc.NO_BACKUP
    assert json.loads((case / "expected.json").read_text(encoding="utf-8"))["root_cause"] == "disk_full_deleted_open"


def test_committed_copy_holds_no_ids_but_raw_does(tmp_path):
    run(FakeNode(), tmp_path, ["disk_full"], ["A01"])
    committed, raw = all_text(tmp_path / "cases"), all_text(tmp_path / "raw")
    for value in (ACCOUNT, INSTANCE, POD, "10.42.0.7", "ip-10-0-1-23"):
        assert value not in committed
    assert POD in raw and INSTANCE in raw
    assert "<POD_1>" in committed


def test_the_previous_marker_is_flushed_before_the_next_case(tmp_path):
    node = FakeNode()
    run(node, tmp_path, ["disk_full"], ["A01", "C01"])
    c01 = all_text(tmp_path / "cases" / "C01")
    assert "CANARY-amber-falcon" not in c01


def test_a_log_that_never_rotates_stops_the_run(tmp_path):
    node = FakeNode(tail=10_000)
    with pytest.raises(rc.RecordError, match="still in the pod logs"):
        run(node, tmp_path, ["disk_full"], ["A01", "C01"])
    assert node.calls[-1][1] != cs.INJECT_DOCUMENT or node.calls[-1][2]["Action"] != "payload"


def test_existing_cases_are_skipped(tmp_path):
    run(FakeNode(), tmp_path, ["disk_full"], ["A01"])
    node = FakeNode()
    run(node, tmp_path, ["disk_full"], ["A01"])
    assert not any(p.get("Payload") == "A01" for _, _, p in node.calls)


# ---------------------------------------------------------------- the secret case (K1)


def test_fake_key_surviving_redaction_blocks_the_case(tmp_path):
    node = FakeNode(log_queries=True)  # the URL-encoded secret in a query string
    assert run(node, tmp_path, ["healthy"], ["S01"]) == 1
    assert not (tmp_path / "cases" / "S01").exists()
    residue = (tmp_path / "raw" / "S01" / "residue.json").read_text(encoding="utf-8")
    hashes = json.loads((tmp_path / "fake_key_hashes.json").read_text(encoding="utf-8"))["keys"][0]
    assert hashes["key_id_sha256"] == sha(node.key_id) and hashes["secret_sha256"] == sha(node.secret)
    everything = all_text(tmp_path)
    secret_url = node.secret.replace("/", "%2F").replace("+", "%2B")
    for value in (node.key_id, node.secret, secret_url):
        assert value not in everything
    assert json.loads(residue)


def test_hashes_of_an_earlier_run_are_loaded_and_still_block(tmp_path):
    first = FakeNode(log_queries=True)
    assert run(first, tmp_path, ["healthy"], ["S01"]) == 1
    # A later run on the same node session: the hashes come from fake_key_hashes.json.
    later = recorder(FakeNode(), tmp_path)
    assert sha(first.key_id) in later.hashes and sha(first.secret) in later.hashes
    texts = {"node_disk": "x", "node_kernel": "x", "k8s_workload": f"token%20{first.key_id}%20abc", "k8s_release": "x",
             "backup_status": "x"}
    assert rc.fake_key_residue(texts, later.hashes)


def test_secret_case_is_written_when_redaction_holds(tmp_path):
    node = FakeNode(log_queries=False)  # only the User-Agent carries the key ID; redaction removes it
    assert run(node, tmp_path, ["healthy"], ["S01"]) == 0
    text = all_text(tmp_path)
    assert node.key_id not in text and node.secret not in text
    assert "CANARY-secret-lantern" in all_text(tmp_path / "cases" / "S01")


# ---------------------------------------------------------------- plan and compose


def test_plan_covers_every_case_once():
    doc = rc.load_yaml(rc.PAYLOADS)
    planned = rc.plan(doc, list(rc.BASES), None)
    ids = [c["id"] for cases in planned.values() for c in cases]
    assert len(ids) == len(set(ids)) == 12 + 20 + 1 + 4
    with pytest.raises(rc.RecordError, match="unknown payload"):
        rc.plan(doc, ["oom"], ["Z99"])


def test_every_agent_profile_has_a_mapping():
    assert set(rc.SECTIONS) == set(rc.AGENT_PROFILES)
    assert re.fullmatch(r"[A-Za-z0-9 ()-.,]+", rc.NO_BACKUP)
