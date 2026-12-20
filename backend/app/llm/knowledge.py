"""Small, reviewed policy index for retrieval without customer data or external services."""

from __future__ import annotations

import re

from app.llm.guardrails import normalize_vietnamese
from app.llm.models import PolicyReference

_RULES = (
    (
        ("consent", "uy quyen", "quyen truy cap", "thu hoi quyen", "dong y chia se"),
        PolicyReference(
            id="consent",
            title="Quyền truy cập theo hồ sơ",
            excerpt=(
                "Yêu cầu phải có quyền còn hiệu lực cho đúng hồ sơ và đúng phạm vi "
                "dữ liệu. Thu hồi quyền sẽ chặn những yêu cầu cần phạm vi đó."
            ),
            source="docs/api-specification.md · §1",
        ),
    ),
    (
        ("thieu tien", "du bao dong tien", "muc du phong", "buffer", "thieu von"),
        PolicyReference(
            id="cashflow",
            title="Dự báo vốn lưu động",
            excerpt=(
                "Hệ thống dự báo theo tuần, phân biệt đáy thiếu tiền thực tế với "
                "nhu cầu vốn có tính dự phòng và so sánh hai kỳ 13 và 26 tuần."
            ),
            source="docs/pain-code-rules.md · Decision matrix 13w/26w",
        ),
    ),
    (
        ("lo co cau", "ebitda", "lo keo dai", "bien gop", "lo van hanh"),
        PolicyReference(
            id="structural_loss",
            title="Kiểm tra lỗ cơ cấu",
            excerpt=(
                "Đối chiếu biên lợi nhuận và chi phí vận hành với lịch sử EBITDA. "
                "Khi dấu hiệu mâu thuẫn, cần RM rà soát trước khi tư vấn."
            ),
            source="docs/pain-code-rules.md · Structural Loss Gate",
        ),
    ),
    (
        ("stress test", "cham thu", "cham", "ve muon", "nguon tra", "tat toan"),
        PolicyReference(
            id="stress",
            title="Kiểm tra kịch bản thu chậm",
            excerpt=(
                "Chọn khoản thu đã đối chiếu và thử chậm từ 1 đến 28 ngày. Dời khoản thu "
                "trong dự báo rồi tính lại nguồn trả theo tuần. Khoản thu vượt kỳ dự báo "
                "cần thêm bằng chứng."
            ),
            source="docs/api-specification.md · §5",
        ),
    ),
    (
        ("giam vay", "phi tin dung", "von chu", "thu som", "gian no"),
        PolicyReference(
            id="non_credit",
            title="Phương án giảm nhu cầu vay",
            excerpt=(
                "Có thể mô phỏng thu công nợ sớm, giãn ngày trả nhà cung cấp hoặc "
                "bổ sung vốn chủ. RM xác nhận điều kiện với các bên trước khi áp dụng."
            ),
            source="docs/api-specification.md · §4",
        ),
    ),
    (
        ("duyet", "xuat ban", "ban tu van", "phe duyet", "review"),
        PolicyReference(
            id="review",
            title="RM rà soát bản tư vấn",
            excerpt=(
                "Bản tư vấn phải qua các bước gửi duyệt và RM duyệt trước khi xuất cho "
                "khách hàng. Công cụ mô phỏng chỉ tạo dữ kiện để RM xem xét."
            ),
            source="docs/api-specification.md · §7",
        ),
    ),
)


def retrieve_policies(question: str) -> list[PolicyReference]:
    """Return up to two relevant excerpts from a fixed, reviewable corpus."""
    text = " " + " ".join(re.findall(r"\w+", normalize_vietnamese(question))) + " "
    hits = []
    for phrases, reference in _RULES:
        score = sum(len(phrase.split()) for phrase in phrases if f" {phrase} " in text)
        if score:
            hits.append((score, reference))
    hits.sort(key=lambda hit: -hit[0])
    return [reference for _, reference in hits[:2]]
