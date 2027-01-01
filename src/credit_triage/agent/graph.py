import time
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from credit_triage.mcp_server.tools import TriageToolRegistry
from credit_triage.models import (
    REQUIRED_DOCS,
    DossierInput,
    TriageDecision,
    TriageResult,
)
from credit_triage.telemetry import (
    CaseTelemetry,
    SpanRecord,
    TelemetrySink,
    TokenCostEstimator,
)


class TriageState(TypedDict):
    dossier: DossierInput
    missing_docs: list[str]
    covenant_breaches: list[str]
    policy_notes: list[str]
    trace_steps: list[str]
    ledger_past_due: bool
    decision: TriageDecision


def _check_completeness(state: TriageState) -> dict[str, Any]:
    submitted = {doc.strip().lower() for doc in state["dossier"].submitted_docs}
    missing = [doc for doc in REQUIRED_DOCS if doc not in submitted]
    return {
        "missing_docs": missing,
        "trace_steps": [*state["trace_steps"], "check_completeness"],
    }


def _check_covenants(state: TriageState) -> dict[str, Any]:
    dossier = state["dossier"]
    breaches: list[str] = []
    notes: list[str] = [*state["policy_notes"]]

    if dossier.leverage_ratio > 3.5:
        breaches.append(f"leverage_ratio={dossier.leverage_ratio:.2f} > 3.50")
    if dossier.dscr < 1.2:
        breaches.append(f"dscr={dossier.dscr:.2f} < 1.20")
    if dossier.days_past_due > 90:
        breaches.append(f"days_past_due={dossier.days_past_due} > 90")
        notes.append("CMN-4966: Stage 3 provisioning trigger (>90 days past due).")

    return {
        "covenant_breaches": breaches,
        "policy_notes": notes,
        "trace_steps": [*state["trace_steps"], "check_covenants"],
    }


def _make_lookup_node(registry: TriageToolRegistry) -> Any:
    def _lookup_tools(state: TriageState) -> dict[str, Any]:
        dossier = state["dossier"]
        ledger = registry.ledger_check(dossier.tax_id)
        notes = [*state["policy_notes"]]
        breaches = [*state["covenant_breaches"]]

        if ledger.past_due_flag:
            breaches.append(f"ledger_past_due=True (rating={ledger.internal_rating})")

        query_terms = ["CMN-4966", "leverage", "DSCR"] if breaches else ["SCR-3040"]
        clauses = registry.policy_lookup(" ".join(query_terms), top_k=2)
        for clause in clauses:
            notes.append(f"[{clause.source_code}] {clause.snippet}")

        return {
            "covenant_breaches": breaches,
            "policy_notes": notes,
            "ledger_past_due": ledger.past_due_flag,
            "trace_steps": [*state["trace_steps"], "lookup_tools"],
        }

    return _lookup_tools


def _decide_routing(state: TriageState) -> dict[str, Any]:
    breaches = state["covenant_breaches"]
    missing = state["missing_docs"]
    dpd = state["dossier"].days_past_due

    decision: TriageDecision
    if dpd > 90 or state["ledger_past_due"] or len(breaches) >= 2:
        decision = "reject"
    elif missing or breaches:
        decision = "manual_review"
    else:
        decision = "approve_for_committee"

    return {
        "decision": decision,
        "trace_steps": [*state["trace_steps"], "decide_routing"],
    }


def build_triage_graph(registry: TriageToolRegistry | None = None) -> Any:
    tools = registry or TriageToolRegistry()
    builder: StateGraph[TriageState] = StateGraph(TriageState)
    builder.add_node("check_completeness", _check_completeness)
    builder.add_node("check_covenants", _check_covenants)
    builder.add_node("lookup_tools", _make_lookup_node(tools))
    builder.add_node("decide_routing", _decide_routing)

    builder.add_edge(START, "check_completeness")
    builder.add_edge("check_completeness", "check_covenants")
    builder.add_edge("check_covenants", "lookup_tools")
    builder.add_edge("lookup_tools", "decide_routing")
    builder.add_edge("decide_routing", END)
    return builder.compile()


def run_triage(
    dossier: DossierInput,
    registry: TriageToolRegistry | None = None,
    telemetry_sink: TelemetrySink | None = None,
) -> TriageResult:
    started = time.perf_counter()
    graph = build_triage_graph(registry=registry)
    final_state = graph.invoke(
        {
            "dossier": dossier,
            "missing_docs": [],
            "covenant_breaches": [],
            "policy_notes": [],
            "trace_steps": [],
            "ledger_past_due": False,
            "decision": "manual_review",
        }
    )
    total_ms = round((time.perf_counter() - started) * 1000, 3)

    estimator = TokenCostEstimator()
    step_names: list[str] = final_state["trace_steps"]
    per_step_ms = round(total_ms / max(1, len(step_names)), 3)
    dossier_tokens = estimator.estimate_tokens(dossier.model_dump_json())
    notes_tokens = estimator.estimate_tokens(" ".join(final_state["policy_notes"]))

    spans: list[SpanRecord] = []
    for idx, step in enumerate(step_names):
        in_tok = dossier_tokens if idx == 0 else max(8, dossier_tokens // 4)
        out_tok = notes_tokens if step == "lookup_tools" else 16
        spans.append(
            SpanRecord(
                name=step,
                duration_ms=per_step_ms,
                input_tokens=in_tok,
                output_tokens=out_tok,
                estimated_cost_usd=estimator.estimate_cost(in_tok, out_tok),
            )
        )

    telemetry = CaseTelemetry(
        case_id=dossier.case_id,
        total_duration_ms=total_ms,
        total_input_tokens=sum(s.input_tokens for s in spans),
        total_output_tokens=sum(s.output_tokens for s in spans),
        total_cost_usd=round(sum(s.estimated_cost_usd for s in spans), 8),
        spans=spans,
    )
    if telemetry_sink is not None:
        telemetry_sink.emit(telemetry)

    return TriageResult(
        case_id=dossier.case_id,
        decision=final_state["decision"],
        missing_docs=final_state["missing_docs"],
        covenant_breaches=final_state["covenant_breaches"],
        policy_notes=final_state["policy_notes"],
        trace_steps=step_names,
        telemetry=telemetry,
    )
