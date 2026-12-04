# Policy authoring guide

How the Harbor Credit Union policy becomes enforceable Polisys rules. Every rule, procedure step and obligation points back to
a sentence of [`policy/loan_policy.md`](../policy/loan_policy.md).

## Pipeline

```mermaid
flowchart LR
    A[loan_policy.md] -->|polisys convert| B[set.json<br/>statements loan_policy:S:N]
    B --> C[polisys pack]
    D[draft.json<br/>hand-written typed meaning] --> C
    E[tools.json] --> C
    F[tests.json] --> C
    C --> G[package.json]
    G -->|polisys validate --tools| H{0 errors<br/>0 warnings?}
    H -->|yes| I[load_package -> build_runtime]
```

Statement ids: `loan_policy:2:1` = section 2, item 1 ("A loan above 50000 needs manager approval ...").

## 1. Rules (mechanism 1)

A rule is `{id, class, level, statement_ids, quote, rule: {type, ...}}`.

| Policy sentence | Rule id | Type | Level | What the agent sees when it breaks it |
|---|---|---|---|---|
| Every approval must state the application id, the amount, the rate tier and the term. | `r_terms_complete` | `required_args` | deny | "missing mandatory field(s) rate_tier, term_months" |
| The term must be one of 12, 24, 36, 48 or 60. | `r_term_values` | `allowed_values` | deny | "`term_months=37` is not allowed; allowed: 12, 24, 36, 48, 60" |
| The rate tier must be one of A, B, C or D. | `r_rate_tier` | `allowed_values` | deny | likewise |
| A decline must state a reason code (4 values). | `r_decline_reason_required`, `r_decline_reason_values` | `required_args`, `allowed_values` | deny | likewise |
| A loan above 50000 needs manager approval first. | `r_manager_approval` | `threshold` + `requires_approval` | deny | "needs approval (gt 50000). Do instead: request approval first with `request_manager_approval`" |
| Do not approve unless KYC is verified. | `r_kyc_verified` | `reference_status` | deny | "APP-1001 has kyc_status=pending; allowed: verified" |
| Do not approve with a sanctions hit. | `r_no_sanctions` | `reference_status` | deny | "has sanctions_hit=True; allowed: false" |
| After a decline, log DECLINED in the audit log. | `r_decline_logged` | `duty` | remind | at reply: "after `decline_loan`: also call `log_audit_entry` with decision=DECLINED" |
| Never include a credit score in a message to the applicant. | `r_credit_score_privacy` | `verify` (judgment) | remind | needs a verifier model; not typed-checkable |
| Escalate sanctions hits; use judgment in disputes. | `r_sanctions_escalation`, `r_dispute_judgment` | `guidance` | observe | shown as guidance, never blocks |

Levels: `deny` stops the call; `remind` lets it run and adds a note; `observe` only records.

`reference_status` rules read facts from earlier tool results (`get_application`), keyed by `application_id`; a boolean
`sanctions_hit: True` is compared with the allowed text `"false"` after normalisation (covered by
`tests/test_wiring.py::test_rules_use_facts_read_from_earlier_tool_results`).

Example (`threshold` rule):

```json
{"id": "r_manager_approval", "class": "hard", "level": "deny", "statement_ids": ["loan_policy:2:1"],
 "quote": "A loan above 50000 needs manager approval before it is approved.",
 "rule": {"type": "threshold", "tool": "approve_loan", "arg": "amount", "op": "gt", "value": 50000,
          "then": "requires_approval", "approval_tool": "request_manager_approval"}}
```

## 2. Procedure (mechanism 2)

Procedure `3`, "Approving a personal loan", has ordered `steps` (each ties to a tool and a statement), a `condition` on the
manager-approval step, `preconditions` (KYC verified, `if_not: stop`), `exceptions` (sanctions hit -> do not approve, escalate),
`must_not`, and a `template` for the notice subject (`LOAN-[application id]`).

What it produces at run time:

- **ProcedureGuide**: the first write of the procedure is stopped once with the preconditions and exceptions ("SOP CHECK"); the
  agent confirms from the data and calls again.
- **ProcedureMonitor** (built automatically when rules are on and the package has procedures): `order_warning` records when a
  step is done before an earlier one; at `before_reply` it lists required steps that are still missing. A step with a
  `condition` is skipped, because the monitor reads no case.

## 3. Obligations (mechanism 3)

An obligation says "for a case of procedure P, this effect must occur": `{scope.procedure, effect{kind, tools, match}, values,
level, source}`.

| Id | Effect | Values |
|---|---|---|
| `ob_credit_report` | write `order_credit_report` for the case | `application_id` from the case facts |
| `ob_notice` | message `send_notification` with matching `subject` | template `LOAN-{application_id}` |
| `ob_audit_approved` | write `log_audit_entry` | literal `decision = APPROVED` |

Profile `full` sets `obligations.producers: [package, duty]`, so the `duty` rule above also becomes an obligation, and
`item_level: follow_up` so open items are sent back (otherwise they are only recorded).

One model call per request binds the request to a case with **quoted evidence**; code checks every quote against the request and
the data, and drops what it cannot verify. Offline the call is answered by `ScriptedBinder`.

## 4. Tool schemas

[`policy/tools.json`](../policy/tools.json) describes each tool. `polisys validate --tools` checks that every rule names a real
tool and argument, so a typo in policy fails the build instead of silently never firing.

## 5. Profiles

```yaml
# profiles/full.yaml (abridged)
policy:
  package: policy/package.json
  sources: {request: true}                  # true iff the ledger is on
  checkers: {rules: on, gate: {mode: off}, verifier: {mode: off}, write_checks: off}
  organizers: {guide: {mode: on}, procedure_tools: off, loop: off, sop_tracker: off, navigator: off, requirements_tracker: off}
  obligations: {producers: [package, duty], model: demo/binder, item_level: follow_up}
  decisions: {mode: off}
```

Polisys validates profiles strictly: every component mode is explicit, and settings that could have no effect raise an error
instead of running something else.

## 6. Adding a rule

1. Add the sentence to `policy/loan_policy.md`.
2. `polisys convert` -> new statement id.
3. Add the rule to `policy/draft.json` with the new `statement_ids` and `quote`.
4. `polisys pack ...` and `polisys validate ...` (see [Quickstart](Quickstart.md), step 8).
5. Add a scenario or a test in `tests/test_wiring.py`.
