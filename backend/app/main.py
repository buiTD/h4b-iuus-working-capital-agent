"""FastAPI application entrypoint for AI Working Capital Financing Agent."""

from __future__ import annotations

import logging
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from statistics import median
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response, status
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.cashflow.engine import CashflowAnalysisEngine
from app.cashflow.models import CaseCashflowAnalysis, CashflowForecast
from app.config import AS_OF_DATE, NON_APPROVAL_DISCLAIMER, DatasetConfigError, load_settings
from app.db import get_dataset_health, get_readonly_connection
from app.diagnosis.models import DiagnosisReport, OptimizeRequest, OptimizeResponse
from app.diagnosis.non_credit import NonCreditOptimizer
from app.diagnosis.root_cause import DiagnosisEngine
from app.llm.client import LLMClient
from app.llm.models import (
    AdvisoryChatRequest,
    AdvisoryChatResponse,
    CacheDashboard,
    ScenarioTraceOut,
    SuggestedScenario,
)
from app.llm.service import AdvisoryService
from app.llm.trace_store import ScenarioTraceStore
from app.mocks.cic import MockCICService
from app.mocks.core_banking import MockCoreBankingService
from app.mocks.einvoice import MockEInvoiceService
from app.mocks.models import CICReportResponse, CoreBankingResponse, EInvoiceResponse, Provenance
from app.mocks.simulation import MockCondition, simulate_dependency
from app.openapi_docs import install_openapi
from app.review.models import (
    CustomerAdvisoryOut,
    ReviewActionRequest,
    ReviewApproveRequest,
    ReviewEditRequest,
    ReviewPublishRequest,
    ReviewScenarioChangeRequest,
    ReviewSessionCreate,
    ReviewSessionOut,
)
from app.review.store import REVIEW_STATE_HEADER, ReviewStore, ReviewWorkflowError
from app.rules.appendix_a import AppendixARuleEngine
from app.rules.models import (
    CaseEligibilitySummary,
    CreditFileChecklist,
    ProductEligibilityResult,
    ProductNotFoundError,
)
from app.runtime_db import application_database_location, shared_database
from app.security.access import (
    DEMO_CASES,
    AssignedAccount,
    Assignment,
    Credentials,
    Identity,
    WorkspaceIdentityOut,
    WorkspaceLoginOut,
    access_store,
    action_actor,
    assigned_cases,
    auth_required,
    bearer_token,
    require_case_access,
    require_identity,
    sign_in_required,
)
from app.security.consent import (
    ALL_CONSENT_SCOPES,
    CONSENT_TOKEN_HEADER,
    ConsentGrantOut,
    ConsentRecord,
    ConsentRequest,
    ConsentRequiredError,
    ConsentStore,
    CrossCustomerAccessError,
    SMENotFoundError,
    collect_consent_ids,
    consent_mode,
    issue_consent_token,
    parse_consent_tokens,
    presented_consents,
    require_consents,
)
from app.security.pii import redact_text_for_log
from app.stress.models import StressPresetResponse, StressTestRequest, StressTestResponse
from app.stress.orchestrator import StressTestOrchestrator
from app.workspace import (
    HandoverFact,
    HandoverMode,
    HandoverOut,
    MonitoringEvent,
    PortfolioCase,
    PortfolioOut,
    ProductivityOut,
    SavedScenario,
    WorkspaceAlert,
    WorkspaceStore,
    latest_publication,
    monitor,
    portfolio_baseline,
    prioritize_handover,
    published_handover_facts,
)

logger = logging.getLogger("h4b_wc_agent")


def workspace_identity_out(identity: Identity | None) -> WorkspaceIdentityOut:
    return WorkspaceIdentityOut(
        username=identity.username if identity else "sandbox",
        role=identity.role if identity else "sandbox",
        cases=list(identity.cases) if identity else list(DEMO_CASES),
        workspace_storage="shared"
        if shared_database()
        else ("temporary" if consent_mode() == "token" else "local"),
    )


def require_workspace_admin(
    request: Request, detail: str = "Chỉ quản trị viên được quản lý phân công hồ sơ."
) -> None:
    identity: Identity | None = getattr(request.state, "identity", None)
    if identity is None or identity.role != "admin":
        raise HTTPException(403, detail)


@lru_cache(maxsize=8)
def _workspace_store(location: str) -> WorkspaceStore:
    return WorkspaceStore(location)


def get_workspace_store() -> WorkspaceStore:
    return _workspace_store(application_database_location())


def get_db_path(request: Request) -> Path:
    """Resolve and validate H4B_DATA_DB from app state or environment."""
    settings = load_settings(request.app.state.explicit_db_path)
    return settings.data_db_path


def get_consent_store(request: Request) -> ConsentStore:
    """Return the app's consent store, separate from the read-only case dataset."""
    store = request.app.state.consent_store
    if store is None:
        store = ConsentStore(application_database_location())
        request.app.state.consent_store = store
    return store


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


def get_trace_store(request: Request) -> ScenarioTraceStore:
    """Return the app's ScenarioTraceStore, lazily bound to H4B_APP_DB."""
    store = request.app.state.trace_store
    if store is None:
        store = ScenarioTraceStore(application_database_location())
        request.app.state.trace_store = store
    return store


def get_advisory_service(
    resolved_db: Annotated[Path, Depends(get_db_path)],
    active_trace_store: Annotated[ScenarioTraceStore, Depends(get_trace_store)],
) -> AdvisoryService:
    """Build the advisory chat service (LLM when configured, fallback otherwise)."""
    return AdvisoryService(resolved_db, trace_store=active_trace_store)


