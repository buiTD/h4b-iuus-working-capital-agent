"""FastAPI application entrypoint for AI Working Capital Financing Agent."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse

from app.cashflow.engine import CashflowAnalysisEngine
from app.cashflow.models import CaseCashflowAnalysis, CashflowForecast
from app.config import AS_OF_DATE, NON_APPROVAL_DISCLAIMER, DatasetConfigError, load_settings
from app.db import get_dataset_health
from app.mocks.cic import MockCICService
from app.mocks.core_banking import MockCoreBankingService
from app.mocks.einvoice import MockEInvoiceService
from app.mocks.models import CICReportResponse, CoreBankingResponse, EInvoiceResponse
from app.rules.appendix_a import AppendixARuleEngine
from app.rules.models import (
    CaseEligibilitySummary,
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


def create_app(
    db_path: Path | str | None = None,
    consent_store: ConsentStore | None = None,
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
        for scope in ("core_banking", "cic"):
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

    return application


app = create_app()
