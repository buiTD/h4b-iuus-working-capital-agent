"""Advisory orchestration: route RM questions through guardrails to the engine."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from app.cashflow.engine import CashflowAnalysisEngine
from app.config import NON_APPROVAL_DISCLAIMER
from app.diagnosis.root_cause import DiagnosisEngine
from app.llm import fallback
from app.llm.client import LLMClient
from app.llm.guardrails import (
    mark_untrusted,
    mask_pii_for_prompt,
    sanitize_output,
    validate_scenario_payload,
)
from app.llm.models import AdvisoryChatResponse
from app.llm.prompts import FEW_SHOT_EXAMPLES, SYSTEM_PROMPT
from app.stress.orchestrator import StressTestOrchestrator

logger = logging.getLogger("h4b_wc_agent.llm")


class AdvisoryService:
    """LLM-orchestrated (or deterministic fallback) advisory chat for the RM."""

    def __init__(self, db_path: Path, llm_client: LLMClient | None = None) -> None:
        self._db_path = Path(db_path)
        self._engine = CashflowAnalysisEngine(db_path)
        self._diagnosis = DiagnosisEngine(db_path)
        self._stress = StressTestOrchestrator(db_path)
        self._llm = llm_client if llm_client is not None else LLMClient()

    def chat(self, sme_id: str, message: str) -> AdvisoryChatResponse:
        """Parse the RM question, run the matching engine tool, narrate the result."""
        normalized = sme_id.strip()
        analysis = self._engine.analyze(normalized)
        candidate_ids = [c.record_id for c in analysis.stress_candidates]

        parsed, llm_used = self._parse_question(message, analysis)
        action = str(parsed.get("action") or "unknown")

        reply: str
        stress_result = None
        diagnosis = None
        if action == "stress_test":
            invoice_id, delay_days = validate_scenario_payload(parsed, set(candidate_ids))
            stress_result = self._stress.run(normalized, invoice_id, delay_days)
            reply = fallback.narrate_stress_result(stress_result)
        elif action == "explain":
            reply = fallback.narrate_analysis(analysis)
        elif action == "optimize":
            diagnosis = self._diagnosis.diagnose(normalized)
            reply = fallback.narrate_diagnosis(diagnosis)
        else:
            action = "unknown"
            reply = (
                "Tôi chưa hiểu yêu cầu. Bạn có thể hỏi: stress-test một hóa đơn "
                "('nếu hóa đơn X chậm N ngày'), giải thích nguyên nhân thiếu tiền, "
                "hoặc cách giảm nhu cầu vay bằng phương án phi tín dụng."
            )

        return AdvisoryChatResponse(
            sme_id=normalized,
            action=action,
            reply=sanitize_output(reply, NON_APPROVAL_DISCLAIMER),
            llm_used=llm_used,
            stress_result=stress_result,
            diagnosis=diagnosis,
        )

    def _parse_question(self, message: str, analysis: Any) -> tuple[dict[str, Any], bool]:
        """Parse via LLM when configured; otherwise use the deterministic parser."""
        candidate_ids = [c.record_id for c in analysis.stress_candidates]
        if not self._llm.is_configured:
            return fallback.parse_rm_question(message, candidate_ids), False

        context = mark_untrusted(
            mask_pii_for_prompt(
                "Danh sách hóa đơn có thể stress-test: "
                + json.dumps(candidate_ids, ensure_ascii=False)
                + "\nTóm tắt phân tích:\n"
                + fallback.narrate_analysis(analysis)
            )
        )
        messages: list[dict[str, str]] = [{"role": "system", "content": SYSTEM_PROMPT}]
        for shot in FEW_SHOT_EXAMPLES:
            messages.append({"role": "user", "content": shot["user"]})
            messages.append({"role": "assistant", "content": shot["assistant"]})
        messages.append(
            {"role": "user", "content": f"CONTEXT:\n{context}\n\nCÂU HỎI RM: {message}"}
        )
        try:
            parsed = self._llm.complete_json(messages)
            action = str(parsed.get("action") or "unknown")
            if action == "stress_test":
                validate_scenario_payload(parsed, set(candidate_ids))
            return parsed, True
        except ValueError as exc:
            logger.warning("LLM parse failed, using fallback parser: %s", exc)
            return fallback.parse_rm_question(message, candidate_ids), False
