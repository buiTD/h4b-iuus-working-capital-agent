"""FastAPI application entrypoint for AI Working Capital Financing Agent."""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse

from app.cashflow.engine import CashflowAnalysisEngine
from app.cashflow.models import CaseCashflowAnalysis, CashflowForecast
from app.config import AS_OF_DATE, NON_APPROVAL_DISCLAIMER, DatasetConfigError, load_settings
from app.db import get_dataset_health, get_readonly_connection
from app.diagnosis.models import DiagnosisReport, OptimizeRequest, OptimizeResponse
from app.diagnosis.non_credit import NonCreditOptimizer
from app.diagnosis.root_cause import DiagnosisEngine
from app.llm.models import AdvisoryChatRequest, AdvisoryChatResponse
from app.llm.service import AdvisoryService
from app.mocks.cic import MockCICService
from app.mocks.core_banking import MockCoreBankingService
from app.mocks.einvoice import MockEInvoiceService
from app.mocks.models import CICReportResponse, CoreBankingResponse, EInvoiceResponse, Provenance
from app.review.models import (
    ReviewActionRequest,
    ReviewEditRequest,
    ReviewSessionCreate,
    ReviewSessionOut,
)
from app.review.store import ReviewStore, ReviewWorkflowError
from app.rules.appendix_a import AppendixARuleEngine
from app.rules.models import (
    CaseEligibilitySummary,
    CreditFileChecklist,
    ProductEligibilityResult,
    ProductNotFoundError,
)
from app.security.consent import (
    ConsentRecord,
    ConsentRequest,
    ConsentRequiredError,
    ConsentStore,
    SMENotFoundError,
)
from app.security.pii import redact_text_for_log
from app.stress.models import StressTestRequest, StressTestResponse
from app.stress.orchestrator import StressTestOrchestrator

logger = logging.getLogger("h4b_wc_agent")


def get_db_path(request: Request) -> Path:
    """Resolve and validate H4B_DATA_DB from app state or environment."""
    settings = load_settings(request.app.state.explicit_db_path)
    return settings.data_db_path


def get_consent_store(request: Request) -> ConsentStore:
    """Return the app's ConsentStore instance."""
    return request.app.state.consent_store


def get_cashflow_engine(
    resolved_db: Annotated[Path, Depends(get_db_path)],
) -> CashflowAnalysisEngine:
    """Build a read-only cash-flow analysis engine bound to H4B_DATA_DB."""
    return CashflowAnalysisEngine(resolved_db)


def get_diagnosis_engine(
    resolved_db: Annotated[Path, Depends(get_db_path)],
) -> DiagnosisEngine:
    """Build a read-only root-cause diagnosis engine bound to H4B_DATA_DB."""
    return DiagnosisEngine(resolved_db)


def get_non_credit_optimizer(
    resolved_db: Annotated[Path, Depends(get_db_path)],
) -> NonCreditOptimizer:
    """Build a read-only non-credit optimizer bound to H4B_DATA_DB."""
    return NonCreditOptimizer(resolved_db)


def get_stress_orchestrator(
    resolved_db: Annotated[Path, Depends(get_db_path)],
) -> StressTestOrchestrator:
    """Build a read-only stress-test orchestrator bound to H4B_DATA_DB."""
    return StressTestOrchestrator(resolved_db)


def get_advisory_service(
    resolved_db: Annotated[Path, Depends(get_db_path)],
) -> AdvisoryService:
    """Build the advisory chat service (LLM when configured, fallback otherwise)."""
    return AdvisoryService(resolved_db)


def require_consents(store: ConsentStore, sme_id: str, scopes: tuple[str, ...]) -> None:
    """Raise ConsentRequiredError unless every scope is granted for sme_id."""
    for scope in scopes:
        if store.get_active_consent(sme_id, scope) is None:
            raise ConsentRequiredError(sme_id, scope)


def get_review_store(request: Request) -> ReviewStore:
    """Return the app's ReviewStore, lazily bound to H4B_APP_DB (separate from dataset)."""
    store = request.app.state.review_store
    if store is None:
        store = ReviewStore(os.environ.get("H4B_APP_DB", "h4b_app.sqlite"))
        request.app.state.review_store = store
    return store


