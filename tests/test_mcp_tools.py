import asyncio

from credit_triage.agent import run_triage
from credit_triage.mcp_server import (
    InMemoryLedgerService,
    TriageToolRegistry,
    create_mcp_server,
)
from credit_triage.models import DossierInput


def test_mcp_server_registers_policy_and_ledger_tools() -> None:
    mcp = create_mcp_server()
    tools = asyncio.run(mcp.list_tools())
    names = {tool.name for tool in tools}

    assert names == {"policy_lookup", "ledger_check"}


def test_ledger_check_masks_tax_id_and_rejects_delinquent_borrower() -> None:
    ledger = InMemoryLedgerService(
        records={"12.ABC.345/01DE-99": (450_000.0, True, "C")}
    )
    registry = TriageToolRegistry(ledger_service=ledger)

    check = registry.ledger_check("12.ABC.345/01DE-99")
    assert check.tax_id_masked == "***E-99"
    assert check.past_due_flag is True

    dossier = DossierInput(
        case_id="CASE-MCP-1",
        borrower_name="Delta Transportes",
        tax_id="12.ABC.345/01DE-99",
        requested_amount=100_000.0,
        leverage_ratio=2.0,
        dscr=1.5,
        days_past_due=0,
        submitted_docs=["financial_statements", "tax_return", "collateral_schedule"],
    )
    result = run_triage(dossier, registry=registry)

    assert result.decision == "reject"
    assert any("ledger_past_due=True" in b for b in result.covenant_breaches)
