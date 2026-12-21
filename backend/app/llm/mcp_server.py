"""Local, case-bound MCP tools for an explicitly configured demo supervisor."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Annotated

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from pydantic import Field

from app.cashflow.models import CaseCashflowAnalysis
from app.config import load_settings
from app.diagnosis.models import DiagnosisReport
from app.llm.knowledge import retrieve_policies
from app.llm.models import PolicyReference
from app.llm.tools import CaseTools
from app.runtime_db import application_database_location
from app.security.access import auth_required
from app.security.consent import ALL_CONSENT_SCOPES, ConsentStore, require_consents
from app.stress.models import StressTestResponse


def create_mcp(db_path: Path, store: ConsentStore, sme_id: str) -> FastMCP:
    """Expose shared read-only tools for one SME selected when the server starts."""
    normalized = sme_id.strip()
    if not normalized or len(normalized) > 32:
        raise ValueError("Chọn đúng một mã SME để mở các công cụ MCP.")

    def authorize() -> None:
        require_consents(store, normalized, ALL_CONSENT_SCOPES)

    tools = CaseTools(db_path, normalized, authorize)
    server = FastMCP("IuuS demo advisory")
    readonly = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)

    @server.tool(annotations=readonly)
    def analyze_case() -> CaseCashflowAnalysis:
        """Compute the case's cashflow, product options and recommendation."""
        return tools.analyze()

    @server.tool(annotations=readonly)
    def diagnose_case() -> DiagnosisReport:
        """Explain the drivers of the case's funding needs and non-credit options."""
        return tools.diagnose()

    @server.tool(annotations=readonly)
    def simulate_invoice_delay(
        invoice_id: Annotated[str, Field(min_length=1, max_length=100)],
        delay_days: Annotated[int, Field(strict=True, ge=1, le=28)],
    ) -> StressTestResponse:
        """Compare the baseline with a delay for one invoice belonging to the case."""
        return tools.stress(invoice_id, delay_days)

    @server.tool(annotations=readonly)
    def lookup_policy(
        query: Annotated[str, Field(min_length=1, max_length=500)],
    ) -> list[PolicyReference]:
        """Retrieve reviewed policy excerpts. No customer records are accessed."""
        return retrieve_policies(query)

    return server


def main() -> None:
    parser = argparse.ArgumentParser(description="Run IuuS demo tools over local MCP stdio.")
    parser.add_argument("--sme-id", required=True)
    args = parser.parse_args()
    if auth_required():
        parser.error("Use the authenticated HTTP workspace when H4B_AUTH_MODE=required.")
    settings = load_settings()
    store = ConsentStore(application_database_location())
    create_mcp(settings.data_db_path, store, args.sme_id).run(transport="stdio")


if __name__ == "__main__":
    main()
