"""BR-02 / Section 8.2: 13-week vs weeks 14-26 decision-matrix classifier.

Every case is classified into exactly one branch; the UI shows the resulting
action and tenor guidance next to the chart (Decision Banner).
"""

from __future__ import annotations

from app.cashflow.models import CashflowForecast, DecisionBranch

_WEEKS_14_26_SLICE = slice(13, 26)


def classify_decision_branch(
    flow: CashflowForecast, *, structural_gate_met: bool
) -> DecisionBranch:
    """Classify one forecast into branch 1, 2, 3, 4a or 4b per Section 8.2."""
    need_13 = flow.funding_need_13w_vnd
    need_26 = flow.funding_need_26w_vnd
    buffer = flow.safety_buffer_vnd

    if need_13 == 0 and need_26 == 0:
        return DecisionBranch(
            branch="1",
            name="Không có nhu cầu",
            condition="need_13w = 0 và need_26w = 0; số dư luôn đủ buffer trong 26 tuần",
            action=(
                "Không vay (no_action). Lên lịch theo dõi định kỳ; không chào sản phẩm tín dụng."
            ),
            tenor_guidance="Không áp dụng kỳ hạn.",
        )

    if need_13 == 0 and need_26 > 0:
        return DecisionBranch(
            branch="2",
            name="Lỗ hổng trễ (tuần 14-26)",
            condition="need_13w = 0 và need_26w > 0",
            action=(
                "Chưa vay ngay (tránh trả lãi sớm). Đặt cảnh báo trước thời điểm "
                "thiếu hụt và chuẩn bị sẵn hồ sơ/hạn mức cho tuần 14-26."
            ),
            tenor_guidance="Kỳ hạn khớp thời điểm thiếu hụt tuần 14-26.",
        )

    recovers = all(w.balance_vnd >= buffer for w in flow.weeks[_WEEKS_14_26_SLICE])
    if need_13 > 0 and recovers:
        monitoring = flow.factual_deficit_vnd == 0
        action = "Ưu tiên phương án phi tín dụng trước. "
        if monitoring:
            action += (
                "Hồ sơ chỉ thủng buffer, không âm tiền thực tế: theo dõi hoặc "
                "dùng hạn mức sẵn có nhỏ, không vay dài hạn mới. "
            )
        action += (
            "Nếu còn nhu cầu, dùng kênh kỳ hạn ngắn/tuần hoàn khớp ngày thu "
            "(ứng doanh thu sàn 45 ngày, tài trợ hóa đơn/đơn hàng, hạn mức sẵn có, "
            "thấu chi); tránh kỳ hạn dài gây lãng phí lãi."
        )
        return DecisionBranch(
            branch="3",
            name="Lỗ hổng ngắn hạn",
            condition="need_13w > 0 và số dư tuần 14-26 phục hồi đủ buffer",
            action=action,
            tenor_guidance="Kỳ hạn ngắn 45-180 ngày khớp ngày thu tiền.",
            tenor_band_days=(45, 180),
            monitoring_only=monitoring,
        )

    if structural_gate_met:
        return DecisionBranch(
            branch="4a",
            name="Kéo dài + lỗ cơ cấu",
            condition=(
                "Biên gộp < chi phí vận hành/doanh thu - 0,5đpt VÀ nhu cầu > 1 tháng "
                "chi phí vận hành; EBITDA tháng âm xác nhận"
            ),
            action=(
                "Không vay (do_not_borrow_structural): vay sẽ tài trợ cho lỗ vận "
                "hành tiếp diễn. Khuyến nghị tái cơ cấu chi phí/giá hoặc vốn chủ. "
                "Đủ điều kiện Appendix A không đồng nghĩa đủ khả năng trả nợ."
            ),
            tenor_guidance="Không áp dụng kỳ hạn; ưu tiên hành động vận hành.",
        )

    deeper = min(w.balance_vnd for w in flow.weeks[_WEEKS_14_26_SLICE]) < min(
        w.balance_vnd for w in flow.weeks[:13]
    )
    subgroup = "dip_deeper" if deeper else "recover_slowly"
    action = (
        "Cân nhắc kỳ hạn vốn lưu động trung-dài (180-365 ngày; mùa vụ 270 ngày; "
        "hạn mức tuần hoàn 365 ngày). Cảnh báo rủi ro tái tài trợ nếu chọn kênh "
        "45-120 ngày."
    )
    if deeper:
        action += " Nhóm tụt sâu hơn ở nửa sau (tuần 14-26): phù hợp sản phẩm mùa vụ hoặc hạn mức."
    return DecisionBranch(
        branch="4b",
        name="Kéo dài + có lãi",
        condition="Nhu cầu kéo dài sang tuần 14-26, doanh nghiệp có lãi",
        action=action,
        tenor_guidance="Kỳ hạn trung-dài 270-365 ngày (hoặc 180-365 tùy chu kỳ).",
        tenor_band_days=(270, 365),
        subgroup=subgroup,
    )