def _build_customer_advisory(
    *,
    session: ReviewSessionOut,
    revision_id: str,
    revision_no: int,
    note: str,
    payload: dict[str, Any],
    consent_ids: list[str],
    resolved_db: Path,
) -> CustomerAdvisoryOut:
    """Assemble customer-facing advisory strictly from an approved/published revision."""
    analysis: dict[str, Any] = payload.get("analysis") or {}
    overrides: dict[str, Any] = payload.get("overrides") or {}
    forecast: dict[str, Any] = analysis.get("forecast") or {}

    top_option: dict[str, Any] | None = (
        dict(analysis["top_option"]) if analysis.get("top_option") else None
    )
    scenario_result = analysis.get("scenario") or {}
    decision = str(analysis.get("decision") or "")
    if scenario_result.get("horizon_exceeded"):
        decision = "insufficient_evidence"
    if decision in {
        "no_action",
        "monitor_buffer",
        "do_not_borrow_structural",
        "insufficient_evidence",
    }:
        top_option = None
    elif overrides.get("ma_san_pham"):
        target_code = str(overrides["ma_san_pham"]).strip()
        matched = next(
            (
                dict(opt)
                for opt in analysis.get("ranked_options", analysis.get("evaluations", []))
                if opt.get("ma_san_pham") == target_code and opt.get("eligible")
            ),
            None,
        )
        if not top_option or target_code != top_option.get("ma_san_pham"):
            top_option = matched
            if matched is None:
                decision = "insufficient_evidence"
            elif decision == "conditional_financing" and not matched.get("ready"):
                decision = "defer_and_restructure"
    if overrides.get("amount_vnd") is not None and top_option is not None:
        estimated_amount = top_option.get("amount_vnd")
        override_amount = int(overrides["amount_vnd"])
        if override_amount != estimated_amount:
            top_option["original_amount_vnd"] = estimated_amount
            top_option["amount_vnd"] = override_amount
            # Cost and readiness belong to the engine-sized terms in the snapshot.
            for field in (
                "estimated_cost_vnd",
                "draw_date",
                "payoff_date",
                "days_used",
                "pricing_evidence",
                "score_evidence",
            ):
                top_option[field] = None
            top_option["repayment_sources"] = []
            top_option["ready"] = False
            top_option["risk_note"] = (
                "Số tiền do RM điều chỉnh. Cần định giá và kiểm tra lại nguồn trả."
            )
            if decision == "conditional_financing":
                decision = (
                    "partial_financing"
                    if 0 < override_amount < int(forecast.get("funding_need_26w_vnd") or 0)
                    else "defer_and_restructure"
                )

    if decision not in {"conditional_financing", "partial_financing"}:
        top_option = None
    repayment_sources = top_option.get("repayment_sources", []) if top_option else []
    rationale, next_step = {
        "conditional_financing": (
            "Bù phần thiếu hụt để chi trả đúng kỳ, dựa trên lịch thu và nguồn trả đã mô phỏng.",
            "Xác nhận lịch thu, lịch giải ngân và chi phí thực tế trước khi quyết định.",
        ),
        "partial_financing": (
            "Phương án chỉ hỗ trợ một phần nhu cầu hoặc cần kiểm tra lại sau khi chỉnh số tiền.",
            "Xác nhận nguồn tiền còn thiếu và kiểm tra lại chi phí, lịch trả trước khi vay.",
        ),
        "no_action": (
            "Dòng tiền dự kiến đủ chi và giữ được mức dự phòng.",
            "Cập nhật dự báo khi lịch thu hoặc lịch chi thay đổi.",
        ),
        "monitor_buffer": (
            "Dòng tiền đủ chi theo dự báo, nhưng có thời điểm thấp hơn mức dự phòng.",
            "Theo dõi số dư và giữ khoản dự phòng cho các kỳ chi lớn.",
        ),
        "do_not_borrow_structural": (
            "Dòng tiền thiếu do hoạt động kinh doanh thua lỗ kéo dài.",
            "Rà soát giá bán và chi phí vận hành trước khi cân nhắc vay.",
        ),
        "insufficient_evidence": (
            "Chưa đủ dữ liệu để xác nhận nguồn trả trong kỳ dự báo.",
            "Bổ sung chứng từ và lịch thu cập nhật để đánh giá lại.",
        ),
    }.get(
        decision,
        (
            "Các phương án hiện có chưa bảo đảm khả năng trả nợ.",
            "Thử điều chỉnh lịch thu, lịch trả nhà cung cấp hoặc bổ sung vốn chủ rồi đánh giá lại.",
        ),
    )

    if "checklist" in analysis:
        checklist = analysis["checklist"]
        missing_docs = [str(doc["ten_ho_so"]) for doc in checklist if doc["missing"]]
        available_docs = [str(doc["ten_ho_so"]) for doc in checklist if not doc["missing"]]
    else:
        # Compatibility for revisions created before the checklist was part of the analysis.
        with get_readonly_connection(resolved_db) as conn:
            doc_rows = conn.execute(
                "SELECT ten_ho_so, trang_thai FROM credit_file_items WHERE sme_id = ?",
                (session.sme_id,),
            ).fetchall()
        missing_docs = [str(r["ten_ho_so"]) for r in doc_rows if str(r["trang_thai"]) == "thieu"]
        available_docs = [str(r["ten_ho_so"]) for r in doc_rows if str(r["trang_thai"]) != "thieu"]

    approve_entry = next(
        (
            e
            for e in reversed(session.audit_trail)
            if e.action == "approve" and e.revision_no == revision_no
        ),
        None,
    )
    publish_entry = next(
        (
            e
            for e in reversed(session.audit_trail)
            if e.action == "publish" and e.revision_no == revision_no
        ),
        None,
    )
    exported_status = "published" if publish_entry else "approved"

    return CustomerAdvisoryOut(
        session_id=session.session_id,
        sme_id=session.sme_id,
        status=exported_status,
        exported_revision_no=revision_no,
        revision_id=revision_id,
        approved_by=approve_entry.actor if approve_entry else session.created_by,
        approved_at=approve_entry.created_at if approve_entry else session.created_at,
        published_by=publish_entry.actor if publish_entry else None,
        published_at=publish_entry.created_at if publish_entry else None,
        decision=decision,
        funding_need_13w_vnd=int(forecast.get("funding_need_13w_vnd") or 0),
        funding_need_26w_vnd=int(forecast.get("funding_need_26w_vnd") or 0),
        factual_deficit_vnd=int(forecast.get("factual_deficit_vnd") or 0),
        safety_buffer_vnd=int(forecast.get("safety_buffer_vnd") or 0),
        recommended_product=top_option,
        repayment_sources=repayment_sources,
        vpbank_alternative=(
            None if decision == "insufficient_evidence" else analysis.get("vpbank_alternative")
        ),
        scenario_applied=(
            {
                "invoice_id": scenario_result["invoice_id"],
                "delay_days": scenario_result["delay_days"],
            }
            if scenario_result.get("invoice_id")
            else None
        ),
        rm_note=redact_text_for_log(note),
        missing_documents=missing_docs,
        available_documents=available_docs,
        decision_rationale=rationale,
        customer_next_steps=[next_step],
        non_credit_actions=analysis.get("non_credit_actions", []),
        provenance=Provenance(
            source_system="rm_review_customer_advisory",
            source_tables=[
                "review_sessions",
                "review_revisions",
                "credit_file_items",
                "working_capital_cases",
            ],
            record_ids=[session.session_id, revision_id, *consent_ids],
            query_sme_id=session.sme_id,
        ),
    )


