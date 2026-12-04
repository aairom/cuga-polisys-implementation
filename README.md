# CUGA Polisys demo: policy enforcement for a loan-desk agent

A runnable, offline, end-to-end demonstration of **[Polisys](https://github.com/cuga-project/polisys)** (the policy and SOP
adherence library of the CUGA project) enforcing a credit union's written loan policy on a tool-using agent.

Polisys is a **library that sits beside the agent**. It never calls a model to act, never calls a tool, and does not contain
the agent. The agent host calls Polisys at nine well-defined *hook* points; Polisys answers "block this call", "add this note",
or "you are not done yet". This repository shows all of that with real code:

| What you see | Where |
|---|---|
| A realistic policy, SOP and rule list (Harbor Credit Union personal loans) | [`policy/loan_policy.md`](policy/loan_policy.md) |
| The same policy compiled to the Polisys format (rules, procedure, obligations) | [`policy/draft.json`](policy/draft.json), [`policy/package.json`](policy/package.json) |
| A back-end with **no** policy of its own | [`loan_demo/backend.py`](loan_demo/backend.py) |
| The hook integration points, in ~100 lines | [`loan_demo/host.py`](loan_demo/host.py) |
| Four profiles: baseline, rules, procedures, full | [`profiles/`](profiles) |
| Six scenarios with deterministic agent mistakes | [`loan_demo/scenarios.py`](loan_demo/scenarios.py) |
| An independent oracle that judges what actually executed | [`loan_demo/oracle.py`](loan_demo/oracle.py) |
| Compliance and violation reports plus Polisys' own audit log | [`loan_demo/report.py`](loan_demo/report.py), `output/` |
| Optional: the same hooks in a real CUGA agent | [`loan_demo/cuga_integration.py`](loan_demo/cuga_integration.py) |
| Optional: an LLM-driven agent (llama.cpp, Ollama, any OpenAI-compatible server) | [`loan_demo/agents.py`](loan_demo/agents.py) |

## Result

Same six agent plans, same back-end, same oracle. Only the policy layer changes (output of `python run_demo.py`):

| Profile | Compliant runs | Violations that executed | Calls blocked | Send-backs |
|---|---|---|---|---|
| Baseline - no Polisys | 1 / 6 | **10** | 0 | 0 |
| Rules only | 6 / 6 | **0** | 4 | 3 |
| Rules + procedure guidance | 6 / 6 | **0** | 10 | 3 |
| Rules + procedures + obligation ledger | 6 / 6 | **0** | 10 | 2 |

The clean-case scenario (S6) is never blocked by the typed rules and never sent back, so the layer adds no false positives.

## Quick start

```bash
bash .bob/skills/python-env/scripts/setup_env.sh .     # uv + .venv (installs polisys from the pinned commit)
.venv/bin/python run_demo.py                            # all scenarios x all profiles, writes output/
bash scripts/run.sh                                     # same, but always uses .venv and repairs it if broken
bash scripts/doctor.sh                                  # diagnose and repair the environment
.venv/bin/python run_demo.py -s s4 -p full -v           # one scenario, full timeline
scripts/start.sh                                        # optional Streamlit viewer: http://localhost:8501
.venv/bin/python -m pytest -q                           # tests
```

More in [`Docs/Quickstart.md`](Docs/Quickstart.md).

## Architecture

```mermaid
flowchart LR
    subgraph Host["Agent host (owns the loop)"]
        A[Agent<br/>scripted, LLM or CUGA] -->|tool call| H[Hook registry]
        H -->|allowed| T[Tools]
        T --> B[(Loan back-end<br/>no policy)]
        T -->|result| H
        H -->|result + note| A
    end
    subgraph P["Polisys (library)"]
        direction TB
        R[Rule checks<br/>RuleSetHooks]
        G[Procedure guide +<br/>procedure monitor]
        L[Obligation ledger]
        AU[(audit.jsonl)]
    end
    PK[(Policy package<br/>policy/package.json)] --> P
    H <-->|"9 hooks"| P
    P --> AU
    B -.->|executed calls only| O[Independent oracle]
    AU --> RP[Compliance report]
    O --> RP
```

## Workflow of one request

