from credit_triage.agent import run_triage
from credit_triage.models import DossierInput


def test_clean_dossier_approves_for_committee() -> None:
    dossier = DossierInput(
        case_id="CASE-001",
        borrower_name="Acme Logistics Ltda",
        tax_id="12.ABC.345/01DE-99",
        requested_amount=500_000.0,
        leverage_ratio=2.4,
        dscr=1.55,
        days_past_due=0,
        submitted_docs=["financial_statements", "tax_return", "collateral_schedule"],
    )

    result = run_triage(dossier)

    assert result.decision == "approve_for_committee"
    assert result.missing_docs == []
    assert result.covenant_breaches == []
    assert result.trace_steps == [
        "check_completeness",
        "check_covenants",
        "lookup_tools",
        "decide_routing",
    ]


def test_missing_documents_routes_to_manual_review() -> None:
    dossier = DossierInput(
        case_id="CASE-002",
        borrower_name="Beta Retail SA",
        tax_id="12.345.678/0001-95",
        requested_amount=250_000.0,
        leverage_ratio=2.1,
        dscr=1.4,
        days_past_due=0,
        submitted_docs=["financial_statements"],
    )

    result = run_triage(dossier)

    assert result.decision == "manual_review"
    assert result.missing_docs == ["tax_return", "collateral_schedule"]


def test_cmn_4966_stage3_dpd_rejects_dossier() -> None:
    dossier = DossierInput(
        case_id="CASE-003",
        borrower_name="Gamma Industrial",
        tax_id="98.765.432/0001-10",
        requested_amount=900_000.0,
        leverage_ratio=3.1,
        dscr=1.25,
        days_past_due=95,
        submitted_docs=["financial_statements", "tax_return", "collateral_schedule"],
    )

    result = run_triage(dossier)

    assert result.decision == "reject"
    assert any("CMN-4966" in note for note in result.policy_notes)
