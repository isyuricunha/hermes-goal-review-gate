# Changelog

<!-- version list -->

## v2.0.0 (2026-12-10)

### Documentation

- Describe plugin purpose and practical use cases
  ([`d03c9de`](https://github.com/isyuricunha/hermes-goal-review-gate/commit/d03c9de28a601a98e0b75ca5ea03965ccf6d56e8))

- Document canonical plugin installation and updates
  ([#3](https://github.com/isyuricunha/hermes-goal-review-gate/pull/3),
  [`b743986`](https://github.com/isyuricunha/hermes-goal-review-gate/commit/b7439867b118214b7bc42a41477910a0bf254ed6))

### Features

- Use native goal gates and independent session forks
  ([`8dafd0c`](https://github.com/isyuricunha/hermes-goal-review-gate/commit/8dafd0ccacec93c7d0b4c1b838acf44ba0096f83))

### Breaking Changes

- Requires Hermes 1.x on Linux, explicit session-fork consent, read-only fork tool grants, and
  per-goal native gate enrollment. The legacy post-judge integration is no longer supported.


## v1.0.1

- Legacy independent goal acceptance review, with explicit Hermes runtime compatibility checks.
- Automated regression coverage and versioned release packaging.
