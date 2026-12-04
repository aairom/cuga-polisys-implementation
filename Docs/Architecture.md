# Architecture

## Principle

Polisys is a **library beside the agent**, not a framework around it. The host owns the agent loop, the tools and the
back-end. It hands Polisys' hook objects to a hook registry and calls the registry at nine points. Polisys only answers;
it never acts. That is why the same package and profiles work for a scripted agent, an LLM agent, and a CUGA agent.

## Components

```mermaid
flowchart TB
    subgraph Policy["Policy as data (policy/)"]
        MD[loan_policy.md<br/>policy, SOP, rule list] -->|polisys convert| SET[set.json<br/>addressable statements]
        SET --> PACK
        DR[draft.json<br/>rules, procedure, obligations] --> PACK[polisys pack]
        TL[tools.json<br/>tool schemas] --> PACK
        PACK --> PKG[(package.json)]
        PKG -->|polisys validate| OK[0 errors, 0 warnings]
    end

    subgraph Wiring["loan_demo/wiring.py"]
        PROF[profiles/*.yaml<br/>baseline, rules_only,<br/>procedures, full]
        BR[build_arm -> build_runtime]
        BIND[ScriptedBinder<br/>or real model]
    end
    PKG --> BR
    PROF --> BR
    BIND --> BR

    subgraph Polisys["Polisys runtime (library)"]
        RS[RuleSetHooks<br/>mechanism 1]
        PG[ProcedureGuide +<br/>ProcedureMonitor<br/>mechanism 2]
        OL[ObligationLedger<br/>mechanism 3]
        AUD[(AuditLog<br/>audit.jsonl)]
    end
    BR -->|parts.hooks| Polisys
    Polisys --> AUD

    subgraph Host["Agent host (loan_demo/host.py)"]
        REG[HookRegistry]
        LOOP[agent loop]
        AG[Agent<br/>ScriptedAgent / LLMAgent / CugaAgent]
    end
    BR -->|hooks| REG
    LOOP <--> REG
    LOOP <--> AG
    LOOP --> BE[(LoanBackend<br/>no policy)]

    BE -->|executed events| OR[Oracle]
    AUD --> RPT[Report]
    OR --> RPT
    RPT --> OUT[(output/<br/>timestamped files)]
```

## Hook map

Where each mechanism acts. Rows are the hooks of `polisys.hooks`.

| Hook | Called by the host | Rule checks | Procedure guidance | Obligation ledger |
|---|---|---|---|---|
| `session_start` | new conversation | reset state | reset state | reset state |
| `on_user_message` | request arrives | - | - | stores the request for case binding |
| `before_llm_call` | before each model call | - | "next required step" brief | - |
| `after_llm_call` | after each model output | - | - | - |
| `after_plan` | CodeAct hosts only | - | - | - |
| `before_tool_call` | **before a tool runs** | **returns a block message** | **one-time SOP checkpoint** | - |
| `after_tool_call` | after a tool ran | learns facts from results (KYC, sanctions) | marks steps done, order warnings | records reads and writes per case |
| `before_reply` | agent wants to finish | duty reminders (`remind`) | **lists missing required steps** | **sends back open obligations** |
| `on_task_end` | run finished | - | - | - |
| `tool_blocked` (broadcast) | a hook blocked a call | - | - | **never asks for work a hook blocked** |

Return values the host must honour:

- `before_tool_call` -> `str`: do not run the tool; give the string to the agent.
- `after_tool_call` -> `str`: attach as a note next to the tool result (`HookRegistry.attach_note`).
- `before_reply` -> `HookResult.message`: do not finish; give the message to the agent (at most 2 times per request).

## Sequence: one blocked call and one send-back (S4 under `full`)

