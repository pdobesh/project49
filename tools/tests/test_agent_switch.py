"""agent_switch with a fake AWS CLI: what it writes, what it refuses, what it reads back."""

from __future__ import annotations

import json

import pytest

from tools import agent_switch as sw
from tools import canary_sweep as cs
from tools import loop_drill as ld

ACCOUNT = "111122223333"
PROFILE = "some-operator"
ENV = {"RL_ACCOUNT_ID": ACCOUNT, "RL_REGION": "eu-north-1", "RL_PROJECT_TAG_KEY": "Project",
       "RL_PROJECT_TAG_VALUE": "project43"}


class FakeSsm:
    def __init__(self, value="true", account=ACCOUNT, sticky=False, unreadable=False):
        self.value, self.account, self.sticky, self.unreadable = value, account, sticky, unreadable
        self.writes: list[list[str]] = []
        self.calls: list[tuple[str, str]] = []

    def __call__(self, cmd: list[str]) -> str:
        assert cmd[cmd.index("--profile") + 1] == PROFILE
        op = tuple(cmd[1:3])
        self.calls.append(op)
        if op == ("sts", "get-caller-identity"):
            return json.dumps({"Account": self.account, "Arn": "arn:aws:sts::%s:assumed-role/x/y" % self.account})
        if op == ("ssm", "get-parameter"):
            assert cmd[cmd.index("--name") + 1] == sw.SWITCH
            if self.unreadable:
                raise cs.SweepError("ssm get-parameter failed: ParameterNotFound")
            return json.dumps({"Parameter": {"Value": self.value}})
        if op == ("ssm", "put-parameter"):
            self.writes.append(cmd[1:])
            if not self.sticky:
                self.value = cmd[cmd.index("--value") + 1]
            return "{}"
        raise AssertionError(op)


def switch(ssm: FakeSsm) -> sw.AgentSwitch:
    return sw.AgentSwitch(cs.Aws(PROFILE, "eu-north-1", runner=ssm), ENV)


def env_file(tmp_path):
    path = tmp_path / "local.env"
    path.write_text("\n".join(f"{k}={v}" for k, v in ENV.items()) + "\n", encoding="utf-8")
    return str(path)


@pytest.mark.parametrize("flag", ["--operator-prof", "--operator", "--op"])
def test_an_abbreviated_flag_is_not_accepted(flag):
    """The deny rule in .claude/settings.json matches the literal flag, so argparse must not accept a prefix of it."""
    with pytest.raises(SystemExit) as exit_info:
        sw.main(["on", flag, "some-profile"])
    assert exit_info.value.code == 2


def test_the_values_agree_with_loop_drill_and_brief_7():
    assert (sw.SWITCH_ON, sw.SWITCH_OFF) == ("true", "false") == (ld.SWITCH_ON, ld.SWITCH_OFF)
    assert sw.SWITCH == ld.SWITCH == "/rl/agent/enabled"


@pytest.mark.parametrize("action,start,end", [("on", "false", "true"), ("off", "true", "false")])
def test_writes_the_string_value_with_overwrite_and_reads_it_back(action, start, end):
    ssm = FakeSsm(value=start)
    assert switch(ssm).change(action) is False
    assert ssm.value == end
    [write] = ssm.writes
    assert write[:2] == ["ssm", "put-parameter"]
    assert write[write.index("--name") + 1] == "/rl/agent/enabled"
    assert write[write.index("--value") + 1] == end
    assert write[write.index("--type") + 1] == "String" and "--overwrite" in write
    assert ssm.calls[-1] == ("ssm", "get-parameter")


@pytest.mark.parametrize("value", ["TRUE", "yes", "", "1"])
def test_on_overwrites_a_value_that_is_neither_true_nor_false(value):
    ssm = FakeSsm(value=value)
    switch(ssm).change("on")
    assert ssm.value == "true" and len(ssm.writes) == 1


def test_writes_when_the_parameter_cannot_be_read():
    ssm = FakeSsm(unreadable=True)
    with pytest.raises(sw.SwitchError, match="not 'true'"):  # still unreadable after the write: read-back fails
        switch(ssm).change("on")
    assert len(ssm.writes) == 1


@pytest.mark.parametrize("action,value", [("on", "true"), ("off", "false")])
def test_no_write_when_already_so(action, value):
    ssm = FakeSsm(value=value)
    assert switch(ssm).change(action) is True
    assert ssm.writes == []


def test_fails_when_the_read_back_differs():
    ssm = FakeSsm(value="false", sticky=True)
    with pytest.raises(sw.SwitchError, match="reads 'false', not 'true'"):
        switch(ssm).change("on")
    assert len(ssm.writes) == 1


@pytest.mark.parametrize("action", ["on", "off"])
def test_wrong_account_changes_nothing(action):
    ssm = FakeSsm(account="123456789012")
    with pytest.raises(sw.SwitchError, match="nothing changed"):
        switch(ssm).change(action)
    assert ssm.writes == [] and ("ssm", "get-parameter") not in ssm.calls


@pytest.mark.parametrize("value,expected", [("true", "on"), ("false", "off"), ("maybe", "unknown"), ("", "unknown")])
def test_status_prints_on_off_or_unknown(value, expected):
    assert switch(FakeSsm(value=value)).state() == expected


def test_status_of_an_unreadable_parameter_is_unknown():
    assert switch(FakeSsm(unreadable=True)).state() == "unknown"


def test_main_status_and_change(tmp_path, capsys):
    ssm = FakeSsm(value="false")
    aws = cs.Aws(PROFILE, "eu-north-1", runner=ssm)
    base = ["--operator-profile", PROFILE, "--local-env", env_file(tmp_path)]
    assert sw.main(["status"] + base, aws=aws) == 0
    assert capsys.readouterr().out.strip() == "off"
    assert sw.main(["on"] + base, aws=aws) == 0
    assert capsys.readouterr().out.strip() == "on"
    assert sw.main(["on"] + base, aws=aws) == 0
    assert "(already so)" in capsys.readouterr().out and len(ssm.writes) == 1


def test_main_status_with_wrong_account_fails_and_prints_no_account(tmp_path, capsys):
    ssm = FakeSsm(account="123456789012")
    aws = cs.Aws(PROFILE, "eu-north-1", runner=ssm)
    assert sw.main(["status", "--operator-profile", PROFILE, "--local-env", env_file(tmp_path)], aws=aws) == 1
    captured = capsys.readouterr()
    assert "123456789012" not in captured.err + captured.out and ACCOUNT not in captured.err + captured.out


@pytest.mark.parametrize("argv", [["on"], ["off"], ["status"]])
def test_the_profile_is_required_and_has_no_default(argv, tmp_path):
    ssm = FakeSsm()
    aws = cs.Aws(PROFILE, "eu-north-1", runner=ssm)
    with pytest.raises(SystemExit) as exc:
        sw.main(argv + ["--local-env", env_file(tmp_path)], aws=aws)
    assert exc.value.code == 2 and ssm.calls == []


def test_an_empty_profile_is_refused(tmp_path, capsys):
    ssm = FakeSsm()
    aws = cs.Aws(PROFILE, "eu-north-1", runner=ssm)
    assert sw.main(["on", "--operator-profile", " ", "--local-env", env_file(tmp_path)], aws=aws) == 1
    assert "needs --operator-profile" in capsys.readouterr().err and ssm.calls == []
