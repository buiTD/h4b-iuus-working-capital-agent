"""Enrich the generated OpenAPI document with the cross-cutting API contract (D7).

FastAPI only documents the success schema and 422. The business contract also depends
on headers (signed consent/review tokens) and on a shared error envelope with stable
codes; this module adds both so that Swagger (/docs) and docs/openapi.json stay in sync
with docs/api-specification.md.
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI
from fastapi.openapi.utils import get_openapi

ERROR_SCHEMA: dict[str, Any] = {
    "title": "ErrorResponse",
    "type": "object",
    "required": ["error", "detail"],
    "properties": {
        "error": {
            "type": "string",
            "description": "Mã lỗi ổn định để client rẽ nhánh",
            "enum": [
                "CONSENT_REQUIRED",
                "SME_NOT_FOUND",
                "PRODUCT_NOT_FOUND",
                "CONSENT_NOT_FOUND",
                "REVIEW_WORKFLOW_ERROR",
                "CROSS_CUSTOMER_ACCESS_DENIED",
                "DATASET_CONFIG_ERROR",
            ],
        },
        "detail": {"type": "string", "description": "Thông điệp tiếng Việt cho RM"},
        "reason_code": {
            "type": "string",
            "description": "Chỉ có với REVIEW_WORKFLOW_ERROR: lý do cụ thể để UI chọn tiêu đề",
            "enum": [
                "INVALID_STATE",
                "BANNED_PHRASE",
                "REASON_REQUIRED",
                "NO_CHANGE",
                "FOUR_EYES",
                "NOT_FOUND",
                "NOT_PUBLISHED",
            ],
        },
        "sme_id": {"type": "string"},
        "required_scope": {"type": "string", "enum": ["cic", "core_banking", "e_invoice"]},
        "ma_san_pham": {"type": "string"},
        "session_id": {"type": "string"},
        "expected_sme_id": {"type": "string"},
    },
    "example": {
        "error": "CONSENT_REQUIRED",
        "detail": "Chưa có xác nhận đồng ý (consent) phạm vi 'core_banking' cho hồ sơ SME0009.",
        "sme_id": "SME0009",
        "required_scope": "core_banking",
    },
}

_ERR = {"$ref": "#/components/schemas/ErrorResponse"}
_DETAIL = {
    "type": "object",
    "required": ["detail"],
    "properties": {"detail": {"type": "string"}},
}
_CONSENT_HEADER = {
    "name": "X-H4B-Consent",
    "in": "header",
    "required": False,
    "description": (
        "consent_token từ POST /api/v1/consent. Dùng cho sandbox serverless ở token mode. "
        "Có thể ghép nhiều token (tối đa 8). Chế độ phân quyền / PostgreSQL đọc consent trong DB."
    ),
    "schema": {"type": "string"},
}
_REVIEW_HEADER = {
    "name": "X-H4B-Review-State",
    "in": "header",
    "required": False,
    "description": (
        "state_token của phiên review trong sandbox SQLite. Cho phép instance khác dựng lại "
        "phiên, bỏ qua token cũ hơn bản trên máy chủ. Tối đa 5 token."
    ),
    "schema": {"type": "string"},
}


def _responses_for(path: str) -> dict[str, dict[str, Any]]:
    responses: dict[str, dict[str, Any]] = {
        "503": {"description": "DATASET_CONFIG_ERROR — dataset H4B_DATA_DB lỗi/thiếu"}
    }
    reads_case = "{sme_id}" in path or path.startswith("/api/v1/review")
    if reads_case and not path.startswith("/api/v1/consent"):
        responses["403"] = {
            "description": (
                "CONSENT_REQUIRED (thiếu/đã thu hồi consent theo scope) hoặc "
                "CROSS_CUSTOMER_ACCESS_DENIED (phiên không thuộc sme_id)"
            )
        }
        responses["404"] = {"description": "SME_NOT_FOUND / PRODUCT_NOT_FOUND"}
    if path == "/api/v1/consent/{sme_id}/{consent_id}/revoke":
        responses["404"] = {"description": "CONSENT_NOT_FOUND"}
    if path.startswith("/api/v1/review"):
        responses["409"] = {
            "description": (
                "REVIEW_WORKFLOW_ERROR — sai trạng thái, không tìm thấy phiên, chưa duyệt "
                "revision hiện tại, hoặc ghi chú chứa ngôn từ ngụ ý phê duyệt"
            )
        }
    for item in responses.values():
        item["content"] = {"application/json": {"schema": _ERR}}
    return responses


def _workspace_responses(path: str, method: str) -> dict[str, dict[str, Any]]:
    def detail(description: str, *other_schemas: dict[str, Any]) -> dict[str, Any]:
        schema = {"anyOf": [_DETAIL, *other_schemas]} if other_schemas else _DETAIL
        return {"description": description, "content": {"application/json": {"schema": schema}}}

    if path == "/api/v1/auth/session" and method == "post":
        return {
            "401": detail("Tên tài khoản hoặc mật khẩu sai."),
            "404": detail("Chế độ sandbox không có đăng nhập."),
            "422": detail("Thông tin đăng nhập không hợp lệ."),
        }
    if path == "/api/v1/advisory/cache-metrics":
        return {"403": detail("Chỉ quản trị viên được xem số liệu cache của AI.")}
    if path == "/api/v1/auth/assignments":
        responses = {"403": detail("Chỉ Admin được quản lý phân công.")}
        if method == "post":
            responses["404"] = detail("Không tìm thấy hồ sơ hoặc tài khoản RM/Reviewer.", _ERR)
        return responses
    if path.startswith("/api/v1/workspace/"):
        responses = {
            "403": detail("Thiếu consent, hồ sơ ngoài phân công hoặc sai vai trò.", _ERR),
        }
        if path.endswith("/acknowledge"):
            responses["404"] = detail("Không tìm thấy cảnh báo của hồ sơ.", _ERR)
        if path.endswith(("/events", "/scenarios")) and method == "post":
            responses["422"] = detail(
                "Dữ liệu hoặc giả định mô phỏng không hợp lệ.",
                {"$ref": "#/components/schemas/HTTPValidationError"},
            )
        return responses
    return {}


def install_openapi(app: FastAPI) -> None:
    """Replace ``app.openapi`` with a cached, enriched generator."""

    def build() -> dict[str, Any]:
        if app.openapi_schema:
            return app.openapi_schema
        schema = get_openapi(
            title=app.title,
            version=app.version,
            description=app.description,
            routes=app.routes,
            tags=[
                {"name": "system", "description": "Health & dataset"},
                {"name": "consent", "description": "Consent doanh nghiệp (BR-12, §8.7)"},
                {"name": "mocks", "description": "CIC, Core Banking, e-Invoice giả lập"},
                {"name": "rules", "description": "Appendix A A1–A10 & checklist hồ sơ"},
                {
                    "name": "cashflow",
                    "description": "Dự báo 26 tuần & xếp hạng phương án",
                },
                {"name": "diagnosis", "description": "Chẩn đoán P01–P16 & tối ưu phi tín dụng"},
                {"name": "stress", "description": "Stress-test nguồn trả nợ (§8.4)"},
                {"name": "advisory", "description": "Trợ lý AI điều phối kịch bản"},
                {
                    "name": "review",
                    "description": "RM chuẩn bị và chốt, Reviewer quyết định (BR-10)",
                },
                {"name": "workspace access", "description": "Đăng nhập, vai trò và phân công SME"},
                {"name": "workspace", "description": "Danh mục, kịch bản, cảnh báo và bàn giao"},
            ],
        )
        schema.setdefault("components", {}).setdefault("schemas", {})["ErrorResponse"] = (
            ERROR_SCHEMA
        )
        schema["components"]["securitySchemes"] = {
            "WorkspaceSession": {
                "type": "http",
                "scheme": "bearer",
                "description": (
                    "Bắt buộc trong H4B_AUTH_MODE=required. Sandbox cho phép truy cập mô phỏng."
                ),
            }
        }
        for path, operations in schema.get("paths", {}).items():
            if not path.startswith("/api/v1/"):
                continue
            for method, operation in operations.items():
                responses = operation.setdefault("responses", {})
                responses.update(_responses_for(path))
                params = operation.setdefault("parameters", [])
                if (
                    path not in {"/api/v1/auth/config", "/api/v1/auth/session"}
                    or method == "delete"
                ):
                    operation["security"] = [{"WorkspaceSession": []}]
                    if path != "/api/v1/advisory/cache-metrics":
                        operation["security"].append({})
                    responses["401"] = {
                        "description": (
                            "Phiên đăng nhập thiếu hoặc hết hiệu lực trong chế độ phân quyền."
                        ),
                        "content": {"application/json": {"schema": _DETAIL}},
                    }
                responses.update(_workspace_responses(path, method))
                if (
                    "{sme_id}" in path
                    or path.startswith("/api/v1/review")
                    or path.endswith("/portfolio")
                ):
                    params.append(dict(_CONSENT_HEADER))
                if path.startswith("/api/v1/review"):
                    params.append(dict(_REVIEW_HEADER))
        app.openapi_schema = schema
        return schema

    app.openapi = build  # type: ignore[method-assign]
