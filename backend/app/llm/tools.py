"""Read-only advisory tools shared by chat orchestration and local MCP."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import TypeVar

from opentelemetry import trace

from app.cashflow.engine import CashflowAnalysisEngine
from app.cashflow.models import CaseCashflowAnalysis
from app.diagnosis.models import DiagnosisReport, OptimizeRequest, OptimizeResponse
from app.diagnosis.non_credit import NonCreditOptimizer
from app.diagnosis.root_cause import DiagnosisEngine
from app.stress.models import StressTestResponse
from app.stress.orchestrator import StressTestOrchestrator

tracer = trace.get_tracer(__name__)
T = TypeVar("T")


class CaseTools:
    """Execute specialized operations in one case, checking consent on both sides."""

    def __init__(
        self, db_path: Path, sme_id: str, authorize: Callable[[], None] | None = None
    ) -> None:
        self._db_path = db_path
        self._sme_id = sme_id.strip()
        self._authorize = authorize

    def _run(self, name: str, operation: Callable[[], T]) -> T:
        with tracer.start_as_current_span(
            name, record_exception=False, set_status_on_exception=False
        ) as span:
            if self._authorize is not None:
                self._authorize()
            result = operation()
            if self._authorize is not None:
                self._authorize()
            span.set_attribute("iuus.tool.completed", True)
            return result

    def analyze(self, non_credit: OptimizeRequest | None = None) -> CaseCashflowAnalysis:
        return self._run(
            "advisory.analyze",
            lambda: CashflowAnalysisEngine(self._db_path).analyze(
                self._sme_id, non_credit=non_credit
            ),
        )

    def stress(
        self, invoice_id: str, delay_days: int, baseline: CaseCashflowAnalysis | None = None
    ) -> StressTestResponse:
        return self._run(
            "advisory.stress",
            lambda: StressTestOrchestrator(self._db_path).run(
                self._sme_id, invoice_id, delay_days, baseline=baseline
            ),
        )

    def diagnose(self) -> DiagnosisReport:
        return self._run(
            "advisory.diagnose", lambda: DiagnosisEngine(self._db_path).diagnose(self._sme_id)
        )

    def optimize(self, request: OptimizeRequest) -> OptimizeResponse:
        return self._run(
            "advisory.optimize",
            lambda: NonCreditOptimizer(self._db_path).optimize(self._sme_id, request),
        )