def create_app(
    db_path: Path | str | None = None,
    consent_store: ConsentStore | None = None,
    review_store: ReviewStore | None = None,
) -> FastAPI:
    """Build FastAPI app with configurable H4B_DATA_DB path and ConsentStore."""
    application = FastAPI(
        title="H4B AI Working Capital Financing Agent",
        version="0.1.0",
        description=(
            "Backend API & simulated external services (CIC, Core Banking, e-Invoice) "
            "reading synthetic dataset via H4B_DATA_DB in read-only mode."
        ),
    )

    store = consent_store if consent_store is not None else ConsentStore()
    application.state.consent_store = store
    application.state.explicit_db_path = db_path
    application.state.review_store = review_store

    @application.middleware("http")
    async def redact_request_logs(request: Request, call_next: Any) -> Any:
        response = await call_next(request)
        safe_path = redact_text_for_log(str(request.url.path))
        logger.info("%s %s -> %s", request.method, safe_path, response.status_code)
        return response

    @application.exception_handler(ConsentRequiredError)
    async def handle_consent_error(_request: Request, exc: ConsentRequiredError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_403_FORBIDDEN,
            content={
                "error": "CONSENT_REQUIRED",
                "detail": str(exc),
                "sme_id": exc.sme_id,
                "required_scope": exc.required_scope,
            },
        )

    @application.exception_handler(SMENotFoundError)
    async def handle_sme_not_found(_request: Request, exc: SMENotFoundError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content={
                "error": "SME_NOT_FOUND",
                "detail": str(exc),
                "sme_id": exc.sme_id,
            },
        )

    @application.exception_handler(ProductNotFoundError)
    async def handle_product_not_found(
        _request: Request, exc: ProductNotFoundError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content={
                "error": "PRODUCT_NOT_FOUND",
                "detail": str(exc),
                "ma_san_pham": exc.ma_san_pham,
            },
        )

    @application.exception_handler(DatasetConfigError)
    async def handle_dataset_config_error(
        _request: Request, exc: DatasetConfigError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={
                "error": "DATASET_CONFIG_ERROR",
                "detail": str(exc),
            },
        )

    @application.exception_handler(ReviewWorkflowError)
    async def handle_review_workflow_error(
        _request: Request, exc: ReviewWorkflowError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content={"error": "REVIEW_WORKFLOW_ERROR", "detail": str(exc)},
        )

    @application.get("/health", tags=["system"])
    def health_check(resolved_db: Annotated[Path, Depends(get_db_path)]) -> JSONResponse:
        """Verify H4B_DATA_DB readability and required dataset tables."""
        health = get_dataset_health(resolved_db)
        if health["missing_tables"]:
            return JSONResponse(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                content={
                    "status": "degraded",
                    "as_of_date": AS_OF_DATE,
                    "disclaimer": NON_APPROVAL_DISCLAIMER,
                    **health,
                },
            )
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content={
                "status": "ok",
                "as_of_date": AS_OF_DATE,
                "disclaimer": NON_APPROVAL_DISCLAIMER,
                **health,
            },
        )

    @application.post(
        "/api/v1/consent",
        response_model=ConsentRecord,
        status_code=status.HTTP_201_CREATED,
        tags=["consent"],
    )
    def record_consent(
        payload: ConsentRequest,
        active_store: Annotated[ConsentStore, Depends(get_consent_store)],
    ) -> ConsentRecord:
        """Record customer/RM consent for CIC, Core Banking, and e-Invoice data access."""
        return active_store.record_consent(
            sme_id=payload.sme_id,
            scopes=payload.scopes,
            granted_by=payload.granted_by,
            channel=payload.channel,
            note=payload.note,
        )

    @application.get(
        "/api/v1/consent/{sme_id}",
        response_model=list[ConsentRecord],
        tags=["consent"],
    )
    def list_consents(
        sme_id: str,
        active_store: Annotated[ConsentStore, Depends(get_consent_store)],
    ) -> list[ConsentRecord]:
        """List consent records belonging strictly to sme_id."""
        return active_store.list_consents(sme_id)

    @application.get(
        "/api/v1/mocks/cic/{sme_id}",
        response_model=CICReportResponse,
        tags=["mocks"],
    )
    def get_mock_cic(
        sme_id: str,
        resolved_db: Annotated[Path, Depends(get_db_path)],
        active_store: Annotated[ConsentStore, Depends(get_consent_store)],
    ) -> CICReportResponse:
        """Fetch simulated CIC credit report (requires 'cic' consent)."""
        return MockCICService(resolved_db, active_store).get_report(sme_id)

    @application.get(
        "/api/v1/mocks/core-banking/{sme_id}",
        response_model=CoreBankingResponse,
        tags=["mocks"],
    )
    def get_mock_core_banking(
        sme_id: str,
        resolved_db: Annotated[Path, Depends(get_db_path)],
        active_store: Annotated[ConsentStore, Depends(get_consent_store)],
        recent_limit: Annotated[int, Query(ge=0, le=100)] = 20,
    ) -> CoreBankingResponse:
        """Fetch simulated Core Banking snapshot (requires 'core_banking' consent)."""
        return MockCoreBankingService(resolved_db, active_store).get_snapshot(
            sme_id, recent_limit=recent_limit
        )

    @application.get(
        "/api/v1/mocks/e-invoice/{sme_id}",
        response_model=EInvoiceResponse,
        tags=["mocks"],
    )
    def get_mock_einvoice(
        sme_id: str,
        resolved_db: Annotated[Path, Depends(get_db_path)],
        active_store: Annotated[ConsentStore, Depends(get_consent_store)],
        top_n: Annotated[int, Query(ge=1, le=50)] = 10,
    ) -> EInvoiceResponse:
        """Fetch simulated e-Invoice & AR/AP snapshot (requires 'e_invoice' consent)."""
        return MockEInvoiceService(resolved_db, active_store).get_summary(sme_id, top_n=top_n)

    @application.get(
        "/api/v1/eligibility/{sme_id}",
        response_model=CaseEligibilitySummary,
        tags=["rules"],
    )
    def get_case_eligibility(
        sme_id: str,
        resolved_db: Annotated[Path, Depends(get_db_path)],
        active_store: Annotated[ConsentStore, Depends(get_consent_store)],
        include_out_of_scope: bool = False,
    ) -> CaseEligibilitySummary:
        """Evaluate Appendix A product eligibility for sme_id (requires 'cic' consent)."""
        normalized_sme = sme_id.strip()
        consent = active_store.get_active_consent(normalized_sme, "cic")
        if consent is None:
            raise ConsentRequiredError(normalized_sme, "cic")
        return AppendixARuleEngine(resolved_db).evaluate_case(
            normalized_sme,
            include_out_of_scope=include_out_of_scope,
            consent_id=consent.consent_id,
        )

    @application.get(
        "/api/v1/eligibility/{sme_id}/{ma_san_pham}",
        response_model=ProductEligibilityResult,
        tags=["rules"],
    )
    def get_product_eligibility(
        sme_id: str,
        ma_san_pham: str,
        resolved_db: Annotated[Path, Depends(get_db_path)],
        active_store: Annotated[ConsentStore, Depends(get_consent_store)],
    ) -> ProductEligibilityResult:
        """Evaluate Appendix A rules for a single (sme_id, ma_san_pham) pair."""
        normalized_sme = sme_id.strip()
        consent = active_store.get_active_consent(normalized_sme, "cic")
        if consent is None:
            raise ConsentRequiredError(normalized_sme, "cic")
        return AppendixARuleEngine(resolved_db).evaluate_pair(normalized_sme, ma_san_pham)

    @application.get(
        "/api/v1/cashflow/forecast/{sme_id}",
        response_model=CashflowForecast,
        tags=["cashflow"],
    )
    def get_cashflow_forecast(
        sme_id: str,
        engine: Annotated[CashflowAnalysisEngine, Depends(get_cashflow_engine)],
        active_store: Annotated[ConsentStore, Depends(get_consent_store)],
    ) -> CashflowForecast:
        """Compute 26-week Reference Cash Position B(k), buffer, and funding needs (T-01, T-09)."""
        normalized_sme = sme_id.strip()
        if active_store.get_active_consent(normalized_sme, "core_banking") is None:
            raise ConsentRequiredError(normalized_sme, "core_banking")
        try:
            return engine.forecast(normalized_sme)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
            ) from exc

    @application.get(
        "/api/v1/cashflow/analyze/{sme_id}",
        response_model=CaseCashflowAnalysis,
        tags=["cashflow"],
    )
    def get_cashflow_analysis(
        sme_id: str,
        engine: Annotated[CashflowAnalysisEngine, Depends(get_cashflow_engine)],
        active_store: Annotated[ConsentStore, Depends(get_consent_store)],
        invoice_id: Annotated[str | None, Query()] = None,
        delay_days: Annotated[int | None, Query(ge=1, le=28)] = None,
    ) -> CaseCashflowAnalysis:
        """Analyze cash gap, repayment sources, pricing, and stress test (T-08, T-44)."""
        normalized_sme = sme_id.strip()
        for scope in ("core_banking", "cic", "e_invoice"):
            if active_store.get_active_consent(normalized_sme, scope) is None:
                raise ConsentRequiredError(normalized_sme, scope)
        if (invoice_id is None) != (delay_days is None):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Cần truyền đủ cả invoice_id và delay_days khi chạy stress-test.",
            )
        scenario = (
            (invoice_id.strip(), delay_days) if invoice_id and delay_days is not None else None
        )
        try:
            return engine.analyze(normalized_sme, scenario=scenario)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
            ) from exc

    @application.get(
        "/api/v1/cashflow/evaluate/{sme_id}",
        response_model=CaseCashflowAnalysis,
        tags=["cashflow"],
    )
    def get_cashflow_evaluation(
        sme_id: str,
        engine: Annotated[CashflowAnalysisEngine, Depends(get_cashflow_engine)],
        active_store: Annotated[ConsentStore, Depends(get_consent_store)],
        invoice_id: Annotated[str | None, Query()] = None,
        delay_days: Annotated[int | None, Query(ge=1, le=28)] = None,
    ) -> CaseCashflowAnalysis:
        """Return ranked financing options and closest VPBank alternative (T-44, Section 6.3)."""
        return get_cashflow_analysis(
            sme_id=sme_id,
            engine=engine,
            active_store=active_store,
            invoice_id=invoice_id,
            delay_days=delay_days,
        )

    @application.get(
        "/api/v1/diagnosis/{sme_id}",
        response_model=DiagnosisReport,
        tags=["diagnosis"],
    )
    def get_diagnosis(
        sme_id: str,
        engine: Annotated[DiagnosisEngine, Depends(get_diagnosis_engine)],
        active_store: Annotated[ConsentStore, Depends(get_consent_store)],
    ) -> DiagnosisReport:
        """Root-cause diagnosis + proposed non-credit levers (BR-03, Khoi 1)."""
        normalized_sme = sme_id.strip()
        require_consents(active_store, normalized_sme, ("core_banking", "e_invoice"))
        return engine.diagnose(normalized_sme)

    @application.post(
        "/api/v1/diagnosis/{sme_id}/optimize",
        response_model=OptimizeResponse,
        tags=["diagnosis"],
    )
    def post_optimize(
        sme_id: str,
        payload: OptimizeRequest,
        optimizer: Annotated[NonCreditOptimizer, Depends(get_non_credit_optimizer)],
        active_store: Annotated[ConsentStore, Depends(get_consent_store)],
    ) -> OptimizeResponse:
        """Simulate selected non-credit levers and recompute funding need (BR-04)."""
        normalized_sme = sme_id.strip()
        require_consents(active_store, normalized_sme, ("core_banking", "e_invoice"))
        try:
            return optimizer.optimize(normalized_sme, payload)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
            ) from exc

    @application.post(
        "/api/v1/stress-test/{sme_id}",
        response_model=StressTestResponse,
        tags=["stress"],
    )
    def post_stress_test(
        sme_id: str,
        payload: StressTestRequest,
        orchestrator: Annotated[StressTestOrchestrator, Depends(get_stress_orchestrator)],
        active_store: Annotated[ConsentStore, Depends(get_consent_store)],
    ) -> StressTestResponse:
        """Stress-test a repayment source and auto-adjust the recommendation (BR-07)."""
        normalized_sme = sme_id.strip()
        require_consents(active_store, normalized_sme, ("core_banking", "cic", "e_invoice"))
        try:
            return orchestrator.run(normalized_sme, payload.invoice_id, payload.delay_days)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
            ) from exc

    @application.post(
        "/api/v1/advisory/{sme_id}/chat",
        response_model=AdvisoryChatResponse,
        tags=["advisory"],
    )
    def post_advisory_chat(
        sme_id: str,
        payload: AdvisoryChatRequest,
        service: Annotated[AdvisoryService, Depends(get_advisory_service)],
        active_store: Annotated[ConsentStore, Depends(get_consent_store)],
    ) -> AdvisoryChatResponse:
        """RM asks in natural language; AI orchestrates engine tools and narrates (BR-07)."""
        normalized_sme = sme_id.strip()
        require_consents(active_store, normalized_sme, ("core_banking", "cic", "e_invoice"))
        try:
            return service.chat(normalized_sme, payload.message)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
            ) from exc

    @application.get(
        "/api/v1/credit-file/{sme_id}/{ma_san_pham}",
        response_model=CreditFileChecklist,
        tags=["rules"],
    )
    def get_credit_file_checklist(
        sme_id: str,
        ma_san_pham: str,
        resolved_db: Annotated[Path, Depends(get_db_path)],
        active_store: Annotated[ConsentStore, Depends(get_consent_store)],
    ) -> CreditFileChecklist:
        """List missing/available credit documents for one product option (BR-11)."""
        normalized_sme = sme_id.strip()
        require_consents(active_store, normalized_sme, ("cic",))
        with get_readonly_connection(resolved_db) as conn:
            product = conn.execute(
                "SELECT ten_san_pham FROM financing_products WHERE ma_san_pham = ?",
                (ma_san_pham.strip(),),
            ).fetchone()
            if product is None:
                raise ProductNotFoundError(ma_san_pham.strip())
            rows = conn.execute(
                "SELECT ten_ho_so, trang_thai FROM credit_file_items WHERE sme_id = ?",
                (normalized_sme,),
            ).fetchall()
        missing = [str(r["ten_ho_so"]) for r in rows if str(r["trang_thai"]) == "thieu"]
        available = [str(r["ten_ho_so"]) for r in rows if str(r["trang_thai"]) != "thieu"]
        return CreditFileChecklist(
            sme_id=normalized_sme,
            ma_san_pham=ma_san_pham.strip(),
            ten_san_pham=str(product["ten_san_pham"]),
            missing_documents=missing,
            available_documents=available,
            provenance=Provenance(
                source_system="credit_file_checklist",
                source_tables=["credit_file_items", "financing_products"],
                record_ids=[normalized_sme, ma_san_pham.strip()],
                query_sme_id=normalized_sme,
            ),
        )

    @application.post(
        "/api/v1/review/sessions",
        response_model=ReviewSessionOut,
        status_code=status.HTTP_201_CREATED,
        tags=["review"],
    )
    def create_review_session(
        payload: ReviewSessionCreate,
        request: Request,
        engine: Annotated[CashflowAnalysisEngine, Depends(get_cashflow_engine)],
        active_store: Annotated[ConsentStore, Depends(get_consent_store)],
    ) -> ReviewSessionOut:
        """Snapshot the current analysis into a draft review session (BR-10)."""
        normalized_sme = payload.sme_id.strip()
        require_consents(active_store, normalized_sme, ("core_banking", "cic", "e_invoice"))
        store = get_review_store(request)
        analysis = engine.analyze(normalized_sme)
        return store.create_session(
            normalized_sme, payload.created_by, analysis.model_dump(mode="json")
        )

    @application.get(
        "/api/v1/review/sessions/{session_id}",
        response_model=ReviewSessionOut,
        tags=["review"],
    )
    def get_review_session(session_id: str, request: Request) -> ReviewSessionOut:
        """Load a review session with revisions and audit trail."""
        return get_review_store(request).get_session(session_id.strip())

    @application.post(
        "/api/v1/review/sessions/{session_id}/submit",
        response_model=ReviewSessionOut,
        tags=["review"],
    )
    def submit_review_session(
        session_id: str, payload: ReviewActionRequest, request: Request
    ) -> ReviewSessionOut:
        """Move a draft/returned session into review."""
        return get_review_store(request).act(
            session_id.strip(), "submit", payload.actor, payload.reason
        )

    @application.post(
        "/api/v1/review/sessions/{session_id}/edit",
        response_model=ReviewSessionOut,
        tags=["review"],
    )
    def edit_review_session(
        session_id: str, payload: ReviewEditRequest, request: Request
    ) -> ReviewSessionOut:
        """RM edits amount/product; creates a new revision and resets to draft."""
        overrides = {
            k: v
            for k, v in {
                "amount_vnd": payload.amount_vnd,
                "ma_san_pham": payload.ma_san_pham,
            }.items()
            if v is not None
        }
        return get_review_store(request).act(
            session_id.strip(),
            "edit",
            payload.actor,
            overrides=overrides,
            note=payload.note,
        )

    @application.post(
        "/api/v1/review/sessions/{session_id}/return",
        response_model=ReviewSessionOut,
        tags=["review"],
    )
    def return_review_session(
        session_id: str, payload: ReviewActionRequest, request: Request
    ) -> ReviewSessionOut:
        """Return the session to draft with a mandatory reason."""
        return get_review_store(request).act(
            session_id.strip(), "return", payload.actor, payload.reason
        )

    @application.post(
        "/api/v1/review/sessions/{session_id}/approve",
        response_model=ReviewSessionOut,
        tags=["review"],
    )
    def approve_review_session(
        session_id: str, payload: ReviewActionRequest, request: Request
    ) -> ReviewSessionOut:
        """RM approves the current revision."""
        return get_review_store(request).act(
            session_id.strip(), "approve", payload.actor, payload.reason
        )

    @application.post(
        "/api/v1/review/sessions/{session_id}/publish",
        response_model=ReviewSessionOut,
        tags=["review"],
    )
    def publish_review_session(
        session_id: str, payload: ReviewActionRequest, request: Request
    ) -> ReviewSessionOut:
        """Publish to the SME; only an approved revision can be published."""
        return get_review_store(request).act(
            session_id.strip(), "publish", payload.actor, payload.reason
        )

    return application


app = create_app()
