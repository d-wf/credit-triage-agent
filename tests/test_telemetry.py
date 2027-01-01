import json

import httpx

from credit_triage.agent import run_triage
from credit_triage.models import DossierInput
from credit_triage.telemetry import InMemoryTelemetrySink, LangfuseTelemetrySink


def test_triage_records_per_case_telemetry_and_finops_cost() -> None:
    sink = InMemoryTelemetrySink()
    dossier = DossierInput(
        case_id="CASE-TEL-1",
        borrower_name="Sigma Credit Corp",
        tax_id="12.ABC.345/01DE-99",
        requested_amount=300_000.0,
        leverage_ratio=2.0,
        dscr=1.5,
        days_past_due=0,
        submitted_docs=["financial_statements", "tax_return", "collateral_schedule"],
    )

    result = run_triage(dossier, telemetry_sink=sink)

    assert result.telemetry is not None
    assert result.telemetry.case_id == "CASE-TEL-1"
    assert len(result.telemetry.spans) == 4
    assert result.telemetry.total_duration_ms >= 0
    assert result.telemetry.total_input_tokens > 0
    assert result.telemetry.total_output_tokens > 0
    assert result.telemetry.total_cost_usd > 0
    assert len(sink.records) == 1


def test_langfuse_sink_skips_when_unconfigured_and_posts_when_configured() -> None:
    dossier = DossierInput(
        case_id="CASE-TEL-2",
        borrower_name="Omega SA",
        tax_id="12.345.678/0001-95",
        requested_amount=150_000.0,
        leverage_ratio=2.2,
        dscr=1.4,
        submitted_docs=["financial_statements", "tax_return", "collateral_schedule"],
    )
    unconfigured = LangfuseTelemetrySink()
    result = run_triage(dossier, telemetry_sink=unconfigured)
    assert result.telemetry is not None

    captured: list[dict[str, object]] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        captured.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(200, json={"successes": []})

    client = httpx.Client(transport=httpx.MockTransport(_handler))
    configured = LangfuseTelemetrySink(
        host="https://cloud.langfuse.com",
        public_key="pk-test",
        secret_key="sk-test",
        client=client,
    )
    configured.emit(result.telemetry)

    assert len(captured) == 1
    batch = captured[0]["batch"]
    assert isinstance(batch, list)
    assert batch[0]["type"] == "trace-create"
    assert len(batch) == 5
