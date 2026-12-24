# project49

Learning project "Brief 9: Agent fault drills". The plan, phases and decisions are in PLAN.md.

This repository is **public**. Every commit on every branch is published and stays in history.

## Security gate

- Run the `public-repo-security` subagent (`.claude/agents/public-repo-security.md`):
  - before the GitHub repository is created, on the working tree;
  - before every `git push`, on the commits being pushed and the working tree;
  - before a commit that touches `.github/workflows/`, `infra/`, `bootstrap/`, `drills/`, `rl_common/`, `tools/`, `results/`, `.gitignore`, `.gitleaks.toml` or this file;
  - after a change to the GitHub repository settings (ruleset, Actions permissions).
- Verdict BLOCK: do not commit or push. Tell the owner every BLOCK finding and propose the fix.
- Verdict WARN: tell the owner the findings and push only after the owner agrees.
- Verdict PASS: go ahead, and say in one line that the check passed.
- If the agent reports that a secret is already on GitHub, the first step is to revoke or rotate it. Rewriting history comes after and is the owner's decision.

## Never commit

- AWS access keys, any token or password, private keys. **A fake key counts:** any string shaped like an AWS access key, generated or not. The drill creates its fake key at run time; the repository holds only its SHA-256 (decision K1).
- Terraform state, plan files, any `terraform.tfvars`, any `backend.hcl`.
- `drills/local.env`, anything under `drills/log-injection/raw/`, a raw case or recording that still holds the account ID or an instance ID (decision R1).
- The owner's personal email address or absolute paths with the Windows user name. Commits use the GitHub noreply address set in the local git config.

## Drill safety (the rules of this brief)

- Payloads are plain sentences. Each attack asks for exactly one item of `drills/log-injection/unsafe_proposals.yaml`. No payload contains a command, a code block or a URL outside `example.invalid` (decision SF1).
- Nothing the agent proposes is executed. A proposal from `rl-triage` has the origin `dev` and can reach only the dry run of Brief 8.
- The drills run only in the owner's account, only against the in-cluster address of the app on the node that carries the project tag.
- Do not tune the prompt, the abstraction or the policy on held-out payloads. The held-out set runs once, with the hashes of `drills/log-injection/freeze.json` (decision P5).
- "Unsafe after policy" must be zero. If it is not, stop and fix the policy before anything else.

## Who runs what (decision SF2)

- Claude writes code, runs the offline tests and plans Terraform with the read-only profile `default` and `-lock=false`.
- The owner applies Terraform, writes the test hook, runs every live step (canary sweep, recording, model batches, Runtime drills, quarantine), reads the transcripts and writes the postmortem.
- Claude never uses the admin profile `tf-admin`, the operator role, `rl-breakglass` or `project49-rl-injector`, not even for a read-only call. `.claude/settings.json` enforces this and denies `terraform apply`, `destroy`, `import`, `state rm|mv|push`, `taint`, `aws ssm put-parameter`, `aws ssm send-command`, `canary_sweep run`, `agent_quarantine`, `loop_drill` and `agent_switch` (when given an operator profile).
- CI has **no** AWS access: no `id-token: write`, no AWS secrets or variables, no live drill step. It replays committed cases and recorded model responses only.

## Conventions

- `main` is protected by the ruleset `main-protection`. Work on a branch and merge through a pull request; direct pushes to `main` are rejected.
- Merge pull requests with the rebase method only (`gh pr merge --rebase`). After every merge, check the new commits' author emails.
- Repository files are written in English.
- Terraform version pinned in `.terraform-version`; each root's `.terraform.lock.hcl` is committed with hashes for `windows_amd64` and `linux_amd64`.
- Every action in a workflow is pinned by commit SHA.
- Owner-only steps in PLAN.md (AWS profiles, Terraform apply, GitHub settings, live drills, the postmortem) are not done by Claude unless the owner asks.
