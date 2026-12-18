# API Specification — H4B AI Working Capital Decision Agent (D7)

Base URL: `http://127.0.0.1:8000` · FastAPI · OpenAPI tự sinh tại `/docs`.

Nguyên tắc chung:

- Mọi endpoint đọc dữ liệu đều yêu cầu **consent** theo cặp `(sme_id, scope)` qua `POST /api/v1/consent`. Thiếu hoặc đã thu hồi consent → `403 CONSENT_REQUIRED`.
- Dataset SQLite mở read-only (`?mode=ro`); mọi truy vấn lọc theo `sme_id`, và các endpoint phiên review hỗ trợ kiểm tra `?sme_id=...` để chặn rò rỉ chéo khách hàng (`403 CROSS_CUSTOMER_ACCESS_DENIED`).
- Mọi response tư vấn đều kèm `disclaimer` "không phải kết quả thẩm định hay cam kết phê duyệt tín dụng".
- Sai tham số nghiệp vụ → `422`; sai trạng thái workflow review hoặc vi phạm guardrail ngôn từ → `409 REVIEW_WORKFLOW_ERROR`; dataset lỗi → `503 DATASET_CONFIG_ERROR`.

## 1. System & Consent

| Method | Path | Mô tả |
|---|---|---|
| GET | `/health` | Kiểm tra dataset: bảng thiếu, số bản ghi |
| POST | `/api/v1/consent` | Ghi consent `{sme_id, scopes[], granted_by, channel?, note?}` → `201` |
| GET | `/api/v1/consent/{sme_id}` | Liệt kê consent của một SME |
| POST | `/api/v1/consent/{sme_id}/{consent_id}/revoke` | Thu hồi consent theo `sme_id`; các bước duyệt/xuất bản tiếp theo sẽ trả `403 CONSENT_REQUIRED` |
| POST | `/api/v1/consent/{sme_id}/revoke` | Thu hồi mọi consent đang hiệu lực của hồ sơ trong một giao dịch. Trả `revoked_count` |

Consent và thời điểm thu hồi lưu trong SQLite ứng dụng `H4B_APP_DB`.

Scopes: `cic`, `core_banking`, `e_invoice`.

## 2. Mock external services

| Method | Path | Consent | Mô tả |
|---|---|---|---|
| GET | `/api/v1/mocks/cic/{sme_id}` | `cic` | Báo cáo CIC giả lập (nhóm nợ, quá hạn, hạn mức) |
| GET | `/api/v1/mocks/core-banking/{sme_id}?recent_limit=20` | `core_banking` | Tài khoản VND/USD (tách bạch), đối soát sao kê, giao dịch |
| GET | `/api/v1/mocks/e-invoice/{sme_id}?top_n=10` | `e_invoice` | AR/AP, hóa đơn điện tử, công nợ quá hạn |

## 3. Khối 3 — Eligibility & Credit file

| Method | Path | Consent | Mô tả |
|---|---|---|---|
| GET | `/api/v1/eligibility/{sme_id}` | `cic` | Đánh giá 10 điều kiện Appendix A cho toàn catalogue |
| GET | `/api/v1/eligibility/{sme_id}/{ma_san_pham}` | `cic` | Đánh giá một cặp (SME, sản phẩm) |
| GET | `/api/v1/credit-file/{sme_id}/{ma_san_pham}` | `cic` | Checklist giấy tờ thiếu/đủ từ `credit_file_items` (BR-11) |

## 4. Khối 1 — Cashflow & Diagnosis

| Method | Path | Consent | Mô tả |
|---|---|---|---|
| GET | `/api/v1/cashflow/forecast/{sme_id}` | `core_banking` | B(0)→B(26), Safety Buffer, Factual Deficit, funding need 13w/26w, `buffer_breach_weeks`, `decision_branch` (BR-02 Decision Banner) |
| GET | `/api/v1/cashflow/analyze/{sme_id}` | `core_banking`+`cic`+`e_invoice` | Phân tích đầy đủ: quyết định, xếp hạng phương án, VPBank alternative, nguồn trả nợ, `decision_branch`, `structural_gate`, `data_controls`, `checklist` tách bank/customer |
| GET | `/api/v1/cashflow/evaluate/{sme_id}` | như trên | Alias của analyze, kèm `invoice_id`+`delay_days` tuỳ chọn |
| GET | `/api/v1/diagnosis/{sme_id}` | `core_banking`+`e_invoice` | Chẩn đoán nguyên nhân (BR-03) + nhãn chuẩn `pain_codes` P01–P16, `payroll_urgency`, `anchor_buyers` + đề xuất đòn bẩy phi tín dụng |
| POST | `/api/v1/diagnosis/{sme_id}/optimize` | `core_banking`+`e_invoice` | Mô phỏng đòn bẩy: `{levers: [{lever, invoice_ids?, discount_pct?, bill_ids?, extra_days?, amount_vnd?}]}` → nhu cầu trước/sau (BR-04) |

