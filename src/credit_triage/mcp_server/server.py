from mcp.server.mcpserver import MCPServer

from credit_triage.mcp_server.tools import (
    LedgerCheckResult,
    PolicyLookupResult,
    TriageToolRegistry,
)


def create_mcp_server(registry: TriageToolRegistry | None = None) -> MCPServer:
    """Create MCPServer exposing credit policy and ledger tools."""
    tools = registry or TriageToolRegistry()
    mcp = MCPServer("credit-triage-tools")

    @mcp.tool()
    def policy_lookup(query: str, top_k: int = 3) -> list[PolicyLookupResult]:
        """Search credit policies and BCB/CMN circulars."""
        return tools.policy_lookup(query, top_k=top_k)

    @mcp.tool()
    def ledger_check(tax_id: str) -> LedgerCheckResult:
        """Check borrower active exposure and past-due flag."""
        return tools.ledger_check(tax_id)

    return mcp