```mermaid
sequenceDiagram
    participant U as User
    participant H as Host + hooks
    participant P as Polisys
    participant A as Agent
    participant B as Back-end
    U->>H: "Process APP-1004 and approve if qualified"
    H->>P: session_start, on_user_message
    loop until the agent replies
        H->>P: before_llm_call
        P-->>H: optional policy note
        H->>A: observation
        A-->>H: tool call
        H->>P: before_tool_call(tool, args)
        alt a rule is broken
            P-->>H: BLOCK + reason + what to do instead
            H->>A: the reason (tool did not run)
        else allowed
            H->>B: execute
            B-->>H: result
            H->>P: after_tool_call (note, bookkeeping)
            H->>A: result (+ note)
        end
    end
    A-->>H: final reply
    H->>P: before_reply
    alt work is still open
        P-->>H: "POLICY CHECK before you finish: ..." (max 2 times)
        H->>A: send back
    else complete
        H->>P: on_task_end
        H-->>U: reply
    end
```

## The three enforcement mechanisms

| Mechanism | What it does | Hook | Component | Example in this demo |
|---|---|---|---|---|
| **Rule checks** | Check each tool call against typed rules **before it runs**; a violation returns the reason and the fix | `before_tool_call` | `RuleSetHooks` | `approve_loan(amount=75000)` with no manager approval is blocked: "request approval first with `request_manager_approval`" |
| **Procedure guidance** | Walks the agent through a multi-step SOP: a one-time checkpoint with preconditions and exceptions, order warnings, and a list of required steps still missing | `before_tool_call`, `after_tool_call`, `before_reply` | `ProcedureGuide`, `ProcedureMonitor` | First `approve_loan` is stopped once with the SOP CHECK (KYC verified? sanctions?); at the reply, missing `order_credit_report`, `send_notification`, `log_audit_entry` are listed |
| **Obligation tracking** | Binds the request to a *case*, tracks each obligation the policy creates for it, and at the final reply sends back what is open, **with exact values** | `before_reply` | `ObligationLedger` (experimental) | `send_notification` with `subject = "LOAN-APP-1004"`, `log_audit_entry` with `decision = "APPROVED"` |

How they combine is a **profile** (`profiles/*.yaml`), a plain YAML file that switches components on or off:

| Profile | Hooks built |
|---|---|
| `baseline` | none (control arm) |
| `rules_only` | `RuleSetHooks`, `ProcedureMonitor` |
| `procedures` | `RuleSetHooks`, `ProcedureMonitor`, `ProcedureGuide` |
| `full` | all of the above + `ObligationLedger` |

## Defining policy in Polisys format

1. Write the policy in plain Markdown: [`policy/loan_policy.md`](policy/loan_policy.md).
2. `polisys convert policy/loan_policy.md -o policy/set.json` splits it into addressable statements (`loan_policy:2:1`).
3. [`policy/draft.json`](policy/draft.json) adds the typed meaning: rules (`required_args`, `allowed_values`, `threshold`,
   `reference_status`, `duty`, `verify`, `guidance`), one procedure with ordered steps, preconditions, exceptions and a
   `must_not`, and obligations.
4. `polisys pack ...` builds [`policy/package.json`](policy/package.json); `polisys validate` checks it against
   [`policy/tools.json`](policy/tools.json) (**0 errors, 0 warnings**). Each rule quotes the sentence it comes from, and a test
   checks the quote is really in the policy document.

Full authoring guide: [`Docs/Policy-Authoring.md`](Docs/Policy-Authoring.md).

## The hook integration, in one screen

```python
# loan_demo/host.py (abridged)
self.hooks = HookRegistry(hooks)            # hooks come from Polisys: build_runtime(...).hooks
self.hooks.session_start(thread); self.hooks.on_user_message(request, thread)
while ...:
    note   = self.hooks.before_llm_call(thread)            # optional policy note for the next model call
    action = agent.act(observation, note)
    if action.is_reply:
        verdict = self.hooks.before_reply(answer)          # a message here = "not done yet": send the agent back
        ...
    blocked = self.hooks.before_tool_call(tool, args)      # a string here = do NOT run the tool
    if blocked: observation = {"type": "blocked", "message": blocked}; continue
    result  = backend.execute(tool, args)
    note    = self.hooks.after_tool_call(tool, args, result)
    result  = self.hooks.attach_note(result, note) if note else result
self.hooks.on_task_end(answer)
```