Mỗi hóa đơn hoặc khoản phải trả chỉ được áp dụng một lần. Nguồn trùng, quá hạn với đòn bẩy
giãn nợ, hoặc không đối chiếu được với dòng tiền gốc trả `422`. API trả `delta_vnd` bằng nhu cầu
sau trừ nhu cầu trước và `payables_after_horizon` cho khoản còn phải trả sau tuần 26.

Quyết định (`decision`): `no_action`, `monitor_buffer`, `conditional_financing`, `defer_and_restructure`, `partial_financing` (45–70% coverage, phần thiếu vốn chủ), `no_feasible_credit` (<45% hoặc không có sản phẩm đủ điều kiện), `do_not_borrow_structural`.

`decision_branch` (BR-02, §8.2): nhánh `1` (không cần vốn), `2` (lỗ hổng trễ tuần 14–26), `3` (lỗ hổng ngắn hạn, kỳ hạn 45–180 ngày; `monitoring_only=true` khi chỉ thủng buffer), `4a` (kéo dài + lỗ cơ cấu), `4b` (kéo dài + có lãi, kỳ hạn 270–365 ngày; `subgroup` = `recover_slowly`/`dip_deeper`).

`structural_gate` (§8.2): `gate_met` (biên gộp + nhu cầu > 1 tháng opex), `ebitda_corroborates` (EBITDA âm ≥ 6/12 tháng); mâu thuẫn → `rm_review_required=true`.

`data_controls` (§8.6): số tài khoản USD loại trừ, đối soát VND theo bộ lọc (`VND`/`thanh_cong`/trước 2026-12-03), bút toán `rut_von_chu` (balancing), ngày chi trọng yếu/thu vụ thiếu, AR/AP quá hạn.

`checklist` (BR-11): từng giấy tờ gắn `source` = `bank_retrieved` (`sao_ke`, `uy_quyen_cic`) / `customer_supplied` (`dk_kd`, `dk_hkd`, `to_khai_thue`, `bctc`) / `unknown` + cờ `missing`.

Điều kiện dataset bổ sung ngoài Appendix A: **D11** số tiền định lượng ≥ 50.000.000 VND; **D12** two-tier (§8.5): phương án vô điều kiện (ready) yêu cầu `days_used ≤ kỳ hạn catalogue`; ứng viên có điều kiện vượt 1,25× kỳ hạn bị trừ 25 điểm, vượt 1,5× bị loại (`beyond_catalogue_tenor=true` → không ready). Sản phẩm hạn mức/thấu chi/vay theo dòng tiền đo `days_used` tới tuần số dư tự phục hồi đủ buffer; `P-VPB-OD-HDDT` trả theo hóa đơn định danh. `coverage_band`: `shortlist` (≥70%), `partial` (45–70%), `insufficient` (<45%).

Điểm `score` 0–100 theo `recommendation-logic.md`: bình thường 34% đáp ứng + 36% chi phí + 16% kịp tiến độ + 14% kỳ hạn; khẩn cấp (ngày chi ≤ 4 ngày và không tự xoay được) 30/16/40/14.

## 5. Khối 2 — Stress-test (T-08, T-10)

| Method | Path | Consent | Mô tả |
|---|---|---|---|
| POST | `/api/v1/stress-test/{sme_id}` | `core_banking`+`cic`+`e_invoice` | Body `{invoice_id, delay_days 1-28}` → tính lại 26 tuần một lần, trả về so sánh trước/sau (`comparison`: đáy số dư, tuần âm đầu, nhu cầu vốn 13w/26w, nguồn trả), `repayment_broken`, `risk_increased`, `mapping_status` (`verified` / `horizon_exceeded` khi khoản thu dịch chuyển vượt tuần 26 — kịch bản unverified), danh sách `affected_repayment_sources`, phương án phi tín dụng ưu tiên (`non_credit_alternatives` khi `risk_increased=True`), và đề xuất tự điều chỉnh (`giam_so_tien_vay`, `rut_ngan_ky_han`, `yeu_cau_dat_coc`, `khong_nen_vay`, `giu_nguyen`) |
| POST | `/api/v1/stress-test/{sme_id}/presets?invoice_id=` | `core_banking`+`cic`+`e_invoice` | Chạy 3 preset mặc định +7/+14/+28 ngày (§8.4) trên một hóa đơn (mặc định khoản lớn nhất trong `stress_candidates`) → `results[]` theo thứ tự preset |

`repayment_status` phân biệt phương án gốc đáp ứng theo tuần (`safe`), mất khả năng đáp ứng
(`broken`), thiếu phương án gốc (`no_baseline_plan`), vượt dữ liệu (`insufficient_evidence`)
và hồ sơ không khuyến nghị vay (`not_applicable`). Khi khoản thu vượt tuần 26, engine trả
`insufficient_evidence` và không trả phương án `ready`. Khi phương án gốc không còn đáp ứng,
`retest_attempts` ghi tối đa ba phương án đã kiểm tra trên dòng tiền sau stress, kèm nguồn trả.

## 6. Advisory chat (AI điều phối kịch bản rủi ro — T-10)

