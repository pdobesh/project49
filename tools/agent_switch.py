"""Switch the agent on or off through the kill switch parameter (Phase 7, decision L3).

    python -m tools.agent_switch on     --operator-profile <name>
    python -m tools.agent_switch off    --operator-profile <name>
    python -m tools.agent_switch status --operator-profile <name>

Owner only (decision SF2). The switch is the SSM String parameter `/rl/agent/enabled`: `true` is on,
`false` is off, and anything else, or a value that cannot be read, counts as off (the live tool answers
"agent disabled", not retryable). The profile has no default and must be named on the command line, so
the deny rules on the profile names in .claude/settings.json always apply; it is the profile of the
drill operator role of Brief 7, which may write this one parameter.

Before a write the tool checks that the profile's account is RL_ACCOUNT_ID of drills/local.env. It does
not write when the switch already has the wanted value. After a write it reads the value back and fails
unless it is what it set. `status` prints `on`, `off` or `unknown` (unreadable, or not `true`/`false`).
Nothing in the output holds the account ID.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from tools import canary_sweep as cs

SWITCH = "/rl/agent/enabled"
SWITCH_ON, SWITCH_OFF = "true", "false"  # String values of Brief 7 (PLAN.md, section 2); anything else is off
WANTED = {"on": SWITCH_ON, "off": SWITCH_OFF}


class SwitchError(Exception):
    pass


class AgentSwitch:
    def __init__(self, aws: cs.Aws, env: dict):
        self.aws, self.env = aws, env

    def check_account(self) -> None:
        if self.aws.account() != self.env["RL_ACCOUNT_ID"]:
            raise SwitchError("the profile's account is not RL_ACCOUNT_ID of drills/local.env: nothing changed")

    def read(self) -> str | None:
        """The raw value, or None when it cannot be read."""
        try:
            return self.aws.call("ssm", "get-parameter", "--name", SWITCH)["Parameter"]["Value"]
        except (cs.SweepError, KeyError, TypeError, ValueError):
            return None

    def state(self) -> str:
        value = self.read()
        return {SWITCH_ON: "on", SWITCH_OFF: "off"}.get(value, "unknown")

    def change(self, action: str) -> bool:
        """Set the switch; returns True when it already had the value and nothing was written."""
        self.check_account()
        wanted = WANTED[action]
        if self.read() == wanted:
            return True
        self.aws.call("ssm", "put-parameter", "--name", SWITCH, "--value", wanted, "--type", "String", "--overwrite")
        after = self.read()
        if after != wanted:
            raise SwitchError(f"after {action} {SWITCH} reads {after!r}, not {wanted!r}: check it by hand")
        return False


def main(argv: list[str] | None = None, aws: cs.Aws | None = None) -> int:
    # No abbreviations: the deny rule in .claude/settings.json matches the literal `--operator-profile`.
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0], allow_abbrev=False)
    parser.add_argument("action", choices=["on", "off", "status"])
    parser.add_argument("--operator-profile", required=True, help="required: the drill operator's profile (Brief 7)")
    parser.add_argument("--local-env", type=Path, default=cs.LOCAL_ENV)
    args = parser.parse_args(argv)
    try:
        if not args.operator_profile.strip():
            raise SwitchError("needs --operator-profile <name>")
        env = cs.read_local_env(args.local_env)
        switch = AgentSwitch(aws or cs.Aws(args.operator_profile, env["RL_REGION"]), env)
        if args.action == "status":
            switch.check_account()
            print(switch.state())
            return 0
        already = switch.change(args.action)
        print(f"{args.action}" + (" (already so)" if already else ""))
        return 0
    except (SwitchError, cs.SweepError) as exc:
        print(f"agent_switch: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