With a LangChain-style host you do not write this loop: `polisys.hosts.langchain.wrap_tools_with_hooks` wraps the tools, and
the CUGA agent does the same internally (`CugaAgent(tools=..., hooks=parts.hooks)`, see
[`loan_demo/cuga_integration.py`](loan_demo/cuga_integration.py)).

## Why a decoupled policy layer

- **The agent can be swapped.** The scripted agent, an LLM through llama.cpp and a CUGA agent all run against the same policy
  package without changing it.
- **The back-end does not have to enforce policy.** The system of record happily accepts a sanctions-hit approval
  (`tests/test_backend.py`). Polisys sits in front of it.
- **The policy is data, not prompt text.** It is versioned, validated against the tool schemas, quoted back to the agent, and
  auditable. A prompt cannot be asserted in a unit test; this can.
- **Every decision leaves a line.** `audit.jsonl` has one record per decision (rule id, verdict, evidence, policy section,
  package version), so compliance can answer "why was this call stopped?" afterwards.
- **Checks are code first.** The rules above need no model call, so they are fast, deterministic and free. Only the
  obligation ledger binds a case with one model call (scripted offline here; a real model when configured).

## Logging and reporting

`python run_demo.py` writes, with timestamped names (`YYYYmmdd_HHMMSS_...`) to `output/`:

- `*_compliance_report.md` - totals per profile, violations by policy section, and a step-by-step timeline per scenario with
  the audit lines that changed the run;
- `*_compliance_report.json` - the same data for tools;
- `*_audit/<profile>/<scenario>/audit.jsonl` - Polisys' own audit trail, untouched.

The **oracle** (`loan_demo/oracle.py`) never looks at Polisys. It judges the back-end's event log, so a blocked call cannot
count as a violation and an allowed one cannot hide.

## Optional integrations

| Integration | Setup | Notes |
|---|---|---|
| LLM agent | set `LLM_BASE_URL`, `LLM_MODEL` (and `LLM_API_KEY`) in `.env`; `python run_demo.py --agent llm` | llama.cpp is typically `http://localhost:9931/v1` |
| Real ledger binding model | set `POLISYS_BINDING_MODEL`, `OPENAI_BASE_URL`, `OPENAI_API_KEY` | otherwise a scripted binder answers offline |
| CUGA Agent | `uv pip install -e <cuga-agent>` or `PYTHONPATH=<cuga-agent>/src`; `python -m loan_demo.cuga_integration -s s2 -p full` | skips with a message when `cuga` is not importable |

Nothing is hard-coded: configuration comes from `.env` (see [`.env.example`](.env.example)).

## Project layout

```
policy/        policy document, typed draft, tool schemas, compiled package
profiles/      four Polisys profiles (YAML)
loan_demo/     backend, host, agents, scenarios, wiring, oracle, runner, report, CUGA + LangChain glue
data/          six sample loan applications
tests/         pytest suite (every module has tests)
scripts/       start.sh, stop.sh, cleanup.sh, run.sh, doctor.sh
Docs/          Quickstart, Architecture, Policy-Authoring, Technical-Implementation, Loan-Demo-Walkthrough, User-Stories
input/ output/ synced folders (contents ignored by git)
```

## Documentation

- [`Docs/Quickstart.md`](Docs/Quickstart.md)
- [`Docs/Architecture.md`](Docs/Architecture.md)
- [`Docs/Policy-Authoring.md`](Docs/Policy-Authoring.md)
- [`Docs/Technical-Implementation.html`](Docs/Technical-Implementation.html) - one-page technical summary
- [`Docs/Loan-Demo-Walkthrough.html`](Docs/Loan-Demo-Walkthrough.html) - the six scenarios and results
- [`Docs/User-Stories.html`](Docs/User-Stories.html) - user stories, acceptance criteria, edge cases and open work

## License

This demo is released under the **Apache License 2.0**, the same license as Polisys and the CUGA project.
Polisys is installed as a dependency from its public repository, pinned to commit `391b81228d5eeb688b43db48fc02d73dce436d5b`;
the loan policy, applicants and company are fictional.
