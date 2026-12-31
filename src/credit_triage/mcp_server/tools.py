from typing import Protocol

import httpx
from pydantic import BaseModel


class PolicyLookupResult(BaseModel):
    source_code: str
    title: str
    snippet: str
    score: float


class LedgerCheckResult(BaseModel):
    tax_id_masked: str
    active_exposure: float
    past_due_flag: bool
    internal_rating: str


class PolicyHubClient(Protocol):
    def search(self, query: str, top_k: int = 3) -> list[PolicyLookupResult]: ...


class LedgerService(Protocol):
    def check_borrower(self, tax_id: str) -> LedgerCheckResult: ...


class LocalPolicyHubClient:
    """Deterministic fallback client for offline tests and local dev."""

    _CLAUSES: tuple[PolicyLookupResult, ...] = (
        PolicyLookupResult(
            source_code="CMN-4966",
            title="CMN 4.966 Stage 3 Provisioning",
            snippet="Stage 3 expected loss applies after 90 days past due or default.",
            score=0.92,
        ),
        PolicyLookupResult(
            source_code="POL-COV-02",
            title="Corporate Leverage & DSCR Policy",
            snippet="Leverage above 3.50x or DSCR below 1.20x requires committee escalation.",
            score=0.87,
        ),
        PolicyLookupResult(
            source_code="SCR-3040",
            title="SCR Doc 3040 Exposure Threshold",
            snippet="Monthly SCR reporting is mandatory for active exposure above BRL 200.",
            score=0.81,
        ),
    )

    def search(self, query: str, top_k: int = 3) -> list[PolicyLookupResult]:
        q_terms = {t for t in query.lower().split() if len(t) > 2}
        scored: list[tuple[int, PolicyLookupResult]] = []
        for clause in self._CLAUSES:
            text = f"{clause.source_code} {clause.title} {clause.snippet}".lower()
            hits = sum(1 for term in q_terms if term in text)
            scored.append((hits, clause))
        scored.sort(key=lambda item: (item[0], item[1].score), reverse=True)
        return [item[1] for item in scored[:top_k]]


class HttpPolicyHubClient:
    """HTTP client calling credit-policy-hub POST /v1/search."""

    def __init__(self, base_url: str, timeout: float = 5.0) -> None:
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout

    def search(self, query: str, top_k: int = 3) -> list[PolicyLookupResult]:
        response = httpx.post(
            f"{self._base_url}/v1/search",
            json={"query": query, "top_k": top_k},
            timeout=self._timeout,
        )
        response.raise_for_status()
        hits = response.json().get("hits", [])
        return [
            PolicyLookupResult(
                source_code=str(h.get("source_code", "")),
                title=str(h.get("title", "")),
                snippet=str(h.get("content", ""))[:180],
                score=float(h.get("rerank_score", 0.0)),
            )
            for h in hits
        ]


class InMemoryLedgerService:
    """In-memory borrower exposure and delinquency lookup."""

    def __init__(self, records: dict[str, tuple[float, bool, str]] | None = None) -> None:
        self._records = records or {}

    @staticmethod
    def _mask_tax_id(tax_id: str) -> str:
        clean = tax_id.strip()
        return f"***{clean[-4:]}" if len(clean) >= 4 else "***"

    def check_borrower(self, tax_id: str) -> LedgerCheckResult:
        exposure, past_due, rating = self._records.get(tax_id, (0.0, False, "AA"))
        return LedgerCheckResult(
            tax_id_masked=self._mask_tax_id(tax_id),
            active_exposure=exposure,
            past_due_flag=past_due,
            internal_rating=rating,
        )


class TriageToolRegistry:
    """Typed tool facade shared between the MCP server and LangGraph nodes."""

    def __init__(
        self,
        policy_client: PolicyHubClient | None = None,
        ledger_service: LedgerService | None = None,
    ) -> None:
        self.policy_client: PolicyHubClient = policy_client or LocalPolicyHubClient()
        self.ledger_service: LedgerService = ledger_service or InMemoryLedgerService()

    def policy_lookup(self, query: str, top_k: int = 3) -> list[PolicyLookupResult]:
        return self.policy_client.search(query, top_k=top_k)

    def ledger_check(self, tax_id: str) -> LedgerCheckResult:
        return self.ledger_service.check_borrower(tax_id)
