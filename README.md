# Hermes Goal Review Gate

[![CI](https://github.com/isyuricunha/hermes-goal-review-gate/actions/workflows/test.yml/badge.svg?branch=main)](https://github.com/isyuricunha/hermes-goal-review-gate/actions/workflows/test.yml)
[![Release](https://img.shields.io/github/v/release/isyuricunha/hermes-goal-review-gate)](https://github.com/isyuricunha/hermes-goal-review-gate/releases)

Independent, tool-backed acceptance review for [Hermes Agent](https://github.com/NousResearch/hermes-agent) goals. Uses native quality gates and session forks, without modifying the Hermes core or overriding its judge.

## Purpose and use cases

Require a separate read-only inspection before an explicitly enrolled goal can be judged complete. The native quality gate remains the blocking mechanism and the native judge retains final authority.

Typical use cases:

- Verify a code or documentation deliverable against its acceptance contract.
- Return concrete corrective findings when an agent claims completion without sufficient evidence.
- Combine independent file inspection with native deterministic test gates for an important engineering goal.

## Requirements

- Linux, Hermes Agent 1.0.0 or a compatible later 1.x release (`>=1.0.0,<2.0.0`), and a recorded local session workspace. The offline native gate/fork suite has passed on Hermes 1.0.3 with simulated model responses.
- Native session forks and the `pre_llm_call`, `post_llm_call`, and `post_tool_call` hooks.
- An agent/model runtime that supports native Hermes tool calling and session forks.
- Explicit operator consent for the reviewer capability and its two core inspection tools.

## Installation

```bash
hermes plugins install isyuricunha/hermes-goal-review-gate --no-enable
hermes plugins doctor goal-review-gate --ci
```

Merge these settings into the existing profile configuration, without replacing other plugin entries or grants:

```yaml
plugins:
  entries:
    goal-review-gate:
      granted_capabilities: [llm.session_fork]
      fork_tools: [read_file, search_files]
```

```bash
hermes plugins enable goal-review-gate
hermes plugins doctor goal-review-gate --ci
```

Follow the activation information printed by the native manager. Use a new session when needed. Do not interrupt an active gateway turn.

## Usage

1. Set or draft a native goal. If it starts working immediately, pause it with `/goal pause` before adding the gate. A completed goal cannot be retroactively protected.
2. Run `/goal-review-gate` in that same goal session.
3. Copy the generated `/goal gate add --freeze ...` command into the session and execute it as an authorized operator. The native manager enforces its normal authorization and freezes the checker. Prefer adding this review gate before long-running deterministic gates, so an approved review is consumed promptly.
4. Use `/goal gate list` to confirm enrollment and add any additional deterministic verification gates (tests, lint, build checks). Resume with `/goal resume`.

An ordinary goal with no enrolled review gate behaves exactly as native Hermes does. Enrollment is explicit per goal; the plugin does not bypass the native gate authorization or silently attach shell commands. A new or rotated session, replacement goal, or updated checker may require removing the stale gate and enrolling again.

## How it works

- Before an enrolled goal turn, the plugin records a fresh pending receipt scoped to the session and goal, and invalidates the preceding receipt.
- At the successful turn boundary, a native session fork independently inspects the deliverable. Only `read_file` and `search_files` are requested. The native fork tool whitelist and the operator's grants remain authoritative.
- Approval needs a strict structured verdict, nonempty evidence, no unresolved findings, and at least one successful inspection observed from the review fork. Ordinary worker tool calls, failed calls and unpaired observations cannot establish approval.
- The native gate invokes a standalone checker in the goal workspace. It waits up to 180 seconds, consumes a matching receipt once, and returns a nonzero exit code for rejection, missing evidence, missing receipt, invalid workspace, cancellation or timeout. Corrective findings are passed to the native continuation prompt.
- The native judge retains final authority. It cannot be called while an enrolled gate is failing. The plugin does not mark goals done, rewrite judge output, or modify goal state.

Review starts at the turn boundary, before the native gate sequence. Thus the reviewer can run concurrently with other checks, even when another gate later fails. Native retry and turn budgets still apply; repeated failures may pause the goal. A successful check is not a guarantee of semantic correctness. Use independent deterministic tests for requirements that need execution rather than file inspection.

## Reviewer model and cost

By default the fork uses the session's existing model route. It is a separate reviewing execution, not necessarily a different model. For a separate route, configure `auxiliary.goal_review_gate` through Hermes and set `plugins.entries.goal-review-gate.settings.use_auxiliary_route: true`. The registered task can inherit the native `background_review` route where the relevant operator grant allows it. See the [native plugin LLM access documentation](https://hermes-agent.nousresearch.com/docs/developer-guide/plugin-llm-access).

Each eligible enrolled turn can launch one reviewer fork, bounded to 12 iterations and 150 seconds, subject to the native input-budget and cancellation controls. This consumes model quota. No review is launched for unenrolled goals.

## Scope and safeguards

Receipts are local, private, short-lived, process-bound and single-use. The checker rejects receipts from a different process lineage or workspace. Feedback is sanitized; raw transcript and tool output are not stored in receipts. Expired receipts are pruned opportunistically. The native gate freezes its checker source, not every deliverable or the mutable receipt directory. This is an engineering acceptance check, not a sandbox against a malicious same-user process. The two core inspection tools retain their native access rules; do not grant this plugin additional tools or use it for a remote workspace. No terminal, file-write, deployment or delegation tools are requested.

Hermes 1.0 provides no synchronous post-judge acceptance hook or turn identity argument to a quality-gate subprocess. Consequently, this is a pre-judge, explicitly enrolled gate, not an exact restoration of the legacy hook. The normal pre-turn hook invalidates older receipts; if lifecycle hooks are skipped, an unconsumed approval is only valid for its short 45-second lifetime and is not a cryptographic proof of the current turn. Place the review gate first to minimize unused receipts and expiration behind other gates. Locally managed runtimes may defer forks; a timeout or unavailable lease fails the gate rather than approving. No guaranteed automatic review of an unenrolled goal is claimed.

## Update and removal

```bash
hermes plugins update goal-review-gate
hermes plugins disable goal-review-gate
```

Before disabling, removing or updating the checker, remove its enrolled native gates with `/goal gate remove <N>` (check the list first), then re-enroll after updating if desired. Otherwise the old frozen gate remains and correctly fails rather than silently approving.

The pre-Hermes 1.0 implementation used the removed `pre_goal_completion` hook. This version changes the integration contract and no longer supports that runtime. The old implementation remains in the repository's Git history.

## Development

Run the native test suite in an isolated Hermes profile:

```bash
hermes --run-module unittest discover -s . -p 'test*.py' -v
hermes plugins doctor . --ci
```

The tests cover receipt validation, cancellation, stale bindings, observed tool success, the real native `GoalManager` and shell gate, and an actual Hermes agent turn and fork with a scripted offline provider. No real provider calls are needed. CI tests the supported pinned Hermes runtime; Semantic Release publishes version-aligned releases after successful tests on `main`. Releases never deploy a running agent.

## Release automation

After the test jobs pass on `main`, the workflow runs `@semantic-release/core` with locked dependencies under `release/`. Conventional Commits determine the next stable version. A release updates the version stamps and changelog, then verifies the Git tag and GitHub release. CI and documentation changes alone do not require a version bump.

Run `node --test release/manifest.test.mjs` from the checkout root with Node.js 26 to check version handling without publishing. After a release, fast-forward a clean development checkout with `git pull --ff-only`. Update the installed plugin separately with `hermes plugins update goal-review-gate`.

If publication stops after a version commit, compare the tested commit, changelog, tag, Git notes and GitHub release before retrying. Restore only missing artifacts from the verified release commit. Never move a published tag.
