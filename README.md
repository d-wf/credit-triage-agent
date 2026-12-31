# credit-triage-agent

Background triage worker for credit dossiers. Reads borrower financials and queries `credit-policy-hub` over MCP to flag missing documents, covenant breaches, and policy exceptions before underwriter review.

## Architecture

```mermaid
flowchart LR
    CASE["Credit Dossier"] --> GRAPH["LangGraph Triage Flow"]
    GRAPH --> MCP["MCP Tool Server<br/>(policy_lookup, ledger_check)"]
    GRAPH --> OBS["Langfuse Traces<br/>(Latency + Token Cost)"]
    PR["Pull Request"] --> GATE["CI Eval Gate<br/>(pytest + LLM-as-a-Judge)"]
    GATE -->|"Pass / Fail"| MERGE["Merge Check"]
```

## Planned Layout

```text
credit-triage-agent/
├── src/
│   └── credit_triage/
│       ├── agent/            # LangGraph state machine & triage nodes
│       ├── mcp_server/       # Typed MCP tools for policy & risk checks
│       ├── telemetry/        # Langfuse tracing & per-case token cost tracking
│       └── evals/            # Deterministic + LLM-as-a-judge evaluators
├── datasets/                 # Golden dossier cases for regression testing
├── tests/
└── .github/workflows/
```

## Key Decisions

- **MCP tool boundary:** Keeps policy lookup and ledger checks behind typed tool schemas instead of coupling HTTP clients directly to graph nodes.
- **PR eval gate in GitHub Actions:** Runs deterministic checks on every PR and thresholded evals on prompt/graph changes so accuracy drops or token spikes fail CI.
- **Per-case cost and latency tracking:** Records token usage per dossier step to keep operating costs predictable.

## Local Setup

```bash
cp .env.example .env
pytest
```