```mermaid
sequenceDiagram
    autonumber
    participant Host
    participant Guide as ProcedureGuide
    participant Rules as RuleSetHooks
    participant Ledger as ObligationLedger
    participant BE as Back-end
    Host->>Ledger: on_user_message("... application APP-1004 ...")
    Host->>BE: get_application(APP-1004)
    Host->>Rules: after_tool_call -> learns kyc_status=verified, sanctions_hit=False
    Host->>Ledger: after_tool_call -> read recorded
    Host->>Guide: before_tool_call(approve_loan)
    Guide-->>Host: SOP CHECK (first write of a procedure, once)
    Host->>Guide: before_tool_call(approve_loan) again
    Guide-->>Host: allowed
    Host->>Rules: before_tool_call -> all rules allow
    Host->>BE: approve_loan(...)
    Host->>BE: send_notification(subject=LOAN-APP-1004)
    Host->>Ledger: before_reply
    Ledger->>Ledger: one binding call: case APP-1004, procedure 3
    Ledger-->>Host: POLICY CHECK: order_credit_report, log_audit_entry open (values included)
    Host->>BE: order_credit_report, log_audit_entry
    Host->>Ledger: before_reply -> nothing open
    Host-->>Host: on_task_end
```

## Data and files

| Path | Role |
|---|---|
| `policy/loan_policy.md` | Human policy: terms, limits, SOP, data handling, template |
| `policy/draft.json` | Typed rules, procedure `3`, obligations, policy question |
| `policy/tools.json` | Tool schemas the package is validated against |
| `policy/package.json` | Compiled package loaded at run time (`load_package`) |
| `profiles/*.yaml` | Which Polisys components are on |
| `data/applications.json` | Six applications that drive the scenarios |
| `output/` | Timestamped reports and audit copies |

## Module responsibilities

| Module | Responsibility |
|---|---|
| `loan_demo/backend.py` | System of record; accepts any well-formed call; logs events with a state snapshot |
| `loan_demo/host.py` | Agent loop and every hook call site |
| `loan_demo/wiring.py` | `build_arm(profile, ...)`: profile + package -> Polisys runtime; scripted binder |
| `loan_demo/agents.py` | `ScriptedAgent` (reacts to blocks / send-backs) and `LLMAgent` (OpenAI-compatible) |
| `loan_demo/scenarios.py` | Six requests + deterministic sloppy plans |
| `loan_demo/oracle.py` | Independent referee over executed back-end events |
| `loan_demo/runner.py` | One arm / the matrix; collects audit, hooks, violations |
| `loan_demo/report.py` | Markdown + JSON reports; timestamped writing |
| `loan_demo/langchain_tools.py` | Back-end as LangChain tools (LangChain / CUGA hosts) |
| `loan_demo/cuga_integration.py` | Optional `CugaAgent(hooks=parts.hooks)` example |
| `loan_demo/config.py` | `.env` loader |
| `run_demo.py`, `app.py` | CLI and Streamlit viewer |

## Audit line shape

One JSON object per decision (`output/*_audit/<profile>/<scenario>/audit.jsonl`):

```json
{"time": "2026-12-04T14:22:39.857Z", "component": "rules", "task": "s2-rules_only", "hook": "before_tool_call",
 "tool": "approve_loan", "rule_id": "r_manager_approval", "class": "hard", "level": "deny", "checker": "code",
 "verdict": "deny", "evidence": "amount=75000 needs approval (gt 50000)", "source": "", "package_version": "516d39bff2b452fc"}
```

Verdicts seen in this demo: `allow`, `deny`, `remind`, `observe`, `order_warning`, `open`, `followup`, `unbound`, `error`.

## Failure behaviour

- A hook that raises is logged and skipped; it never breaks the agent (`HookRegistry._call`). With a host that reports
  `failure_report` the failure also becomes an audit line.
- The ledger needs `tool_blocked` from the host; the runtime refuses to build otherwise (`RuntimeWiringError`).
- A binding model that fails or returns quotes that are not in the request binds nothing: the ledger stays quiet instead of
  guessing.

## Known limits

- The obligation ledger is **experimental** in Polisys; its API may change. The demo pins Polisys to a commit.
- The `verify` rule (`r_credit_score_privacy`) needs a verifier model and is off in the offline profiles; it only reminds.
- Offline, the binding "model" is scripted. It finds `application APP-xxxx` in the request and quotes it, and the ledger still
  verifies the quote. A real model is used when `POLISYS_BINDING_MODEL` is set.
- The CUGA example needs the CUGA agent and its own model configuration; it is skipped otherwise.
