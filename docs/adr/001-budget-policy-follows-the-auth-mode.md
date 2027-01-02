# ADR-001: Budget policy follows the auth mode

**Status:** Proposed (2027-01-02)

## Context

The sdlc-foundry dispatcher in control reads its budget from the line repo's `.platform/dispatch.yml` (`budget.mode`
`plan` or `cost`, `usd_per_day`, `usd_per_month`, `tokens_per_day`). The install, not the line repo, knows how Claude is
paid for: `CASTLINE_CLAUDE_AUTH` is `subscription` or `api-key`, and an API-key install has a daily budget
(`CASTLINE_DAILY_BUDGET_USD`). When the two disagree, the dispatcher enforces the wrong limit: a dollar estimate stops a
subscription line, or an API-key line runs without its budget (spec 002, AC-002.6; system AC-001.17, AC-001.18). The
owner's repo is theirs to change; control must not commit to it (spec 002 non-goals).

## Decision

The install's Claude auth mode decides the budget policy; control compares the line repo's dispatch.yml budget with it before every claim, hands out nothing while they disagree, and never writes the policy file.

- The comparison reads only `cplat dispatch status --json` (`plan`, `cost.limit_usd`, `cost.month_limit_usd`,
  `tokens.limit`); control keeps no pace, limit or timer state.
- A subscription needs `plan` non-null and no daily, monthly or token cap; an API key needs `plan` null and
  `cost.limit_usd` equal to `CASTLINE_DAILY_BUDGET_USD`. An unknown auth mode never agrees.
- While they disagree, `POST /v1/slots/claim` answers 204 `budget policy does not match the install: run castline check`
  without running the claim command, status lists that hold, and `castline check` names the exact keys to set.
- Control may reuse one status read for at most 60 s, so a corrected policy on main takes effect within 2 minutes
  (60 s clone refresh plus 60 s reuse).

## Consequences

- Changing an install's auth mode is two steps, the install and the line repo's policy; the line stops in between
  with a reason that names the fix (spec 002 A3).
- Any later limit the dispatcher adds to `dispatch.yml` must be added to the comparison, or a subscription could be held
  by it unnoticed.
- Serving several line repos later needs one comparison per repo; the rule itself does not change.