def get_review_store(request: Request) -> ReviewStore:
    """Return the app's ReviewStore, lazily bound to H4B_APP_DB (separate from dataset)."""
    store = request.app.state.review_store
    if store is None:
        store = ReviewStore(application_database_location())
        request.app.state.review_store = store
    header = request.headers.get(REVIEW_STATE_HEADER)
    if (
        header
        and not store.shared
        and not auth_required()
        and not getattr(request.state, "review_rehydrated", False)
    ):
        # Serverless: the session may have been created on another instance.
        request.state.review_rehydrated = True
        settings = load_settings(request.app.state.explicit_db_path)
        engine = CashflowAnalysisEngine(settings.data_db_path)

        def build_analysis(sme_id: str, scenario: dict[str, Any] | None) -> dict[str, Any]:
            scenario = scenario or {}
            scenario_tuple = (
                (str(scenario["invoice_id"]), int(scenario["delay_days"]))
                if scenario.get("invoice_id")
                else None
            )
            levers = scenario.get("non_credit")
            non_credit = OptimizeRequest.model_validate(levers) if levers else None
            return engine.analyze(
                sme_id, scenario=scenario_tuple, non_credit=non_credit
            ).model_dump(mode="json")

        store.rehydrate(header, build_analysis)
    return store


def create_app(
    db_path: Path | str | None = None,
    consent_store: ConsentStore | None = None,
    review_store: ReviewStore | None = None,
    trace_store: ScenarioTraceStore | None = None,
) -> FastAPI:
    """Build FastAPI app with configurable H4B_DATA_DB path and ConsentStore."""
    application = FastAPI(
        title="H4B AI Working Capital Financing Agent",
        version="0.1.0",
        description=(
            "Backend API & simulated external services (CIC, Core Banking, e-Invoice) "
            "reading synthetic dataset via H4B_DATA_DB in read-only mode."
        ),
        dependencies=[Depends(require_identity)],
    )

    store = consent_store
    if store is None and db_path is not None and not shared_database():
        store = (
            ConsentStore() if not auth_required() else ConsentStore(application_database_location())
        )
    application.state.consent_store = store
    application.state.explicit_db_path = db_path
    application.state.review_store = review_store
    application.state.trace_store = trace_store

    @application.exception_handler(RequestValidationError)
    async def handle_validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        if request.url.path == "/api/v1/auth/session":
            return JSONResponse(
                status_code=422, content={"detail": "Thông tin đăng nhập không hợp lệ."}
            )
        return await request_validation_exception_handler(request, exc)

    @application.get("/api/v1/auth/config", tags=["workspace access"])
    def workspace_config() -> dict[str, bool]:
        return {"login_required": auth_required(), "shared_database": shared_database()}

    @application.post("/api/v1/auth/session", tags=["workspace access"])
    def workspace_login(credentials: Credentials) -> WorkspaceLoginOut:
        if not auth_required():
            raise HTTPException(404, "Workspace đang ở chế độ mô phỏng.")
        session = access_store().login(credentials)
        if session is None:
            raise HTTPException(401, "Sai tên tài khoản hoặc mật khẩu.")
        token, identity = session
        return WorkspaceLoginOut(token=token, identity=workspace_identity_out(identity))

    @application.delete("/api/v1/auth/session", tags=["workspace access"])
    def workspace_logout(request: Request) -> dict[str, bool]:
        if auth_required():
            token = bearer_token(request)
            if not token or not access_store().logout(token):
                raise sign_in_required()
        return {"signed_out": True}

    @application.get("/api/v1/auth/me", tags=["workspace access"])
    def workspace_identity(request: Request) -> WorkspaceIdentityOut:
        return workspace_identity_out(getattr(request.state, "identity", None))

    @application.get("/api/v1/auth/assignments", tags=["workspace access"])
    def workspace_assignments(request: Request) -> list[AssignedAccount]:
        require_workspace_admin(request)
        return access_store().assignments()

    @application.post("/api/v1/auth/assignments", tags=["workspace access"])
    def workspace_assign(
        assignment: Assignment,
        request: Request,
        resolved_db: Annotated[Path, Depends(get_db_path)],
    ) -> dict[str, bool]:
        require_workspace_admin(request)
        AppendixARuleEngine(resolved_db).load_case(assignment.sme_id)
        if not access_store().assign(assignment):
            raise HTTPException(404, "Không tìm thấy tài khoản RM hoặc Reviewer.")
        return {"assigned": True}

    @application.middleware("http")
    async def redact_request_logs(request: Request, call_next: Any) -> Any:
        # Consent tokens let any serverless instance verify consent recorded elsewhere.
        tokens = (
            ()
            if auth_required() or shared_database()
            else parse_consent_tokens(request.headers.get(CONSENT_TOKEN_HEADER))
        )
        with presented_consents(tokens):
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
            content={
                "error": "REVIEW_WORKFLOW_ERROR",
                "reason_code": exc.reason_code,
                "detail": str(exc),
            },
        )

    @application.exception_handler(CrossCustomerAccessError)
    async def handle_cross_customer_error(
        _request: Request, exc: CrossCustomerAccessError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_403_FORBIDDEN,
            content={
                "error": "CROSS_CUSTOMER_ACCESS_DENIED",
                "detail": str(exc),
                "session_id": exc.session_id,
                "expected_sme_id": exc.expected_sme_id,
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
        response_model=ConsentGrantOut,
        status_code=status.HTTP_201_CREATED,
        tags=["consent"],
    )
    def record_consent(
        payload: ConsentRequest,
        request: Request,
        active_store: Annotated[ConsentStore, Depends(get_consent_store)],
    ) -> ConsentGrantOut:
        """Record consent for CIC, Core Banking and e-Invoice access.

        The response carries ``consent_token``. Send it back in the ``X-H4B-Consent``
        header so that every server instance (serverless) can verify the consent.
        """
        require_case_access(request, payload.sme_id.strip())
        action_actor(request, payload.granted_by, "rm")
        record = active_store.record_consent(
            sme_id=payload.sme_id,
            scopes=payload.scopes,
            granted_by=payload.granted_by,
            channel=payload.channel,
            note=payload.note,
        )
        return ConsentGrantOut(**record.model_dump(), consent_token=issue_consent_token(record))

    @application.get("/api/v1/consent/{sme_id}/status", tags=["consent"])
    def consent_status(
        sme_id: str,
        active_store: Annotated[ConsentStore, Depends(get_consent_store)],
    ) -> dict[str, Any]:
        """Effective consent for the case on this instance (app DB + presented token)."""
        normalized = sme_id.strip()
        records = active_store.list_consents(normalized)
        granted = sorted(
            {scope for record in records if not record.revoked for scope in record.scopes}
        )
        missing = [scope for scope in ("cic", "core_banking", "e_invoice") if scope not in granted]
        return {
            "sme_id": normalized,
            "granted_scopes": granted,
            "missing_scopes": missing,
            "all_granted": not missing,
            "any_revoked": any(record.revoked for record in records),
            "consent_mode": consent_mode(),
        }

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

    @application.post("/api/v1/consent/{sme_id}/revoke", tags=["consent"])
    def revoke_case_consents(
        sme_id: str,
        active_store: Annotated[ConsentStore, Depends(get_consent_store)],
    ) -> dict[str, int]:
        """Atomically revoke all active data-access grants for the case."""
        return {"revoked_count": active_store.revoke_all(sme_id)}

    @application.post(
        "/api/v1/consent/{sme_id}/{consent_id}/revoke",
        tags=["consent"],
    )
    def revoke_consent(
        sme_id: str,
        consent_id: str,
        active_store: Annotated[ConsentStore, Depends(get_consent_store)],
    ) -> JSONResponse:
        """Revoke an active consent record owned by sme_id."""
        normalized_sme = sme_id.strip()
        normalized_cid = consent_id.strip()
        revoked = active_store.revoke_consent(normalized_sme, normalized_cid)
        if not revoked:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content={
                    "error": "CONSENT_NOT_FOUND",
                    "detail": (
                        f"Không tìm thấy consent '{normalized_cid}' cho hồ sơ {normalized_sme}."
                    ),
                },
            )
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content={
                "revoked": True,
                "sme_id": normalized_sme,
                "consent_id": normalized_cid,
            },
        )

    @application.get(
        "/api/v1/mocks/cic/{sme_id}",
        response_model=CICReportResponse,
        tags=["mocks"],
    )
    def get_mock_cic(
        sme_id: str,
        response: Response,
        resolved_db: Annotated[Path, Depends(get_db_path)],
        active_store: Annotated[ConsentStore, Depends(get_consent_store)],
        simulation: MockCondition = "normal",
    ) -> CICReportResponse:
        """Fetch simulated CIC credit report (requires 'cic' consent)."""
        require_consents(active_store, sme_id, ("cic",))
        simulate_dependency(response, simulation)
        return MockCICService(resolved_db, active_store).get_report(sme_id)

    @application.get(
        "/api/v1/mocks/core-banking/{sme_id}",
        response_model=CoreBankingResponse,
        tags=["mocks"],
    )
    def get_mock_core_banking(
        sme_id: str,
        response: Response,
        resolved_db: Annotated[Path, Depends(get_db_path)],
        active_store: Annotated[ConsentStore, Depends(get_consent_store)],
        recent_limit: Annotated[int, Query(ge=0, le=100)] = 20,
        simulation: MockCondition = "normal",
    ) -> CoreBankingResponse:
        """Fetch simulated Core Banking snapshot (requires 'core_banking' consent)."""
        require_consents(active_store, sme_id, ("core_banking",))
        simulate_dependency(response, simulation)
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
        response: Response,
        resolved_db: Annotated[Path, Depends(get_db_path)],
        active_store: Annotated[ConsentStore, Depends(get_consent_store)],
        top_n: Annotated[int, Query(ge=1, le=50)] = 10,
        simulation: MockCondition = "normal",
    ) -> EInvoiceResponse:
        """Fetch simulated e-Invoice & AR/AP snapshot (requires 'e_invoice' consent)."""
        require_consents(active_store, sme_id, ("e_invoice",))
        simulate_dependency(response, simulation)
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
        """Compute 26-week Reference Cash Position B(k), buffer, funding needs (T-01, T-09)
        and the BR-02 decision-matrix branch for the Decision Banner."""
        normalized_sme = sme_id.strip()
        if active_store.get_active_consent(normalized_sme, "core_banking") is None:
            raise ConsentRequiredError(normalized_sme, "core_banking")
        try:
            return engine.forecast_with_branch(normalized_sme)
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

    @application.post(
        "/api/v1/cashflow/evaluate/{sme_id}",
        response_model=CaseCashflowAnalysis,
        tags=["cashflow"],
    )
    def evaluate_confirmed_non_credit(
        sme_id: str,
        payload: OptimizeRequest,
        engine: Annotated[CashflowAnalysisEngine, Depends(get_cashflow_engine)],
        active_store: Annotated[ConsentStore, Depends(get_consent_store)],
    ) -> CaseCashflowAnalysis:
        """Recalculate the financing decision under the RM-selected non-credit assumptions."""
        normalized_sme = sme_id.strip()
        require_consents(active_store, normalized_sme, ("core_banking", "cic", "e_invoice"))
        try:
            return engine.analyze(normalized_sme, non_credit=payload)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
            ) from exc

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
            return orchestrator.run(
                normalized_sme,
                payload.invoice_id,
                payload.delay_days,
                non_credit=payload.non_credit,
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
            ) from exc

    @application.post(
        "/api/v1/stress-test/{sme_id}/presets",
        response_model=StressPresetResponse,
        tags=["stress"],
    )
    def post_stress_presets(
        sme_id: str,
        orchestrator: Annotated[StressTestOrchestrator, Depends(get_stress_orchestrator)],
        active_store: Annotated[ConsentStore, Depends(get_consent_store)],
        invoice_id: str | None = None,
        payload: OptimizeRequest | None = None,
    ) -> StressPresetResponse:
        """Run default +7/+14/+28-day delay presets (Section 8.4)."""
        normalized_sme = sme_id.strip()
        require_consents(active_store, normalized_sme, ("core_banking", "cic", "e_invoice"))
        try:
            return orchestrator.run_presets(normalized_sme, invoice_id, non_credit=payload)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
            ) from exc

    @application.get("/api/v1/advisory/status", tags=["advisory"])
    def get_advisory_status() -> dict[str, bool]:
        """Report whether the runtime has a provider configured without calling it."""
        return {"llm_configured": LLMClient().is_configured}

    @application.get("/api/v1/advisory/cache-metrics", tags=["advisory"])
    def advisory_cache_metrics(
        request: Request,
        response: Response,
        traces: Annotated[ScenarioTraceStore, Depends(get_trace_store)],
    ) -> CacheDashboard:
        """Return workspace-level prompt cache counters for the authenticated admin."""
        require_workspace_admin(request, "Chỉ quản trị viên được xem số liệu cache của AI.")
        response.headers["Cache-Control"] = "private, no-store"
        return traces.cache_dashboard()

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

        def check_consent() -> None:
            require_consents(active_store, normalized_sme, ("core_banking", "cic", "e_invoice"))

        check_consent()
        try:
            return service.chat(
                normalized_sme,
                payload.message,
                payload.context,
                check_consent,
                non_credit=payload.non_credit,
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
            ) from exc

    @application.get(
        "/api/v1/advisory/{sme_id}/traces",
        response_model=list[ScenarioTraceOut],
        tags=["advisory"],
    )
    def get_advisory_traces(
        sme_id: str,
        service: Annotated[AdvisoryService, Depends(get_advisory_service)],
        active_store: Annotated[ConsentStore, Depends(get_consent_store)],
        limit: Annotated[int, Query(ge=1, le=100)] = 20,
    ) -> list[ScenarioTraceOut]:
        """List PII-masked AI scenario traces strictly scoped to sme_id."""
        normalized_sme = sme_id.strip()
        require_consents(active_store, normalized_sme, ("core_banking", "cic", "e_invoice"))
        return service.list_traces(normalized_sme, limit=limit)

    @application.get(
        "/api/v1/advisory/{sme_id}/suggested-scenarios",
        response_model=list[SuggestedScenario],
        tags=["advisory"],
    )
    def get_suggested_scenarios(
        sme_id: str,
        service: Annotated[AdvisoryService, Depends(get_advisory_service)],
        active_store: Annotated[ConsentStore, Depends(get_consent_store)],
    ) -> list[SuggestedScenario]:
        """Return 1-click deterministic stress scenarios derived from top candidates."""
        normalized_sme = sme_id.strip()
        require_consents(active_store, normalized_sme, ("core_banking", "cic", "e_invoice"))
        return service.suggest_scenarios(normalized_sme)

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
        require_case_access(request, normalized_sme)
        actor = action_actor(request, payload.created_by, "rm")
        require_consents(active_store, normalized_sme, ("core_banking", "cic", "e_invoice"))
        if (payload.invoice_id is None) != (payload.delay_days is None):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Cần truyền đủ cả invoice_id và delay_days khi tạo phiên theo kịch bản.",
            )
        scenario_tuple = (
            (payload.invoice_id.strip(), payload.delay_days)
            if payload.invoice_id and payload.delay_days is not None
            else None
        )
        scenario_meta = (
            {"invoice_id": scenario_tuple[0], "delay_days": scenario_tuple[1]}
            if scenario_tuple is not None
            else None
        )
        if payload.non_credit is not None:
            scenario_meta = {
                **(scenario_meta or {}),
                "non_credit": payload.non_credit.model_dump(mode="json"),
            }
        try:
            analysis = engine.analyze(
                normalized_sme, scenario=scenario_tuple, non_credit=payload.non_credit
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
            ) from exc
        store = get_review_store(request)
        return store.create_session(
            normalized_sme,
            actor,
            analysis.model_dump(mode="json"),
            scenario=scenario_meta,
        )

    @application.get(
        "/api/v1/review/sessions",
        response_model=list[ReviewSessionOut],
        tags=["review"],
    )
    def list_review_sessions(
        sme_id: Annotated[str, Query(min_length=1)],
        request: Request,
        active_store: Annotated[ConsentStore, Depends(get_consent_store)],
    ) -> list[ReviewSessionOut]:
        """List case-specific sessions with active access to their full analysis snapshots."""
        normalized_sme = sme_id.strip()
        require_consents(active_store, normalized_sme, ("core_banking", "cic", "e_invoice"))
        return get_review_store(request).list_sessions_for_sme(normalized_sme)

    @application.get(
        "/api/v1/review/sessions/{session_id}",
        response_model=ReviewSessionOut,
        tags=["review"],
    )
    def get_review_session(
        session_id: str,
        request: Request,
        active_store: Annotated[ConsentStore, Depends(get_consent_store)],
        sme_id: Annotated[str | None, Query()] = None,
    ) -> ReviewSessionOut:
        """Load a review session with revisions and audit trail."""
        session = get_review_store(request).get_session(session_id.strip(), expected_sme_id=sme_id)
        require_case_access(request, session.sme_id)
        require_consents(active_store, session.sme_id, ("core_banking", "cic", "e_invoice"))
        return session

    @application.post(
        "/api/v1/review/sessions/{session_id}/submit",
        response_model=ReviewSessionOut,
        tags=["review"],
    )
    def submit_review_session(
        session_id: str,
        payload: ReviewActionRequest,
        request: Request,
        active_store: Annotated[ConsentStore, Depends(get_consent_store)],
        sme_id: Annotated[str | None, Query()] = None,
    ) -> ReviewSessionOut:
        """Move a draft/returned session into review."""
        get_review_session(session_id, request, active_store, sme_id)
        return get_review_store(request).act(
            session_id.strip(),
            "submit",
            action_actor(request, payload.actor, "rm"),
            payload.reason,
            expected_sme_id=sme_id,
        )

    @application.post(
        "/api/v1/review/sessions/{session_id}/edit",
        response_model=ReviewSessionOut,
        tags=["review"],
    )
    def edit_review_session(
        session_id: str,
        payload: ReviewEditRequest,
        request: Request,
        active_store: Annotated[ConsentStore, Depends(get_consent_store)],
        sme_id: Annotated[str | None, Query()] = None,
    ) -> ReviewSessionOut:
        """RM edits amount/product; creates a new revision and resets to draft."""
        get_review_session(session_id, request, active_store, sme_id)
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
            action_actor(request, payload.actor, "rm"),
            overrides=overrides,
            note=payload.note,
            expected_sme_id=sme_id,
        )

    @application.post(
        "/api/v1/review/sessions/{session_id}/scenario",
        response_model=ReviewSessionOut,
        tags=["review"],
    )
    def change_review_scenario(
        session_id: str,
        payload: ReviewScenarioChangeRequest,
        request: Request,
        engine: Annotated[CashflowAnalysisEngine, Depends(get_cashflow_engine)],
        active_store: Annotated[ConsentStore, Depends(get_consent_store)],
        sme_id: Annotated[str | None, Query()] = None,
    ) -> ReviewSessionOut:
        """Re-run analysis under a new scenario, create revision, and reset to draft."""
        store = get_review_store(request)
        session = store.get_session(session_id.strip(), expected_sme_id=sme_id)
        require_case_access(request, session.sme_id)
        actor = action_actor(request, payload.actor, "rm")
        require_consents(active_store, session.sme_id, ("core_banking", "cic", "e_invoice"))
        if (payload.invoice_id is None) != (payload.delay_days is None):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Cần truyền đủ cả invoice_id và delay_days khi đổi kịch bản.",
            )
        scenario_tuple = (
            (payload.invoice_id.strip(), payload.delay_days)
            if payload.invoice_id and payload.delay_days is not None
            else None
        )
        scenario_meta = (
            {"invoice_id": scenario_tuple[0], "delay_days": scenario_tuple[1]}
            if scenario_tuple is not None
            else None
        )
        previous_assumptions = (session.current_payload.get("scenario") or {}).get("non_credit")
        if previous_assumptions:
            scenario_meta = {**(scenario_meta or {}), "non_credit": previous_assumptions}
        try:
            non_credit = (
                OptimizeRequest.model_validate(previous_assumptions)
                if previous_assumptions
                else None
            )
            analysis = engine.analyze(
                session.sme_id, scenario=scenario_tuple, non_credit=non_credit
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
            ) from exc
        default_reason = (
            f"Đổi kịch bản stress {scenario_meta['invoice_id']} "
            f"chậm {scenario_meta['delay_days']} ngày"
            if scenario_tuple
            else "Bỏ giả định chậm thu"
        )
        return store.act(
            session_id.strip(),
            "scenario_change",
            actor,
            reason=payload.reason or default_reason,
            expected_sme_id=sme_id,
            analysis_payload=analysis.model_dump(mode="json"),
            scenario=scenario_meta,
        )

    @application.post(
        "/api/v1/review/sessions/{session_id}/return",
        response_model=ReviewSessionOut,
        tags=["review"],
    )
    def return_review_session(
        session_id: str,
        payload: ReviewActionRequest,
        request: Request,
        active_store: Annotated[ConsentStore, Depends(get_consent_store)],
        sme_id: Annotated[str | None, Query()] = None,
    ) -> ReviewSessionOut:
        """Return the session to draft with a mandatory reason."""
        get_review_session(session_id, request, active_store, sme_id)
        return get_review_store(request).act(
            session_id.strip(),
            "return",
            action_actor(request, payload.actor, "reviewer"),
            payload.reason,
            expected_sme_id=sme_id,
        )

    @application.post(
        "/api/v1/review/sessions/{session_id}/approve",
        response_model=ReviewSessionOut,
        tags=["review"],
    )
    def approve_review_session(
        session_id: str,
        payload: ReviewApproveRequest,
        request: Request,
        active_store: Annotated[ConsentStore, Depends(get_consent_store)],
        sme_id: Annotated[str | None, Query()] = None,
    ) -> ReviewSessionOut:
        """The assigned Reviewer approves the current revision after the required checks.

        Active case consent is also required.

        Missing credit-file documents do not block approval (the advisory lists them for
        the SME), but they are written into the audit trail so the decision is traceable.
        """
        store = get_review_store(request)
        session = store.get_session(session_id.strip(), expected_sme_id=sme_id)
        require_case_access(request, session.sme_id)
        require_consents(active_store, session.sme_id, ("core_banking", "cic", "e_invoice"))
        missing_docs = [
            str(doc)
            for doc in (session.current_payload.get("analysis") or {}).get(
                "missing_credit_docs", []
            )
        ]
        confirmations = (
            "Người duyệt đã kiểm tra số tiền và nguồn trả nợ, "
            "rủi ro và hồ sơ, bản tư vấn gửi khách."
        )
        note = payload.reason.strip()
        return store.act(
            session_id.strip(),
            "approve",
            action_actor(request, payload.actor, "reviewer"),
            f"{confirmations} {note}" if note else confirmations,
            expected_sme_id=sme_id,
            missing_documents=missing_docs,
            expected_revision=payload.revision_no,
        )

    @application.post(
        "/api/v1/review/sessions/{session_id}/publish",
        response_model=ReviewSessionOut,
        tags=["review"],
    )
    def publish_review_session(
        session_id: str,
        payload: ReviewPublishRequest,
        request: Request,
        active_store: Annotated[ConsentStore, Depends(get_consent_store)],
        sme_id: Annotated[str | None, Query()] = None,
    ) -> ReviewSessionOut:
        """Mark the approved advice ready to share with the SME."""
        store = get_review_store(request)
        session = store.get_session(session_id.strip(), expected_sme_id=sme_id)
        require_case_access(request, session.sme_id)
        require_consents(active_store, session.sme_id, ("core_banking", "cic", "e_invoice"))
        return store.act(
            session_id.strip(),
            "publish",
            action_actor(request, payload.actor, "rm"),
            payload.reason,
            expected_sme_id=sme_id,
            expected_revision=payload.revision_no,
        )

    @application.get(
        "/api/v1/review/sessions/{session_id}/customer-advisory",
        response_model=CustomerAdvisoryOut,
        tags=["review"],
    )
    def get_customer_advisory(
        session_id: str,
        request: Request,
        resolved_db: Annotated[Path, Depends(get_db_path)],
        active_store: Annotated[ConsentStore, Depends(get_consent_store)],
        sme_id: Annotated[str | None, Query()] = None,
        revision: Annotated[
            Literal["current", "published"],
            Query(
                description=(
                    "`current` (mặc định): revision hiện tại đã duyệt. `published`: bản đã "
                    "gửi khách gần nhất, xem được cả khi RM đã mở revision nháp mới."
                )
            ),
        ] = "current",
        revision_no: Annotated[
            int | None, Query(ge=1, description="Chỉ xem phiên bản đã chốt này.")
        ] = None,
    ) -> CustomerAdvisoryOut:
        """Export the customer-facing advisory strictly from an approved/published revision."""
        store = get_review_store(request)
        session, rev_id, rev_no, note, rev_payload = store.get_approved_revision_for_export(
            session_id.strip(),
            expected_sme_id=sme_id,
            published=revision == "published",
            revision_no=revision_no,
        )
        require_case_access(request, session.sme_id)
        consent_ids = collect_consent_ids(
            active_store, session.sme_id, ("core_banking", "cic", "e_invoice")
        )
        return _build_customer_advisory(
            session=session,
            revision_id=rev_id,
            revision_no=rev_no,
            note=note,
            payload=rev_payload,
            consent_ids=consent_ids,
            resolved_db=resolved_db,
        )

    @application.get("/api/v1/workspace/portfolio", response_model=PortfolioOut, tags=["workspace"])
    def workspace_portfolio(
        request: Request,
        resolved_db: Annotated[Path, Depends(get_db_path)],
        active_store: Annotated[ConsentStore, Depends(get_consent_store)],
        offset: Annotated[int, Query(ge=0)] = 0,
        limit: Annotated[int, Query(ge=1, le=25)] = 10,
    ) -> PortfolioOut:
        cases = assigned_cases(request)
        page_cases = cases[offset : offset + limit]
        consents = active_store.consents_for(page_cases)
        required_scopes = set(ALL_CONSENT_SCOPES)
        rows = [
            PortfolioCase(
                sme_id=sme_id,
                consented=required_scopes.issubset(
                    scope
                    for record in consents[sme_id]
                    if not record.revoked
                    for scope in record.scopes
                ),
            )
            for sme_id in page_cases
        ]
        readable = [row.sme_id for row in rows if row.consented]
        pending = get_review_store(request).pending_review_cases(readable) if readable else set()
        alerts = get_workspace_store().unresolved_counts(readable) if readable else {}
        dataset_revision = resolved_db.stat().st_mtime_ns
        for row in rows:
            if not row.consented:
                continue
            try:
                baseline = portfolio_baseline(resolved_db, dataset_revision, row.sme_id)
                row.funding_need_vnd = baseline.funding_need_vnd
                row.shortage_within_30_days = baseline.shortage_within_30_days
                row.missing_documents = baseline.missing_documents
                row.repayment_warning = baseline.repayment_warning
                row.awaiting_review = row.sme_id in pending
                row.open_alerts = alerts.get(row.sme_id, 0)
            except (SMENotFoundError, ValueError):
                row.unavailable = True
        return PortfolioOut(
            assigned=len(cases),
            offset=offset,
            cases=rows,
            next_offset=offset + limit if offset + limit < len(cases) else None,
            visible_financial_cases=sum(row.funding_need_vnd is not None for row in rows),
            shortage_within_30_days=sum(row.shortage_within_30_days is True for row in rows),
            awaiting_review=sum(row.awaiting_review is True for row in rows),
            missing_documents=sum(row.missing_documents is True for row in rows),
            repayment_warning=sum(row.repayment_warning is True for row in rows),
            needs_reassessment=sum(bool(row.open_alerts) for row in rows),
        )

    @application.get(
        "/api/v1/workspace/{sme_id}/scenarios",
        response_model=list[SavedScenario],
        tags=["workspace"],
    )
    def workspace_scenarios(
        sme_id: str,
        active_store: Annotated[ConsentStore, Depends(get_consent_store)],
    ) -> list[SavedScenario]:
        require_consents(active_store, sme_id, ALL_CONSENT_SCOPES)
        return get_workspace_store().scenarios(sme_id)

    @application.post(
        "/api/v1/workspace/{sme_id}/scenarios",
        response_model=SavedScenario,
        status_code=201,
        tags=["workspace"],
    )
    def workspace_save_scenario(
        sme_id: str,
        payload: StressTestRequest,
        request: Request,
        orchestrator: Annotated[StressTestOrchestrator, Depends(get_stress_orchestrator)],
        active_store: Annotated[ConsentStore, Depends(get_consent_store)],
    ) -> SavedScenario:
        actor = action_actor(request, "RM sandbox", "rm")
        require_consents(active_store, sme_id, ALL_CONSENT_SCOPES)
        result = post_stress_test(sme_id, payload, orchestrator, active_store)
        require_consents(active_store, sme_id, ALL_CONSENT_SCOPES)
        return get_workspace_store().save_scenario(actor, payload, result)

    @application.get(
        "/api/v1/workspace/{sme_id}/alerts", response_model=list[WorkspaceAlert], tags=["workspace"]
    )
    def workspace_alerts(
        sme_id: str,
        active_store: Annotated[ConsentStore, Depends(get_consent_store)],
    ) -> list[WorkspaceAlert]:
        require_consents(active_store, sme_id, ALL_CONSENT_SCOPES)
        return get_workspace_store().alerts(sme_id)

    @application.post(
        "/api/v1/workspace/{sme_id}/events",
        response_model=WorkspaceAlert,
        status_code=201,
        tags=["workspace"],
    )
    def workspace_simulate(
        sme_id: str,
        payload: MonitoringEvent,
        request: Request,
        engine: Annotated[CashflowAnalysisEngine, Depends(get_cashflow_engine)],
        active_store: Annotated[ConsentStore, Depends(get_consent_store)],
    ) -> WorkspaceAlert:
        actor = action_actor(request, "RM sandbox", "rm")
        require_consents(active_store, sme_id, ALL_CONSENT_SCOPES)
        try:
            sessions = (
                []
                if payload.kind == "consent_revoked"
                else get_review_store(request).list_sessions_for_sme(sme_id)
            )
            alert = monitor(engine, sme_id, payload, actor, sessions)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        if payload.kind == "consent_revoked":
            active_store.revoke_all(sme_id)
        else:
            require_consents(active_store, sme_id, ALL_CONSENT_SCOPES)
        return get_workspace_store().save_alert(alert)

    @application.post(
        "/api/v1/workspace/{sme_id}/alerts/{alert_id}/acknowledge",
        response_model=WorkspaceAlert,
        tags=["workspace"],
    )
    def workspace_acknowledge(
        sme_id: str,
        alert_id: str,
        request: Request,
        active_store: Annotated[ConsentStore, Depends(get_consent_store)],
    ) -> WorkspaceAlert:
        actor = action_actor(request, "RM sandbox", "rm")
        require_consents(active_store, sme_id, ALL_CONSENT_SCOPES)
        alert = get_workspace_store().acknowledge(sme_id, alert_id, actor)
        if alert is None:
            raise HTTPException(404, "Không tìm thấy cảnh báo của hồ sơ.")
        return alert

    @application.get(
        "/api/v1/workspace/{sme_id}/productivity",
        response_model=ProductivityOut,
        tags=["workspace"],
    )
    def workspace_productivity(
        sme_id: str,
        request: Request,
        active_store: Annotated[ConsentStore, Depends(get_consent_store)],
        traces: Annotated[ScenarioTraceStore, Depends(get_trace_store)],
    ) -> ProductivityOut:
        require_consents(active_store, sme_id, ALL_CONSENT_SCOPES)
        sessions = get_review_store(request).list_sessions_for_sme(sme_id)
        completed_minutes = [
            max(
                0,
                (
                    datetime.fromisoformat(first_publish)
                    - datetime.fromisoformat(session.created_at)
                ).total_seconds()
                / 60,
            )
            for session in sessions
            if (
                first_publish := next(
                    (
                        entry.created_at
                        for entry in session.audit_trail
                        if entry.action == "publish"
                    ),
                    None,
                )
            )
            is not None
        ]
        evidence = traces.list_for_sme(sme_id, limit=100)
        return ProductivityOut(
            started_sessions=len(sessions),
            published_sessions=len(completed_minutes),
            published_completion_count=len(completed_minutes),
            median_elapsed_minutes=round(median(completed_minutes), 2)
            if completed_minutes
            else None,
            revisions=sum(len(session.revisions) for session in sessions),
            ai_traces_in_sample=len(evidence),
            provider_calls_in_sample=sum(trace.model_usage is not None for trace in evidence),
        )

    @application.post(
        "/api/v1/workspace/{sme_id}/handover",
        response_model=HandoverOut,
        tags=["workspace"],
    )
    def workspace_handover(
        sme_id: str,
        request: Request,
        engine: Annotated[CashflowAnalysisEngine, Depends(get_cashflow_engine)],
        active_store: Annotated[ConsentStore, Depends(get_consent_store)],
        traces: Annotated[ScenarioTraceStore, Depends(get_trace_store)],
        mode: HandoverMode = "handover",
    ) -> HandoverOut:
        require_consents(active_store, sme_id, ALL_CONSENT_SCOPES)
        analysis = engine.analyze(sme_id)
        sessions = get_review_store(request).list_sessions_for_sme(sme_id)
        published = latest_publication(sessions)
        alerts = get_workspace_store().alerts(sme_id)
        facts: list[HandoverFact] = []
        if mode in {"summary", "handover"}:
            facts.append(
                HandoverFact(
                    source="analysis",
                    reference=sme_id,
                    text=(
                        "Nhu cầu vốn 26 tuần theo dữ liệu gốc: "
                        f"{analysis.forecast.funding_need_26w_vnd:,} đ."
                    ),
                )
            )
        if mode in {"changes", "pending", "handover"}:
            for alert in [item for item in alerts if not item.resolved_at][:4]:
                delta = (
                    f" Chênh nhu cầu vốn {alert.funding_delta_vnd:+,} đ."
                    if alert.funding_delta_vnd is not None
                    else ""
                )
                facts.append(
                    HandoverFact(
                        source="alerts", reference=alert.alert_id, text=alert.explanation + delta
                    )
                )
        if mode in {"pending", "handover"}:
            for document in analysis.missing_credit_docs[:5]:
                facts.append(
                    HandoverFact(
                        source="analysis", reference=sme_id, text=f"Cần bổ sung {document}."
                    )
                )
            for session in [item for item in sessions if item.status == "in_review"][:3]:
                facts.append(
                    HandoverFact(
                        source="history",
                        reference=session.session_id,
                        text=f"Phiên {session.session_id} đang chờ duyệt.",
                    )
                )
        if published and mode in {"summary", "changes", "handover"}:
            session, rev_no = published
            facts.extend(
                published_handover_facts(session, rev_no, analysis.forecast.funding_need_26w_vnd)
            )
        result = prioritize_handover(facts, mode, sme_id=sme_id, traces=traces, client=LLMClient())
        require_consents(active_store, sme_id, ALL_CONSENT_SCOPES)
        return result

    install_openapi(application)
    return application


app = create_app()