| Method | Path | Consent | Mô tả |
|---|---|---|---|
| POST | `/api/v1/advisory/{sme_id}/chat` | `core_banking`+`cic`+`e_invoice` | Body `{message}`. Mask PII trên cả `CONTEXT` lẫn `message`, dùng LLM (nếu cấu hình) hoặc fallback deterministic parse sang `stress_test` (`invoice_id` thuộc `stress_candidates`, `delay_days` 1–28) / `explain` / `optimize` / `unknown`. Lưu trace vào `ai_scenario_traces` (`H4B_APP_DB`); khi timeout hoặc lỗi LLM trả thêm `timed_out=True` + `manual_fallback` để thao tác tay; mã ngoài hồ sơ hoặc ngày ngoài 1–28 trả `422`. Output lọc ngôn từ cấm + `disclaimer`. |
| GET | `/api/v1/advisory/{sme_id}/suggested-scenarios` | `core_banking`+`cic`+`e_invoice` | Trả về tối đa 3 kịch bản gợi ý 1-click dựa trên `stress_candidates` và nguồn trả nợ chính của hồ sơ. |
| GET | `/api/v1/advisory/{sme_id}/traces?limit=20` | `core_banking`+`cic`+`e_invoice` | Liệt kê lịch sử dấu vết AI (`ScenarioTraceOut`, đã che PII) lọc cứng theo `sme_id`. |

Chat nhận thêm `context` tùy chọn gồm `sme_id`, `invoice_id` và `delay_days`. Backend xác minh
hồ sơ, hóa đơn và consent trước khi dùng. Khi thiếu thông tin, `action=clarify` trả
`clarification` để RM chọn hóa đơn hoặc số ngày. `tool_runs` ghi các bước thực sự đã chạy.
Với tham số phi tín dụng đầy đủ, `optimization` trả kết quả từ cùng engine của màn Phân tích.

## 7. RM Review & Approve (BR-10, T-45)

State machine: `draft → in_review → approved → published`, nhánh `in_review → returned → (submit lại)`. Cả `edit` lẫn `scenario_change` (đổi kịch bản stress-test) đều tạo revision mới, xóa cờ `approved_revision` và đưa phiên về `draft` (kể cả khi đã `approved` hoặc `published`), bắt buộc duyệt lại trước khi xuất bản tư vấn khách hàng.

Guardrails bổ sung:
- `note` và `reason` của RM được che định danh cá nhân. Cụm từ ngụ ý phê duyệt bị chặn với `409 REVIEW_WORKFLOW_ERROR`.
- Các thao tác đọc, chỉnh sửa, duyệt và xuất phiên Review đều kiểm tra đủ ba scope consent.
- Khi RM thay đổi số tiền, bản xuất giữ giá trị đã chỉnh sửa để tham khảo và bỏ chi phí cũ. Số tiền mới cần kiểm tra lại trước khi xếp `ready`.
- Truyền `?sme_id=...` để kiểm tra ràng buộc chủ sở hữu phiên (`403 CROSS_CUSTOMER_ACCESS_DENIED`).

| Method | Path | Mô tả |
|---|---|---|
| POST | `/api/v1/review/sessions` | `{sme_id, created_by, invoice_id?, delay_days?}` → snapshot analysis (kèm kịch bản nếu có) vào revision 1 (`draft`). Consent đủ 3 scope |
| GET | `/api/v1/review/sessions?sme_id={sme_id}` | Liệt kê phiên review của riêng một `sme_id` với đủ ba scope consent |
| GET | `/api/v1/review/sessions/{session_id}?sme_id={sme_id?}` | Trạng thái + revisions + `approved_revision` + audit trail |
| POST | `.../submit?sme_id={sme_id?}` | draft/returned → in_review |
| POST | `.../edit?sme_id={sme_id?}` | `{actor, note, amount_vnd?, ma_san_pham?}` → revision mới, reset về `draft` |
| POST | `.../scenario?sme_id={sme_id?}` | `{actor, invoice_id?, delay_days?, reason?}` → tính lại `analyze`, tạo revision mới, reset về `draft` |
| POST | `.../return?sme_id={sme_id?}` | in_review → returned (bắt buộc `reason`) |
| POST | `.../approve?sme_id={sme_id?}` | in_review → approved (kiểm tra lại đủ 3 consent, gán `approved_revision`) |
| POST | `.../publish?sme_id={sme_id?}` | approved → published (chỉ revision đã duyệt mới xuất bản) |
| GET | `.../customer-advisory?sme_id={sme_id?}` | Xuất bản tư vấn khách hàng (`CustomerAdvisoryOut`: quyết định, sản phẩm + overrides đã duyệt, nguồn trả nợ, VPBank alternative, checklist thiếu/đủ, disclaimer, provenance). **Chỉ cho phép khi `approved`/`published` và `approved_revision == current_revision`**, ngược lại trả `409` |

Lưu trong SQLite ứng dụng riêng (`H4B_APP_DB`, mặc định `./h4b_app.sqlite`), tách biệt dataset read-only. Mọi hành động ghi `review_audit_log` (actor, action, reason, revision, thời điểm).
