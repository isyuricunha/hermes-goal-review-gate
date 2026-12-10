# Goal Review Gate compatibility

This legacy plugin depends on a synchronous `pre_goal_completion` hook that is not present in Hermes 1.0.0. It must remain disabled on that runtime. Neither `pre_verify` nor the auxiliary-call observer hooks are equivalent: they cannot veto the native judge's DONE transition. Native `/goal gate add <command>` provides deterministic verification, and `/review` provides explicit independent review, but neither automatically reproduces this plugin's acceptance review. Do not enable this plugin until a supported synchronous acceptance hook exists. The legacy review code and tests are preserved.

The manifest rejects Hermes 1.x until an equivalent hook is verified and the version constraint can be revised. Registration also refuses any older build that lacks the synchronous hook.

## Installation (legacy runtimes only)

Do not install or enable this extension on Hermes 1.0 or newer. On an older runtime that explicitly exposes the synchronous `pre_goal_completion` hook, install it disabled first and verify compatibility:

```bash
hermes plugins install isyuricunha/hermes-goal-review-gate --no-enable
hermes plugins doctor goal-review-gate --ci
```

Enable with `hermes plugins enable goal-review-gate` only if the compatibility check succeeds and the native completion hook is supported. The version constraint alone does not guarantee support on an older build.

## Update and removal

```bash
hermes plugins update goal-review-gate
hermes plugins disable goal-review-gate
```

## Releases

[![CI](https://github.com/isyuricunha/hermes-goal-review-gate/actions/workflows/test.yml/badge.svg?branch=main)](https://github.com/isyuricunha/hermes-goal-review-gate/actions/workflows/test.yml) [![Release](https://img.shields.io/github/v/release/isyuricunha/hermes-goal-review-gate)](https://github.com/isyuricunha/hermes-goal-review-gate/releases)

CI runs offline regression tests against a pinned Hermes runtime. Semantic Release maintains version stamps and the changelog after successful tests on `main`. Releases do not deploy to a running agent.
