import base64
import time
import uuid
from typing import Protocol

import httpx
from pydantic import BaseModel, Field


class SpanRecord(BaseModel):
    name: str
    duration_ms: float = Field(ge=0)
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    estimated_cost_usd: float = Field(default=0.0, ge=0)


class CaseTelemetry(BaseModel):
    case_id: str
    total_duration_ms: float = Field(ge=0)
    total_input_tokens: int = Field(ge=0)
    total_output_tokens: int = Field(ge=0)
    total_cost_usd: float = Field(ge=0)
    spans: list[SpanRecord]


class TelemetrySink(Protocol):
    def emit(self, telemetry: CaseTelemetry) -> None: ...


class TokenCostEstimator:
    """Estimates token counts and USD cost per triage step."""

    def __init__(
        self,
        input_rate_per_1m: float = 0.15,
        output_rate_per_1m: float = 0.60,
    ) -> None:
        self._input_rate = input_rate_per_1m
        self._output_rate = output_rate_per_1m

    @staticmethod
    def estimate_tokens(text: str) -> int:
        words = len(text.split())
        return max(1, int(words * 1.3))

    def estimate_cost(self, input_tokens: int, output_tokens: int) -> float:
        cost = (input_tokens / 1_000_000) * self._input_rate + (
            output_tokens / 1_000_000
        ) * self._output_rate
        return round(cost, 8)


class InMemoryTelemetrySink:
    """Stores emitted CaseTelemetry records in memory for tests and local inspection."""

    def __init__(self) -> None:
        self.records: list[CaseTelemetry] = []

    def emit(self, telemetry: CaseTelemetry) -> None:
        self.records.append(telemetry)


class LangfuseTelemetrySink:
    """Sends trace and span events to Langfuse ingestion API when credentials are set."""

    def __init__(
        self,
        host: str = "https://cloud.langfuse.com",
        public_key: str = "",
        secret_key: str = "",
        client: httpx.Client | None = None,
    ) -> None:
        self._host = host.rstrip("/")
        self._public_key = public_key.strip()
        self._secret_key = secret_key.strip()
        self._client = client

    @property
    def is_configured(self) -> bool:
        return bool(self._public_key and self._secret_key)

    def emit(self, telemetry: CaseTelemetry) -> None:
        if not self.is_configured:
            return

        trace_id = str(uuid.uuid4())
        now_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        batch: list[dict[str, object]] = [
            {
                "id": str(uuid.uuid4()),
                "type": "trace-create",
                "timestamp": now_iso,
                "body": {
                    "id": trace_id,
                    "name": "credit-triage-run",
                    "metadata": {
                        "case_id": telemetry.case_id,
                        "total_duration_ms": telemetry.total_duration_ms,
                        "total_cost_usd": telemetry.total_cost_usd,
                    },
                },
            }
        ]
        for span in telemetry.spans:
            batch.append(
                {
                    "id": str(uuid.uuid4()),
                    "type": "span-create",
                    "timestamp": now_iso,
                    "body": {
                        "id": str(uuid.uuid4()),
                        "traceId": trace_id,
                        "name": span.name,
                        "metadata": {
                            "duration_ms": span.duration_ms,
                            "input_tokens": span.input_tokens,
                            "output_tokens": span.output_tokens,
                            "estimated_cost_usd": span.estimated_cost_usd,
                        },
                    },
                }
            )

        creds = base64.b64encode(f"{self._public_key}:{self._secret_key}".encode()).decode()
        headers = {"Authorization": f"Basic {creds}"}
        url = f"{self._host}/api/public/ingestion"
        if self._client is not None:
            resp = self._client.post(url, json={"batch": batch}, headers=headers, timeout=5.0)
            resp.raise_for_status()
            return

        with httpx.Client(timeout=5.0) as http_client:
            resp = http_client.post(url, json={"batch": batch}, headers=headers)
            resp.raise_for_status()
