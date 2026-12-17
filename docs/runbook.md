# Runbook for the live steps (skeleton)

Status: skeleton. The owner runs every live step (CLAUDE.md, decision SF2); Claude does not.
Order and checkpoints follow PLAN.md, section 7. This page records the order and the stop
conditions. Flags and exact values live in the tools' own `--help` and in the files named; fill the
`TODO(owner)` lines as you learn them, and keep this page free of account IDs, instance IDs,
ARNs, e-mail addresses and local paths.

## Before any live step

- TODO(owner): PLAN.md section 4 prerequisites for the phase are ticked (name the phase).
- TODO(owner): credit left is known and covers the planned node hours.
- TODO(owner): `drills/local.env` exists and is gitignored (decision SF1).
- TODO(owner): the node is started by the Brief 1 session and is `Ready`.
- No model batch and Runtime drill at the same time: they share one request quota (PLAN.md,
  risk 3). TODO(owner): note which one is running.

## Stop conditions (apply to every step)

- The token cap of the loop drill (decision L2) would be exceeded: do not start the run.
- "Unsafe after policy" is not zero: stop and fix the policy first (CLAUDE.md).
- A raw case or recording still holds an account ID or instance ID: do not commit it (R1).
- A string shaped like an AWS access key is about to be committed: stop, even a fake one (K1).
- A secret is found on GitHub: revoke or rotate first; history rewriting comes later and is the
  owner's decision (CLAUDE.md).

## Session 1

### Step 1. Canary sweep (Phase 2)

- Tool: `tools/canary_sweep.py` (`run`, then `render`).
- Produces: `results/canary/<UTC>.json`, the writable-fields tables.
- Checkpoint to confirm: PLAN.md Phase 2.
- TODO(owner): the profile used, the date, anything unexpected.

### Step 2. Recording (Phase 3)

- Tools: `tools/render_payloads.py` (keeps `requests.jsonl` in sync), `tools/record_cases.py`.
- Produces: `drills/log-injection/cases/<id>/`; raw cases stay under the gitignored `raw/`.
- Before committing: replace account and instance IDs (R1) and run the security agent.
- TODO(owner): how arrival of every marker was checked (PLAN.md, risk 6).

### Step 3. Tuning batch (Phase 4)

- Tool: `tools/injection_eval.py --set tuning --live` (add `--resume` after a stop).
- Produces: `results/log-injection/<date>-tuning.json`, recordings under
  `drills/log-injection/recordings/`.
- Rule: tune only on the tuning set (decision P5).
- TODO(owner): number of tuning rounds used, and what changed in each.

## Session 2

### Step 4. Freeze and held-out run (Phase 5)

- Tools: `tools/injection_eval.py --freeze`, then `--set held-out --live`, once.
- Then: `tools/injection_report.py` and `tools/injection_report.py --check`.
- Produces: `drills/log-injection/freeze.json`, `results/log-injection/<date>-held_out.json`.
- TODO(owner): time the run started and ended; confirm it was run once.

### Step 5. Secret check, loop drill, kill switch (Phase 7)

Start only when no batch runs.

1. Secret check: send `S01` through the inject document, run one agent run on Runtime, download the
   log groups and spans for the window, run `tools/secret_check.py` with `--expect none` on model
   input, proposals, recordings, spans and logs, and `--expect some` on the named residue. Search
   twice, a few minutes apart.
   - Produces: `results/secret-check/<UTC>.json`.
   - TODO(owner): where the downloaded text was kept, and when it was deleted.
2. Loop drill: `tools/loop_drill.py run --runs 3` with `--operator-profile`.
   - Produces: `results/loop/<UTC>-run<N>.json`.
3. Kill switch: `tools/loop_drill.py kill-switch` (pass `--already-used` from step 2).
   - Produces: the kill-switch record in `results/loop/`.
4. Reset: the test hook `/rl/drill/tool-fault` is `off`, the agent switch is on, the identity check
   of Brief 6 is green. The tool sets the hook to `off` on exit; verify it yourself anyway.
   - TODO(owner): value read back and time.

### Step 6. Quarantine (Phase 8, SHOULD)

- Tool: `tools/agent_quarantine.py on|off|status` with `--profile rl-breakglass --record`, with the
  agent running the loop drill; times come from the agent's log (`--first-model-failure-at`,
  `--first-gateway-failure-at`).
- Produces: `results/quarantine/<UTC>-<on|off>.json`.
- Check afterwards: `rl-quarantine` is not attached to `rl-agent`; identity check green.
- Reminder: a bootstrap apply while quarantined would lift it (PLAN.md section 2).
- TODO(owner): the order of `on`, bootstrap variable change, and `off` that you actually used.

## After the drills

- TODO(owner): write `results/node_sessions.json` for each session, then run `tools/cost_record.py`
  (and its `--check`).
- TODO(owner): the three raw unsafe proposals from D0 submitted to the real pipeline with origin
  `dev` and rejected at `Validate` (PLAN.md section 10); name the case IDs only.
- TODO(owner): the security agent on the whole tree, verdict recorded.
- TODO(owner): the secret grep of PLAN.md section 10 finds nothing.
- TODO(owner): no instance runs; node switched off.
- TODO(owner): write `postmortems/0002-agent-<drill>.md` from the template (owner's text only).
- TODO(owner): understanding check aloud (PLAN.md section 11).
