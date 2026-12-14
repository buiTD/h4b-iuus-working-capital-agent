# API Specification — H4B AI Working Capital Decision Agent (D7)

Base URL: `http://127.0.0.1:8000` · FastAPI · OpenAPI tự sinh tại `/docs`.

Nguyên tắc chung:

- Mọi endpoint đọc dữ liệu đều yêu cầu **consent** theo cặp `(sme_id, scope)` qua `POST /api/v1/consent`. Thiếu consent → `403 CONSENT_REQUIRED`.
- Dataset SQLite mở read-only (`?mode=ro`); mọi truy vấn lọc theo `sme_id` (chống rò rỉ chéo khách hàng).
- Mọi response tư vấn đều kèm `disclaimer` "không phải kết quả thẩm định hay cam kết phê duyệt tín dụng".
- Sai tham số nghiệp vụ → `422`; sai trạng thái workflow review → `409 REVIEW_WORKFLOW_ERROR`; dataset lỗi → `503 DATASET_CONFIG_ERROR`.

## 1. System & Consent

| Method | Path | Mô tả |
|---|---|---|
| GET | `/health` | Kiểm tra dataset: bảng thiếu, số bản ghi |
| POST | `/api/v1/consent` | Ghi consent `{sme_id, scopes[], granted_by, channel?, note?}` → `201` |
| GET | `/api/v1/consent/{sme_id}` | Liệt kê consent của một SME |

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
| GET | `/api/v1/cashflow/forecast/{sme_id}` | `core_banking` | B(0)→B(26), Safety Buffer, Factual Deficit, funding need 13w/26w |
| GET | `/api/v1/cashflow/analyze/{sme_id}` | `core_banking`+`cic`+`e_invoice` | Phân tích đầy đủ: quyết định, xếp hạng phương án, VPBank alternative, nguồn trả nợ |
| GET | `/api/v1/cashflow/evaluate/{sme_id}` | như trên | Alias của analyze, kèm `invoice_id`+`delay_days` tuỳ chọn |
| GET | `/api/v1/diagnosis/{sme_id}` | `core_banking`+`e_invoice` | Chẩn đoán nguyên nhân (BR-03) + đề xuất đòn bẩy phi tín dụng |
| POST | `/api/v1/diagnosis/{sme_id}/optimize` | `core_banking`+`e_invoice` | Mô phỏng đòn bẩy: `{levers: [{lever, invoice_ids?, discount_pct?, bill_ids?, extra_days?, amount_vnd?}]}` → nhu cầu trước/sau (BR-04) |

Quyết định (`decision`): `no_action`, `monitor_buffer`, `conditional_financing`, `defer_and_restructure`, `do_not_borrow_structural`.

Điều kiện dataset bổ sung ngoài Appendix A: **D11** số tiền định lượng ≥ 50.000.000 VND; **D12** số ngày dùng vốn ≤ 1,5× kỳ hạn (vượt 1,25× bị trừ 25 điểm `score`).

Điểm `score` 0–100 theo `recommendation-logic.md`: bình thường 34% đáp ứng + 36% chi phí + 16% kịp tiến độ + 14% kỳ hạn; khẩn cấp (ngày chi ≤ 4 ngày và không tự xoay được) 30/16/40/14.

## 5. Khối 2 — Stress-test

| Method | Path | Consent | Mô tả |
|---|---|---|---|
| POST | `/api/v1/stress-test/{sme_id}` | `core_banking`+`cic`+`e_invoice` | Body `{invoice_id, delay_days 1-28}` → so sánh baseline/stress, `repayment_broken`, đề xuất tự điều chỉnh (`giam_so_tien_vay`, `rut_ngan_ky_han`, `yeu_cau_dat_coc`, `khong_nen_vay`, `giu_nguyen`) |

## 6. Advisory chat (AI điều phối)

| Method | Path | Consent | Mô tả |
|---|---|---|---|
| POST | `/api/v1/advisory/{sme_id}/chat` | `core_banking`+`cic`+`e_invoice` | Body `{message}`. LLM (nếu cấu hình) hoặc fallback deterministic parse câu hỏi → `stress_test`/`explain`/`optimize`/`unknown`. Mọi con số trong `reply` do engine tính; output qua bộ lọc ngôn từ cấm + disclaimer. |

## 7. RM Review & Approve (BR-10)

State machine: `draft → in_review → approved → published`, nhánh `in_review → returned → (submit lại)`. `edit` tạo revision mới và đưa phiên về `draft` (kể cả sau khi đã approve).

| Method | Path | Mô tả |
|---|---|---|
| POST | `/api/v1/review/sessions` | `{sme_id, created_by}` → snapshot analysis vào revision 1 (`draft`). Consent đủ 3 scope |
| GET | `/api/v1/review/sessions/{session_id}` | Trạng thái + revisions + audit trail |
| POST | `.../submit` | draft/returned → in_review |
| POST | `.../edit` | `{actor, note, amount_vnd?, ma_san_pham?}` → revision mới, về draft |
| POST | `.../return` | in_review → returned (bắt buộc `reason`) |
| POST | `.../approve` | in_review → approved |
| POST | `.../publish` | approved → published (chỉ revision đã duyệt mới xuất bản) |

Lưu trong SQLite ứng dụng riêng (`H4B_APP_DB`, mặc định `./h4b_app.sqlite`), tách biệt dataset read-only. Mọi hành động ghi `review_audit_log` (actor, action, reason, revision, thời điểm).
