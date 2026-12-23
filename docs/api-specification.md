# API Specification — IuuS AI Working Capital Decision Agent (D7)

| Mục | Giá trị |
|---|---|
| Phiên bản tài liệu | 2.1 (22/12/2026) |
| Phiên bản API | `v1` (tiền tố `/api/v1`), app `0.1.0` |
| Hợp đồng máy đọc được | [`docs/openapi.json`](openapi.json) (OpenAPI 3.1, sinh từ code bằng `python scripts/export_openapi.py`; test `tests/test_openapi_contract.py` chặn lệch) |
| Swagger UI | `GET /docs` · ReDoc `GET /redoc` · JSON `GET /openapi.json` |
| Base URL | Local: `http://127.0.0.1:8000` · Frontend dev proxy: `http://localhost:5173` · Vercel: `https://<deployment>.vercel.app` (cùng origin với UI) |
| Phạm vi | 48 thao tác trên 43 đường dẫn theo OpenAPI. Nhóm lõi có 34/32. Nhóm xác thực và workspace có 14/11. |

**Thay đổi ở 2.1**

- Bổ sung đăng nhập theo vai trò, phân công, PostgreSQL dùng chung, danh mục, lịch sử, kịch bản, cảnh báo, chỉ số xử lý và bàn giao.
- Cảnh báo tách số vốn thiếu nếu giữ số tiền cũ khỏi phương án tính lại. Bàn giao dẫn tới revision đã chốt.

**Thay đổi ở 2.0**

- Thêm `consent_token` trong `POST /api/v1/consent` và header `X-H4B-Consent` (mục 2.3) để consent không bị mất khi deploy serverless nhiều instance.
- Thêm `GET /api/v1/consent/{sme_id}/status` (consent có hiệu lực trên instance đang phục vụ).
- Thêm `state_token` trong mọi `ReviewSessionOut` và header `X-H4B-Review-State` (mục 2.4) để phiên RM review tiếp tục được trên instance khác.
- Chuẩn hóa error envelope `ErrorResponse` và bảng mã lỗi (mục 3), đã khai báo trong OpenAPI cho từng endpoint.
- Bổ sung request/response, ràng buộc tham số và ví dụ cho toàn bộ endpoint.

---

## 1. Quy ước chung

| Quy ước | Mô tả |
|---|---|
| Định dạng | JSON UTF-8, `Content-Type: application/json`. Tên trường giữ nguyên thuật ngữ dataset (tiếng Việt không dấu, ví dụ `pham_vi_tu_van`) |
| Tiền | Số nguyên VND, hậu tố `_vnd`. Tài khoản USD tách riêng, không cộng vào dòng tiền VND |
| Ngày giờ | Ngày `YYYY-MM-DD`; thời điểm ISO-8601 UTC (`2026-12-20T08:04:51+00:00`) |
| Ngày chốt dữ liệu | `as_of_date = 2026-12-03` (cố định theo dataset) |
| Tỷ lệ | Số thập phân (`annual_rate: 0.1036` = 10,36%/năm; `coverage_ratio: 1.0`) |
| Trường chung của response tư vấn | `is_mock: true`, `as_of_date`, `disclaimer` (“không phải kết quả thẩm định hay cam kết phê duyệt tín dụng”), `provenance` |
| `provenance` | `{source_system, source_tables[], record_ids[], query_sme_id}` — truy vết số liệu tới bảng/bản ghi gốc |
| Mã hồ sơ | `sme_id` dạng `SME0009`; mã sản phẩm `ma_san_pham` dạng `P-VPB-REV`; mã khoản thu `AR-SME0009-0055` |
| Dataset | SQLite read-only (`?mode=ro`, `H4B_DATA_DB`). Trạng thái ứng dụng dùng PostgreSQL qua `H4B_APP_DATABASE_URL`, hoặc SQLite riêng qua `H4B_APP_DB` khi chạy local/sandbox. |
| Xác thực người dùng | Khi bật đăng nhập, audit lấy tên từ phiên Bearer. Sandbox mô phỏng mới dùng `created_by` và `actor` trong body. Khi tích hợp ngân hàng sẽ thay bằng OAuth2/OIDC (mục 13) |

---

## 2. Consent, header trạng thái và bảo vệ dữ liệu

### 2.1 Mô hình consent (BR-12, §8.7)

- Consent gắn với cặp `(sme_id, scope)`. Scope: `cic`, `core_banking`, `e_invoice`.
- Mọi endpoint đọc dữ liệu hồ sơ kiểm tra consent **trước** khi truy vấn. Thiếu/đã thu hồi → `403 CONSENT_REQUIRED` (kèm `required_scope`).
- Consent giới hạn theo hồ sơ và từng phạm vi. Sau thu hồi thành công, UI khóa hồ sơ và xóa quyền đã lưu trong tab; PostgreSQL dùng chung ghi thu hồi cho mọi instance. Sandbox Vercel dùng SQLite tạm có dấu thu hồi theo instance.

| Nhóm endpoint | Scope bắt buộc |
|---|---|
| `mocks/cic`, `eligibility/*`, `credit-file/*` | `cic` |
| `mocks/core-banking`, `cashflow/forecast` | `core_banking` |
| `mocks/e-invoice` | `e_invoice` |
| `diagnosis`, `diagnosis/optimize` | `core_banking` + `e_invoice` |
| `cashflow/analyze`, `cashflow/evaluate`, `stress-test/*`, `advisory/{sme_id}/*`, `review/*` | cả 3 scope |

### 2.2 Chế độ consent (`H4B_CONSENT_MODE`)

| Chế độ | Khi nào | Nguồn được tin |
|---|---|---|
| `store` (mặc định) | Chạy local một tiến trình, test | Bản ghi trong `H4B_APP_DB` **hoặc** token hợp lệ |
| `token` | Vercel/serverless (đặt sẵn trong `backend/vercel_entry.py`) | **Chỉ** token hợp lệ gửi kèm request. DB của instance chỉ giữ bản audit và dấu thu hồi |

Lý do: mỗi instance serverless có `/tmp/h4b_app.sqlite` riêng. Consent ghi ở instance A không tồn tại ở instance B, nên request kế tiếp có thể nhận `403` dù RM vừa cấp quyền. Token ký HMAC giúp mọi instance xác minh cùng một consent.

### 2.3 Header `X-H4B-Consent`

- Lấy từ `consent_token` trong response `POST /api/v1/consent`. Hết hạn sau `consent_token_expires_in` giây (mặc định 43.200 = 12 giờ).
- Gửi trong **mọi** request đọc dữ liệu của hồ sơ đó. Có thể ghép nhiều token bằng dấu phẩy (tối đa 8); server chỉ dùng token có `sme_id` trùng hồ sơ được hỏi.
- Token sai chữ ký, hết hạn, khác loại hoặc khác hồ sơ bị bỏ qua (tương đương không gửi).
- Khi thu hồi (`POST .../revoke`), gửi kèm token để instance ghi dấu thu hồi cho đúng `consent_id`; client xóa token ngay sau đó.
- Frontend lưu token trong `sessionStorage` của tab. Khi nhận `403 CONSENT_REQUIRED`, frontend xóa token và mở lại hộp xác nhận quyền.

### 2.4 Header `X-H4B-Review-State`

- Mọi response `ReviewSessionOut` có `state_token`: bản phát lại gọn của phiên (trạng thái, revision, overrides, kịch bản, audit). Snapshot phân tích không nằm trong token mà được engine tính lại từ dataset read-only.
- Gửi lại khi gọi `/api/v1/review/sessions/{session_id}/*` (hoặc tối đa 5 token cho `GET /review/sessions?sme_id=`). Instance chưa có phiên sẽ dựng lại phiên. Token có audit ngắn hơn bản trên server bị bỏ qua, nên không thể quay lui trạng thái.
- Token chỉ dựng lại dữ liệu; mọi thao tác vẫn kiểm tra consent đủ 3 scope.

### 2.5 Định dạng token

`<base64url(zlib(JSON))>.<base64url(HMAC-SHA256)>`; khóa ký `H4B_STATE_SECRET` (bắt buộc đặt giống nhau trên mọi instance; thiếu thì dùng khóa sandbox và ghi cảnh báo). Token được ký, **không mã hóa**, nên không chứa PII: consent token chỉ có ID, scope, thời điểm; review token chỉ có ID, ghi chú RM đã che PII và overrides.

### 2.6 PII (§8.7)

Mã số thuế (`SYN****009`), số tài khoản (giữ tối đa 4 số cuối), tên đối tác, nội dung giao dịch, ghi chú RM và câu hỏi chat được che trước khi trả ra, ghi log, gửi LLM hoặc lưu trace. Đường dẫn trong access log cũng được che.

---

## 3. Lỗi

### 3.1 Envelope

```json
{
  "error": "CONSENT_REQUIRED",
  "detail": "Chưa có xác nhận đồng ý (consent) phạm vi 'core_banking' cho hồ sơ SME0009.",
  "sme_id": "SME0009",
  "required_scope": "core_banking"
}
```

Lỗi validate tham số dùng định dạng FastAPI: `{"detail": [{"type", "loc", "msg", "input", "ctx"}]}`. Lỗi nghiệp vụ `422` dạng `{"detail": "<thông điệp>"}`.

### 3.2 Bảng mã

| HTTP | `error` | Khi nào | Trường thêm | Client nên làm |
|---|---|---|---|---|
| 403 | `CONSENT_REQUIRED` | Thiếu/thu hồi/hết hạn consent theo scope | `sme_id`, `required_scope` | Xóa token, yêu cầu RM xác nhận lại quyền |
| 403 | `CROSS_CUSTOMER_ACCESS_DENIED` | `?sme_id=` khác chủ phiên review | `session_id`, `expected_sme_id` | Không hiển thị dữ liệu, quay về hồ sơ đúng |
| 404 | `SME_NOT_FOUND` | `sme_id` không có trong dataset | `sme_id` | Báo mã không tồn tại |
| 404 | `PRODUCT_NOT_FOUND` | `ma_san_pham` không có trong catalogue | `ma_san_pham` | Chọn sản phẩm khác |
| 404 | `CONSENT_NOT_FOUND` | Thu hồi `consent_id` không thuộc hồ sơ | — | Tải lại danh sách consent |
| 409 | `REVIEW_WORKFLOW_ERROR` | Sai trạng thái, không tìm thấy phiên, xuất bản revision chưa duyệt, ghi chú chứa ngôn từ ngụ ý phê duyệt, thay đổi không làm khác dữ liệu | `reason_code`: `INVALID_STATE`, `BANNED_PHRASE`, `REASON_REQUIRED`, `NO_CHANGE`, `FOUR_EYES`, `NOT_FOUND`, `NOT_PUBLISHED` | Chọn tiêu đề theo `reason_code`, hiển thị `detail` |
| 422 | — | Sai kiểu/giới hạn (ví dụ `delay_days` ngoài 1–28), hóa đơn ngoài hồ sơ, đòn bẩy trùng nguồn | `detail` | Sửa đầu vào |
| 503 | `DATASET_CONFIG_ERROR` | `H4B_DATA_DB` thiếu/không đọc được | — | Kiểm tra cấu hình |

---

## 4. Danh mục endpoint

| # | Method | Path | Scope | Mô tả | BRD |
|---|---|---|---|---|---|
| 1 | GET | `/health` | — | Kiểm tra dataset | NFR |
| 2 | POST | `/api/v1/consent` | — | Ghi consent, trả `consent_token` | BR-12 |
| 3 | GET | `/api/v1/consent/{sme_id}/status` | — | Consent có hiệu lực | BR-12, UC-06 |
| 4 | GET | `/api/v1/consent/{sme_id}` | — | Lịch sử consent | BR-12 |
| 5 | POST | `/api/v1/consent/{sme_id}/revoke` | — | Thu hồi toàn bộ consent của hồ sơ | BR-12 |
| 6 | POST | `/api/v1/consent/{sme_id}/{consent_id}/revoke` | — | Thu hồi một consent | BR-12 |
| 7 | GET | `/api/v1/mocks/cic/{sme_id}` | cic | CIC giả lập | §6.4 |
| 8 | GET | `/api/v1/mocks/core-banking/{sme_id}` | core_banking | Core Banking giả lập | §6.4 |
| 9 | GET | `/api/v1/mocks/e-invoice/{sme_id}` | e_invoice | e-Invoice/AR/AP giả lập | §6.4 |
| 10 | GET | `/api/v1/eligibility/{sme_id}` | cic | Appendix A cho cả catalogue | BR-05 |
| 11 | GET | `/api/v1/eligibility/{sme_id}/{ma_san_pham}` | cic | Appendix A cho một sản phẩm | BR-05 |
| 12 | GET | `/api/v1/credit-file/{sme_id}/{ma_san_pham}` | cic | Checklist hồ sơ | BR-11 |
| 13 | GET | `/api/v1/cashflow/forecast/{sme_id}` | core_banking | Dự báo 26 tuần + nhánh quyết định | BR-01, BR-02 |
| 14 | GET | `/api/v1/cashflow/analyze/{sme_id}` | 3 scope | Phân tích đầy đủ + xếp hạng phương án | BR-02, BR-05, BR-08, BR-09 |
| 15 | GET / POST | `/api/v1/cashflow/evaluate/{sme_id}` | 3 scope | GET dự báo cơ sở, POST đánh giá theo giả định phi tín dụng | BR-04, BR-08 |
| 16 | GET | `/api/v1/diagnosis/{sme_id}` | core_banking + e_invoice | Chẩn đoán P01–P16 + đòn bẩy | BR-03 |
| 17 | POST | `/api/v1/diagnosis/{sme_id}/optimize` | core_banking + e_invoice | Mô phỏng phi tín dụng | BR-04 |
| 18 | POST | `/api/v1/stress-test/{sme_id}` | 3 scope | Stress-test một khoản thu | BR-06, BR-07 |
| 19 | POST | `/api/v1/stress-test/{sme_id}/presets` | 3 scope | Preset +7/+14/+28 ngày | BR-06 |
| 20 | GET | `/api/v1/advisory/status` | — | Đã cấu hình LLM chưa | NFR-04 |
| 21 | POST | `/api/v1/advisory/{sme_id}/chat` | 3 scope | Chat với trợ lý AI | BR-07, UC-03 |
| 22 | GET | `/api/v1/advisory/{sme_id}/suggested-scenarios` | 3 scope | 3 kịch bản gợi ý | UC-03 |
| 23 | GET | `/api/v1/advisory/{sme_id}/traces` | 3 scope | Lịch sử trace AI (đã che PII) | NFR-02 |
| 24 | POST | `/api/v1/review/sessions` | 3 scope | Tạo phiên review | BR-10 |
| 25 | GET | `/api/v1/review/sessions?sme_id=` | 3 scope | Danh sách phiên của hồ sơ | BR-10 |
| 26 | GET | `/api/v1/review/sessions/{session_id}` | 3 scope | Chi tiết phiên | BR-10 |
| 27 | POST | `.../{session_id}/submit` | 3 scope | draft/returned → in_review | BR-10 |
| 28 | POST | `.../{session_id}/edit` | 3 scope | Sửa số tiền/sản phẩm → revision mới | BR-10 |
| 29 | POST | `.../{session_id}/scenario` | 3 scope | Đổi kịch bản → revision mới | BR-10 |
| 30 | POST | `.../{session_id}/return` | 3 scope | in_review → returned | BR-10 |
| 31 | POST | `.../{session_id}/approve` | 3 scope | in_review → approved | BR-10 |
| 32 | POST | `.../{session_id}/publish` | 3 scope | approved → published | BR-10 |
| 33 | GET | `.../{session_id}/customer-advisory` | 3 scope | Bản tư vấn gửi khách hàng | BR-10, BR-12 |

---

## 5. System & Consent

### 5.1 `GET /health`

Response `200` (hoặc `503` với `status: "degraded"` khi thiếu bảng):

```json
{"status": "ok", "as_of_date": "2026-12-03", "disclaimer": "…", "db_filename": "working_capital.sqlite",
 "missing_tables": [], "table_counts": {"working_capital_cases": 1350, "bank_transactions": 207902, "…": 0}}
```

### 5.2 `POST /api/v1/consent` → `201 ConsentGrantOut`

| Trường | Kiểu | Bắt buộc | Ràng buộc / mặc định |
|---|---|---|---|
| `sme_id` | string | ✓ | 1–32 ký tự |
| `scopes` | string[] | | mặc định cả 3 scope; không được rỗng |
| `granted_by` | string | | 1–100, mặc định `chu_doanh_nghiep` (che PII) |
| `channel` | string | | 1–64, mặc định `sandbox_ui` |
| `note` | string | | ≤ 500 (che PII) |

```bash
curl -X POST $BASE/api/v1/consent -H "Content-Type: application/json" \
  -d '{"sme_id":"SME0009","scopes":["cic","core_banking","e_invoice"],"granted_by":"chu_doanh_nghiep","channel":"sandbox_ui"}'
```

```json
{
  "consent_id": "CNS-SME0009-EE2B65DADC1B43FEA2EA2797AFAEA5A3",
  "sme_id": "SME0009",
  "scopes": ["cic", "core_banking", "e_invoice"],
  "granted_by": "chu_doanh_nghiep",
  "channel": "sandbox_ui",
  "granted_at_utc": "2026-12-20T08:04:51.303992+00:00",
  "revoked": false,
  "note": "",
  "consent_token": "eNotjsEKwjAMht8l…nmkgzYGqqSu3jwLfPew0gWi_y0--HkfqilnVjEfCWQk",
  "consent_token_expires_in": 43200,
  "consent_token_header": "X-H4B-Consent"
}
```

Các ví dụ sau giả định `TOKEN` là giá trị `consent_token` và mọi request gửi `-H "X-H4B-Consent: $TOKEN"`.

### 5.3 `GET /api/v1/consent/{sme_id}/status`

```json
{"sme_id": "SME0009", "granted_scopes": ["cic", "core_banking", "e_invoice"], "missing_scopes": [],
 "all_granted": true, "any_revoked": false, "consent_mode": "token"}
```

UI dùng endpoint này khi mở hồ sơ và trước khi bỏ qua bước xác nhận quyền.

### 5.4 `GET /api/v1/consent/{sme_id}` → `ConsentRecord[]`

Danh sách theo thời gian cấp: `consent_id, sme_id, scopes, granted_by, channel, granted_at_utc, revoked, note`. Trong chế độ `token`, gồm token đang gửi kèm và các dấu thu hồi.

### 5.5 `POST /api/v1/consent/{sme_id}/revoke`

Thu hồi mọi consent đang hiệu lực của hồ sơ trong store của instance (gồm consent trong token gửi kèm). Response `{"revoked_count": 1}`. Giao diện xóa quyền trong tab và khóa các bước cần quyền cho đến khi có consent mới.

### 5.6 `POST /api/v1/consent/{sme_id}/{consent_id}/revoke`

Response `{"revoked": true, "sme_id": "SME0009", "consent_id": "CNS-…"}`. Không tìm thấy `consent_id` của hồ sơ → `404 CONSENT_NOT_FOUND`.

---

## 6. Hệ thống ngoài giả lập (mock)

Ba endpoint mô phỏng dữ liệu sẽ lấy từ hệ thống bên thứ ba thật (mục 13). Response luôn có `consent_id` đã dùng để truy cập.

| Endpoint | Query | Trường chính |
|---|---|---|
| `GET /mocks/cic/{sme_id}` | — | `ma_so_thue_masked`, `loai_hinh`, `nhom_no_cic`, `no_qua_han`, `ngan_hang_chinh`, `du_no_hien_huu_vnd`, `han_muc_tong_vnd`, `han_muc_chua_dung_vnd`, `lai_suat_han_muc_hien_huu`, `loai_tsbd`, `gia_tri_tsbd_vnd`, `cic_authorization_doc_status`, `risk_flags[]` |
| `GET /mocks/core-banking/{sme_id}` | `recent_limit` 0–100 (mặc định 20) | `total_available_vnd`, `vnd_accounts[]` (số TK che), `usd_accounts[]` (`excluded_from_vnd_forecast: true`), `reconciliation[]`, `all_vnd_reconciled`, `transaction_summary`, `existing_credit_limit` |
| `GET /mocks/e-invoice/{sme_id}` | `top_n` 1–50 (mặc định 10) | `co_hoa_don_dien_tu`, `tax_declaration_doc_status`, `open_ar_count`, `total_open_ar_vnd`, `overdue_ar_*`, `open_ap_count`, `total_open_ap_vnd`, `overdue_ap_*`, `ngay_chi_trong_yeu`, `top_open_receivables[]`, `upcoming_payables[]` |

Ví dụ CIC (rút gọn):

```json
{"is_mock": true, "consent_id": "CNS-SME0009-…", "sme_id": "SME0009", "ma_so_thue_masked": "SYN****009",
 "nhom_no_cic": 1, "no_qua_han": false, "ngan_hang_chinh": "Vietcombank", "du_no_hien_huu_vnd": 5517712000,
 "han_muc_tong_vnd": 5726341000, "han_muc_chua_dung_vnd": 208629000, "loai_tsbd": "hang_ton",
 "gia_tri_tsbd_vnd": 15160000000, "risk_flags": [], "provenance": {"…": "…"}}
```

---

## 7. Khối 3 — Eligibility & checklist

### 7.1 `GET /api/v1/eligibility/{sme_id}?include_out_of_scope=false`

Đánh giá 10 điều kiện Appendix A (A1–A10) cho catalogue trong phạm vi tư vấn (`thi_truong` = mọi nhà cung cấp, `chi_vpbank` = chỉ VPBank).

Trường: `pham_vi_tu_van`, `loai_hinh`, `in_scope_total`, `eligible_count`, `ineligible_count`, `eligible_products[]`, `ineligible_products[]`, `out_of_scope_products[]` (khi `include_out_of_scope=true`), `vpbank_eligible_products[]`, `closest_vpbank_blocker`.

### 7.2 `GET /api/v1/eligibility/{sme_id}/{ma_san_pham}` → `ProductEligibilityResult`

```json
{"sme_id": "SME0009", "ma_san_pham": "P-VPB-REV", "nha_cung_cap": "VPBank", "nhom": "vay_von_luu_dong",
 "ten_san_pham": "Vay vốn lưu động tuần hoàn", "eligible": true, "first_rule_id": null,
 "first_reason": "Đạt điều kiện hồ sơ", "all_violations": [], "funding_source_value_vnd": 15160000000,
 "effective_cap_vnd": 8000000000}
```

`all_violations[]`: `{rule_id: "A1".."A10", reason}` theo thứ tự luật.

### 7.3 `GET /api/v1/credit-file/{sme_id}/{ma_san_pham}` → `CreditFileChecklist`

`missing_documents[]`, `available_documents[]` (từ `credit_file_items`). Checklist tách nguồn bank/customer nằm trong `analyze.checklist` (mục 8.2).

---

## 8. Khối 1 — Dòng tiền & chẩn đoán

### 8.1 `GET /api/v1/cashflow/forecast/{sme_id}` → `CashflowForecast`

| Trường | Ý nghĩa |
|---|---|
| `opening_balance_vnd` | Tiền khả dụng VND tuần 0 |
| `weeks[]` | `{week 1–26, start, end, inflow_vnd, outflow_vnd, balance_vnd}` |
| `lowest_balance_vnd`, `lowest_week`, `first_negative_week` | Đáy số dư và tuần âm đầu tiên |
| `negative_week_gaps` | Các chuỗi tuần âm liên tiếp |
| `safety_buffer_vnd` | Vùng đệm an toàn |
| `factual_deficit_vnd` | Thiếu hụt thực tế (độ sâu đáy âm) |
| `funding_need_13w_vnd`, `funding_need_26w_vnd` | Nhu cầu vốn có tính vùng đệm |
| `buffer_breach_weeks`, `recovers_above_buffer_after_13w` | Tuần thủng vùng đệm; có phục hồi sau tuần 13 |
| `decision_branch` | BR-02: `{branch, name, condition, action, tenor_guidance, tenor_band_days, monitoring_only, subgroup}` |

```json
{"sme_id": "SME0009", "opening_balance_vnd": 679344000,
 "weeks": [{"week": 1, "start": "2026-12-03", "end": "2026-12-09", "inflow_vnd": 1195098000, "outflow_vnd": 960843000, "balance_vnd": 913599000}, "…"],
 "lowest_balance_vnd": -4959512000, "lowest_week": 4, "first_negative_week": 4,
 "safety_buffer_vnd": 345848000, "factual_deficit_vnd": 4959512000,
 "funding_need_13w_vnd": 5306000000, "funding_need_26w_vnd": 5306000000,
 "recovers_above_buffer_after_13w": false,
 "decision_branch": {"branch": "4b", "name": "Kéo dài + có lãi", "tenor_band_days": [270, 365], "monitoring_only": false, "subgroup": "recover_slowly", "…": "…"}}
```

`decision_branch.branch`: `1` (không cần vốn), `2` (lỗ hổng trễ tuần 14–26), `3` (ngắn hạn, kỳ hạn 45–180 ngày; `monitoring_only=true` khi chỉ thủng vùng đệm), `4a` (kéo dài + lỗ cơ cấu), `4b` (kéo dài + có lãi, 270–365 ngày; `subgroup` = `recover_slowly` / `dip_deeper`).

### 8.2 `GET /api/v1/cashflow/analyze/{sme_id}` → `CaseCashflowAnalysis`

Query tùy chọn `invoice_id` + `delay_days` (1–28, phải đi cùng nhau) để phân tích dưới kịch bản chậm thu. `evaluate` là alias.

`POST /api/v1/cashflow/evaluate/{sme_id}` nhận body `{"levers": [...]}` theo schema `OptimizeRequest`. Sau khi RM chọn áp dụng, máy chủ lập lại dòng tiền và nguồn thu trước khi chạy bộ xếp hạng. Kết quả có `non_credit`, `non_credit_actions` và `deferred_payables`. Nghĩa vụ dời sau tuần 26 cần thêm dữ liệu để xác nhận.

`screening_counts` tách số sản phẩm trong phạm vi, qua Appendix A, qua định cỡ D11/D12 và đủ điều kiện dòng tiền/trả nợ. `score` là điểm giải thích. Xếp hạng theo khả năng thực hiện, kịp ngày chi, phần thiếu còn lại, tổng chi phí, ngày giải ngân sớm nhất và mã sản phẩm.

`vpbank_alternative.improvement_conditions` trả ngưỡng giảm chi phí để xếp trước, chi phí mục tiêu, khoảng hạn chi thuận lợi hoặc điều kiện còn thiếu. Nếu chi phí bằng nhau, áp dụng các tiêu chí tiếp theo. Đây là so sánh giả định, các điều kiện khác giữ nguyên.

| Trường | Ý nghĩa |
|---|---|
| `loai_hinh`, `pham_vi_tu_van` | Loại hình; phạm vi tư vấn (`thi_truong` / `chi_vpbank`) |
| `decision` | Xem bảng dưới |
| `total_ar_vnd`, `total_ap_vnd` | Tổng phải thu/phải trả đang mở |
| `forecast` | `CashflowForecast` |
| `gross_margin_delta_pct`, `monthly_operating_shortfall_vnd`, `negative_ebitda_months` | Chỉ báo lỗ cơ cấu |
| `top_option`, `ranked_options[]`, `ineligible_options[]` | `ProductOptionEvaluation` (bảng dưới) |
| `vpbank_alternative` | Phương án VPBank tốt nhất kèm `reason_gap` so với top |
| `missing_credit_docs[]` | Giấy tờ thiếu |
| `stress_candidates[]` | Nguồn thu có thể stress: `{record_id, kind, expected_date, amount_vnd}` |
| `scenario` | Kịch bản đang áp dụng: `{invoice_id, delay_days, original_date, revised_date, horizon_exceeded}` |
| `decision_branch`, `structural_gate`, `data_controls`, `checklist[]` | BR-02, §8.2, §8.6, BR-11 |

`decision`: `no_action`, `monitor_buffer`, `conditional_financing`, `defer_and_restructure`, `partial_financing` (45–70% coverage, phần thiếu vốn chủ), `no_feasible_credit` (<45% hoặc không có sản phẩm đủ điều kiện), `do_not_borrow_structural`. Bản tư vấn khách hàng có thêm `insufficient_evidence`.

`ProductOptionEvaluation` (rút gọn):

```json
{"ma_san_pham": "P-MB-WC", "nha_cung_cap": "MB", "ten_san_pham": "Vay vốn lưu động ngắn hạn có bảo đảm",
 "eligible": true, "first_rule_id": null, "amount_vnd": 5306000000, "residual_deficit_vnd": 0,
 "coverage_ratio": 1.0, "coverage_band": "shortlist", "earliest_disbursement_date": "2026-12-13",
 "draw_date": "2026-12-25", "deadline_date": "2026-12-25", "timely": true, "tenor_days": 365,
 "days_used": 124, "annual_rate": 0.1036, "estimated_cost_vnd": 229195941, "payoff_date": "2027-04-28",
 "repayment_basis": "cashflow_recovery",
 "repayment_sources": [{"record_id": "AR-SME0009-0054", "kind": "accounts_receivable", "expected_date": "2026-12-25", "amount_vnd": 1354269000}],
 "ready": true, "score": 75, "reason_gap": "", "risk_note": "Cần xác minh lịch thu và chứng từ trước khi tư vấn",
 "beyond_catalogue_tenor": false, "buffer_breach_after_payoff": false, "buffer_recovers_by_week26": true}
```

Quy tắc định cỡ & xếp hạng:

- **D11**: số tiền định lượng ≥ 50.000.000 VND.
- **D12 two-tier** (§8.5): `ready` yêu cầu `days_used ≤ tenor_days`; ứng viên có điều kiện vượt 1,25× kỳ hạn bị trừ 25 điểm, vượt 1,5× bị loại (`beyond_catalogue_tenor=true`).
- Hạn mức/thấu chi/vay theo dòng tiền đo `days_used` tới tuần số dư tự phục hồi đủ vùng đệm; `P-VPB-OD-HDDT` trả theo hóa đơn định danh.
- `coverage_band`: `shortlist` (≥70%), `partial` (45–70%), `insufficient` (<45%), `none`.
- `score` 0–100 theo `recommendation-logic.md`: thường 34% đáp ứng + 36% chi phí + 16% kịp tiến độ + 14% kỳ hạn; khẩn cấp (ngày chi ≤ 4 ngày và không tự xoay được) 30/16/40/14. Thứ tự xếp hạng vẫn theo tiêu chí deterministic (ready → timely → residual → chi phí → tốc độ).

`structural_gate`: `margin_condition_met`, `need_exceeds_opex`, `gate_met`, `ebitda_negative_months`, `ebitda_corroborates` (EBITDA âm ≥ 6/12 tháng), `conflict`, `rm_review_required`, `note`.

`data_controls`: `usd_accounts_excluded`, `vnd_accounts_reconciled`, `vnd_accounts_unreconciled[]`, `rut_von_chu_entries`, `rut_von_chu_total_vnd`, `missing_critical_payment_date`, `missing_harvest_date`, `overdue_ar_count`, `overdue_ap_count`.

`checklist[]`: `{ma_ho_so, ten_ho_so, trang_thai, source, missing}`; `source` = `bank_retrieved` (`sao_ke`, `uy_quyen_cic`) / `customer_supplied` (`dk_kd`, `dk_hkd`, `to_khai_thue`, `bctc`) / `unknown`.

### 8.3 `GET /api/v1/diagnosis/{sme_id}` → `DiagnosisReport`

`funding_need_13w_vnd`, `funding_need_26w_vnd`, `first_negative_week`, `safety_buffer_vnd`, `findings[]` (phát hiện engine kèm bằng chứng), `levers[]` (đòn bẩy phi tín dụng đề xuất), `pain_codes[]` (nhãn chuẩn P01–P16, quy tắc ở [`pain-code-rules.md`](pain-code-rules.md)), `payroll_urgency`, `anchor_buyers`.

### 8.4 `POST /api/v1/diagnosis/{sme_id}/optimize` → `OptimizeResponse`

Body `{"levers": [OptimizeLeverRequest, …]}`:

| Trường | Kiểu | Áp dụng cho | Ràng buộc |
|---|---|---|---|
| `lever` | enum | — | `thu_som_cong_no`, `dan_no_ncc`, `von_chu` |
| `invoice_ids` | string[] | `thu_som_cong_no` | thuộc hồ sơ, chưa dùng ở đòn bẩy khác |
| `discount_pct` | number | `thu_som_cong_no` | 0–0,2 (mặc định 0,02) |
| `bill_ids` | string[] | `dan_no_ncc` | khoản phải trả chưa quá hạn |
| `extra_days` | int | `dan_no_ncc` | 1–90 (mặc định 14) |
| `amount_vnd` | int | `von_chu` | ≥ 0 |

```json
// request
{"levers": [{"lever": "von_chu", "amount_vnd": 500000000}]}
// response (rút gọn)
{"sme_id": "SME0009", "funding_need_before_26w_vnd": 5306000000, "funding_need_after_26w_vnd": 4806000000,
 "reduction_vnd": 500000000, "delta_vnd": -500000000, "direction": "decreased",
 "payables_after_horizon": [], "applied_levers": ["…"], "forecast_after": {"…": "…"}}
```

Mỗi hóa đơn/khoản phải trả chỉ dùng một lần. Nguồn trùng, khoản quá hạn với giãn nợ, hoặc không đối chiếu được với dòng tiền gốc → `422`. `delta_vnd` = nhu cầu sau − nhu cầu trước; `payables_after_horizon` liệt kê khoản còn phải trả sau tuần 26.

---

## 9. Khối 2 — Stress-test nguồn trả nợ (§8.4)

### 9.1 `POST /api/v1/stress-test/{sme_id}` → `StressTestResponse`

Body: `{"invoice_id": "AR-SME0009-0055", "delay_days": 14}` — `invoice_id` phải thuộc hồ sơ; `delay_days` 1–28.

Engine tính lại 26 tuần **một lần** (trừ ở tuần cũ, cộng ở tuần mới đúng một lần), so sánh trước/sau và kiểm tra lại phương án gốc.

| Trường | Ý nghĩa |
|---|---|
| `scenario` | `{invoice_id, delay_days, original_date, revised_date, base_lowest_balance_vnd, base_funding_need_vnd, horizon_exceeded}` |
| `baseline_decision`, `stressed_decision` | Quyết định trước/sau |
| `baseline_top`, `stressed_top` | Phương án dẫn đầu trước/sau |
| `repayment_status` | `safe`, `broken`, `no_baseline_plan`, `insufficient_evidence` (khoản thu vượt tuần 26), `not_applicable` (không khuyến nghị vay) |
| `repayment_broken`, `risk_increased` | Cờ tóm tắt |
| `mapping_status` | `verified` / `horizon_exceeded` (kịch bản chưa xác minh, không trả phương án `ready`) |
| `comparison` | `StressComparison`: đáy số dư, tuần âm đầu, nhu cầu 13w/26w, sản phẩm/số tiền top, tổng nguồn trả — mỗi chỉ tiêu có giá trị trước, sau và delta |
| `baseline_repayment`, `original_under_stress`, `recalculated_repayment` | `RepaymentBreakdown` theo tuần trả: giải ngân, tất toán, số dư trước/sau trả, gốc, chi phí, số dư thấp nhất sau trả, vùng đệm, phần nhu cầu chưa được bù |
| `affected_repayment_sources[]` | Nguồn trả bị ảnh hưởng |
| `non_credit_alternatives[]` | Đòn bẩy phi tín dụng ưu tiên khi `risk_increased=true` |
| `adjustments[]` | Đề xuất tự điều chỉnh: `giam_so_tien_vay`, `rut_ngan_ky_han`, `yeu_cau_dat_coc`, `khong_nen_vay`, `giu_nguyen` |
| `retest_attempts[]` | Tối đa 3 phương án thử lại: `{product_id, amount_vnd, payoff_date, feasible, reason, repayment_source_ids}` |
| `stressed_analysis` | `CaseCashflowAnalysis` dưới kịch bản |

Ví dụ `comparison` (SME0009, `AR-SME0009-0055` +14 ngày):

```json
{"baseline_lowest_balance_vnd": -4959512000, "stressed_lowest_balance_vnd": -5688734000,
 "lowest_balance_delta_vnd": -729222000, "baseline_funding_need_26w_vnd": 5306000000,
 "stressed_funding_need_26w_vnd": 6035000000, "funding_need_26w_delta_vnd": 729000000,
 "baseline_top_product": "P-MB-WC", "stressed_top_product": "P-MB-WC", "…": "…"}
```

`repayment_status: "broken"` ở ví dụ này: giữ khoản vay 5,306 tỷ sẽ thiếu 729 triệu; phương án tính lại 6,035 tỷ đạt kiểm tra theo tuần.

### 9.2 `POST /api/v1/stress-test/{sme_id}/presets?invoice_id=`

Chạy 3 preset +7/+14/+28 ngày trên một hóa đơn (mặc định khoản lớn nhất trong `stress_candidates`). Response `{sme_id, invoice_id, presets: [7, 14, 28], results: StressTestResponse[]}` theo thứ tự preset.

---

## 10. Trợ lý AI điều phối kịch bản

### 10.1 `GET /api/v1/advisory/status`

`{"llm_configured": false}`. `true` chỉ cho biết đã cấu hình; `llm_used: true` trong một câu trả lời mới xác nhận AI đã tham gia lượt đó.

### 10.2 `POST /api/v1/advisory/{sme_id}/chat` → `AdvisoryChatResponse`

Request:

| Trường | Kiểu | Bắt buộc | Ràng buộc |
|---|---|---|---|
| `message` | string | ✓ | 1–2000 ký tự, được che PII trước khi gửi LLM/lưu trace |
| `context` | object | | `{sme_id, invoice_id, delay_days?}` — kịch bản đang xem để hỏi tiếp (“nếu tăng lên 21 ngày”). Backend xác minh hồ sơ, hóa đơn, consent |

```json
{"message": "Nếu hóa đơn AR-SME0009-0055 chậm 14 ngày thì sao?",
 "context": {"sme_id": "SME0009", "invoice_id": "AR-SME0009-0055", "delay_days": 7}}
```

Response:

| Trường | Ý nghĩa |
|---|---|
| `action` | `stress_test`, `explain`, `optimize`, `clarify`, `unknown` |
| `reply` | Diễn giải tiếng Việt; số liệu luôn lấy từ engine, đã lọc ngôn từ ngụ ý phê duyệt |
| `llm_used`, `fallback_reason` | `fallback_reason`: `not_configured`, `timeout`, `provider_error`, `invalid_output`, `scenario_mismatch` |
| `timed_out`, `manual_fallback` | Khi LLM quá `LLM_TIMEOUT_SECONDS` (mặc định 15 giây, tối đa 25 giây) hoặc lỗi: `{reason, endpoint, suggested_invoice_id, suggested_delay_days, candidate_invoice_ids}` để RM chạy tay |
| `stress_result` | `StressTestResponse` khi `action=stress_test` |
| `diagnosis`, `optimization` | Kết quả công cụ khi hỏi nguyên nhân / phi tín dụng |
| `clarification` | Khi thiếu hoặc mơ hồ thông tin: `{invoice_id?, delay_days?, candidate_invoice_ids[], invoice_choices[]}`. Mỗi lựa chọn có `invoice_id`, `amount_vnd` và `expected_date`. |
| `tool_runs[]` | Công cụ đã chạy thật: `classify_request`, `cashflow_analysis`, `stress_test`, `diagnosis`, `non_credit_simulation`, `policy_lookup` |
| `references[]` | Quy tắc nghiệp vụ được trích: `{id, title, excerpt, source}` |
| `trace_id`, `trace_mode`, `trace_status` | Bản ghi trace trong `ai_scenario_traces` |
| `model_usage` | Model, byte prompt, số token vào/ra/cache khi provider báo và số lượng dữ liệu ngữ cảnh. `null` khi chưa thử gọi provider. API trace cũng trả thông tin này, giữ tương thích với các bản ghi cũ. |

Không cấu hình LLM: hệ thống phân loại câu hỏi theo quy tắc. Ví dụ câu được hiểu: “Nếu nguồn thu lớn nhất về chậm 14 ngày thì sao?”, “Nếu tăng lên 21 ngày thì sao?”, “Vì sao doanh nghiệp cần vay?”, “Phương án nào phù hợp nhất?”, “Làm sao giảm nhu cầu vay?”.

Khi có nhiều hóa đơn cùng lớn nhất hoặc nhiều nguồn trả chính đủ điều kiện, API trả `clarify`, giữ số ngày và chờ RM chọn trước khi mô phỏng.

Lỗi: hóa đơn ngoài hồ sơ hoặc `delay_days` ngoài 1–28 → `422`.

### 10.3 `GET /api/v1/advisory/{sme_id}/suggested-scenarios`

Tối đa 3 kịch bản 1-click:

```json
[{"label": "Thử chậm 14 ngày (AR-SME0009-0055)", "prompt": "Nếu hóa đơn AR-SME0009-0055 về chậm 14 ngày thì sao?",
  "invoice_id": "AR-SME0009-0055", "delay_days": 14, "amount_vnd": 729222000, "expected_date": "2026-12-26"}]
```

### 10.4 `GET /api/v1/advisory/{sme_id}/traces?limit=20`

`limit` 1–100. `ScenarioTraceOut[]`: `trace_id, sme_id, question_masked, mode, status, model_name, action, parsed_invoice_id, parsed_delay_days, repayment_broken, risk_increased, error_detail, latency_ms, created_at`. Lọc cứng theo `sme_id`.

### 10.5 `GET /api/v1/advisory/cache-metrics`

Yêu cầu phiên đăng nhập quản trị viên. Trả tổng hợp 60 phút gần nhất theo cặp nhà cung cấp và model, gồm lượt có log, lượt báo đủ số liệu, lượt có cache hit, tổng token đầu vào và token đọc từ cache. Kết quả chỉ chứa số liệu tổng hợp, tối đa 1.000 lượt có log mới nhất. Phản hồi có `Cache-Control: private, no-store`.

---

## 11. RM Review & Approve (BR-10)

### 11.1 State machine

```
draft ──submit──▶ in_review ──approve──▶ approved ──publish──▶ published
  ▲                  │
  │               return (bắt buộc reason)
  │                  ▼
  └──── submit ── returned
edit / scenario (từ draft, returned, approved, published) ──▶ revision mới, trạng thái draft, xóa approved_revision
```

- `customer-advisory` chỉ mở khi trạng thái `approved`/`published` **và** `approved_revision == current_revision`; ngược lại `409`.
- `customer-advisory?revision=published` trả bản đã chốt gần nhất (`published_revision`), xem được cả khi RM đã tạo bản nháp mới. Nếu chưa chốt bản nào, API trả `409 NOT_PUBLISHED`.
- `rm_note` trong bản tư vấn lấy từ ghi chú của lần **edit** gần nhất (≤ revision xuất). Lý do đổi kịch bản là ghi chú nội bộ, chỉ nằm trong audit, không gửi khách.
- `scenario` giữ nguyên số tiền/sản phẩm RM đã chỉnh (`overrides`). Đổi sang đúng kịch bản đang có, hoặc `edit` không đổi gì, trả `409 NO_CHANGE`.
- `approve` vẫn cho phép khi hồ sơ còn thiếu, nhưng ghi danh sách thiếu vào `reason` của audit. Đặt `H4B_REVIEW_FOUR_EYES=1` để bắt buộc người duyệt khác người gửi duyệt (`409 FOUR_EYES`).
- `note`, `reason` được che PII; cụm từ ngụ ý phê duyệt khoản vay bị chặn (`409`).
- Mọi thao tác kiểm tra đủ 3 scope consent; truyền `?sme_id=` để kiểm tra chủ phiên (`403 CROSS_CUSTOMER_ACCESS_DENIED`).
- Mọi hành động ghi `review_audit_log` (actor, action, reason, revision, thời điểm).

### 11.2 Request

| Endpoint | Body |
|---|---|
| `POST /review/sessions` | `{sme_id*, created_by* (1–100), invoice_id?, delay_days? (1–28)}` — `invoice_id` và `delay_days` phải đi cùng nhau |
| `submit`, `return` | `{actor* (1–100), reason}` — `return` bắt buộc `reason` |
| `publish` | `{actor* (1–100), reason, revision_no?}`. UI gửi phiên bản đã xem trước; nếu phiên bản khác với bản hiện tại, API trả `409`. Trạng thái `published` đánh dấu bản tư vấn sẵn sàng chia sẻ. |
| `approve` | `{actor*, revision_no*, confirmations*}`. Ba xác nhận `funding_and_repayment`, `risks_and_documents`, `customer_summary` đều phải là `true`. Sai phiên bản trả `409`, thiếu xác nhận trả `422`. |
| `edit` | `{actor*, note, amount_vnd? (≥0), ma_san_pham?}` |
| `scenario` | `{actor*, invoice_id?, delay_days? (1–28), reason}` — bỏ trống cả hai để về kịch bản cơ sở |

### 11.3 `ReviewSessionOut`

```json
{
  "session_id": "RS-03519df42f", "sme_id": "SME0009", "status": "draft",
  "current_revision": 1, "approved_revision": null, "published_revision": null,
  "created_by": "rm_demo", "created_at": "2026-12-20T08:05:07+00:00",
  "revisions": [{"revision_id": "RV-fcf6e78761", "revision_no": 1, "note": "", "overrides": {}, "created_by": "rm_demo", "created_at": "…"}],
  "audit_trail": [{"actor": "rm_demo", "action": "create", "reason": "", "revision_no": 1, "created_at": "…"}],
  "current_payload": {"analysis": {"…": "CaseCashflowAnalysis"}, "overrides": {}, "scenario": {"invoice_id": "AR-SME0009-0055", "delay_days": 14}},
  "state_token": "eNp9TzuPwjAM_i9e…qBw80IDb8Y"
}
```

### 11.4 `GET .../customer-advisory` → `CustomerAdvisoryOut`

`session_id, sme_id, status, exported_revision_no, revision_id, approved_by, approved_at, published_by, published_at, decision, funding_need_13w_vnd, funding_need_26w_vnd, factual_deficit_vnd, safety_buffer_vnd, recommended_product, repayment_sources[], vpbank_alternative, scenario_applied, rm_note, missing_documents[], available_documents[], provenance`.

`recommended_product` mang `draw_date`, `payoff_date`, `days_used` và `estimated_cost_vnd` từ phiên được duyệt. Mỗi `repayment_sources[]` mang mã, loại, số tiền và `expected_date`. `decision_rationale`, `customer_next_steps` và `non_credit_actions` phục vụ đối thoại với khách hàng.

Khi dùng phương án phi tín dụng xác nhận, gửi `non_credit: OptimizeRequest` trong body của chat, stress-test và tạo phiên RM. Endpoint stress presets nhận trực tiếp body `OptimizeRequest` tùy chọn. Đổi kịch bản chậm thu trên một phiên RM giữ nguyên các giả định phi tín dụng của phiên.

Khi RM đổi số tiền, bản xuất giữ số tiền RM nhập (`original_amount_vnd` là số engine), bỏ chi phí cũ và `ready=false` cho tới khi kiểm tra lại.

---

## 12. Luồng gọi chuẩn

```
RM UI                         API                                   Ghi chú
  │ POST /consent ───────────▶ 201 {consent_token}                   lưu token (sessionStorage)
  │ GET  /consent/{id}/status ▶ all_granted                          [X-H4B-Consent]
  │ GET  /diagnosis/{id} ─────▶ P01–P16, levers                      [X-H4B-Consent]
  │ POST /diagnosis/{id}/optimize ▶ nhu cầu trước/sau
  │ GET  /cashflow/forecast/{id} ▶ 26 tuần + decision_branch
  │ GET  /cashflow/analyze/{id} ─▶ decision, ranked_options, checklist
  │ POST /advisory/{id}/chat ──▶ action=stress_test, stress_result    hoặc POST /stress-test/{id}
  │ POST /review/sessions ─────▶ 201 {session_id, state_token}       lưu state_token
  │ POST .../submit|approve|publish ▶ [X-H4B-Consent, X-H4B-Review-State]
  │ GET  .../customer-advisory ▶ bản tư vấn đã duyệt
  │ 403 CONSENT_REQUIRED bất kỳ lúc nào ─▶ xóa token, hỏi RM xác nhận lại, chạy lại bước hiện tại
```

```bash
BASE=http://127.0.0.1:8000
TOKEN=$(curl -s -X POST $BASE/api/v1/consent -H "Content-Type: application/json" \
  -d '{"sme_id":"SME0009"}' | python -c "import json,sys;print(json.load(sys.stdin)['consent_token'])")
curl -H "X-H4B-Consent: $TOKEN" $BASE/api/v1/cashflow/forecast/SME0009
curl -X POST -H "X-H4B-Consent: $TOKEN" -H "Content-Type: application/json" \
  $BASE/api/v1/stress-test/SME0009 -d '{"invoice_id":"AR-SME0009-0055","delay_days":14}'
```

---

## 13. Tích hợp bên ngoài trong MVP và sau MVP

MVP gọi LLM nếu đã cấu hình. CIC, Core Banking và e-Invoice dùng các adapter mô phỏng ở mục 6 đọc SQLite. Kết nối ngân hàng thật, SSO và ký số thuộc phạm vi sau MVP.

| # | Hệ thống | Mục đích | Trạng thái MVP | Endpoint nội bộ thay thế |
|---|---|---|---|---|
| E1 | CIC (Trung tâm Thông tin tín dụng NHNN) | Nhóm nợ, dư nợ, hạn mức | Mock | `GET /api/v1/mocks/cic/{sme_id}` |
| E2 | Core Banking VPBank | Tài khoản, sao kê, hạn mức hiện hữu | Mock | `GET /api/v1/mocks/core-banking/{sme_id}` |
| E3 | Nhà cung cấp hóa đơn điện tử / cổng Tổng cục Thuế | Hóa đơn, AR/AP, tờ khai | Mock | `GET /api/v1/mocks/e-invoice/{sme_id}` |
| E4 | LLM provider: DeepSeek (`deepseek-flash`, hiện là DeepSeek-V4.1-Flash-1214, endpoint `https://api.deepseek.com/chat/completions`); hoặc OpenAI-compatible / Anthropic | Phân loại câu hỏi RM thành kịch bản stress-test, diễn giải | Đang dùng khi có `DEEPSEEK_API_KEY` (hoặc `LLM_API_KEY`); lỗi/hết hạn mức thì dùng bộ phân loại quy tắc | `POST /api/v1/advisory/{sme_id}/chat` |
| E5 | SSO/IAM ngân hàng (OIDC) | Định danh RM, phân quyền | Sau MVP | — |
| E6 | Ký số consent / eKYC | Consent hợp đồng (§8.7) | Sau MVP | Ghi nhận mô phỏng qua `POST /api/v1/consent` |

---

## 14. Cấu hình liên quan đến API

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `H4B_DATA_DB` | — (Vercel: dataset đóng gói) | Dataset SQLite read-only |
| `H4B_APP_DB` | `./h4b_app.sqlite` (sandbox Vercel: `/tmp/h4b_app.sqlite`) | SQLite trạng thái khi DSN trống |
| `H4B_APP_DATABASE_URL` | trống | DSN PostgreSQL cho trạng thái dùng chung |
| `H4B_AUTH_MODE` | `sandbox` | `required` bật tài khoản, phân công và vai trò |
| `H4B_CONSENT_MODE` | `store` (Vercel: `token`) | Mục 2.2 |
| `H4B_REVIEW_FOUR_EYES` | tắt | `1` bắt buộc RM phê duyệt khác RM gửi duyệt |
| `H4B_STATE_SECRET` | khóa sandbox | Khóa ký token. **Đặt trên Vercel** (Project → Settings → Environment Variables) |
| `LLM_PROVIDER`, `LLM_API_KEY`, `LLM_MODEL`, `LLM_BASE_URL`, `LLM_TIMEOUT_SECONDS` | trống / `15` | Bật trợ lý AI (mục 10). Timeout tối đa 25 giây. |
| `DEEPSEEK_API_KEY`, `LLM_ROUTER_MODEL` | trống / `deepseek-flash` | Dùng khi `LLM_PROVIDER=deepseek`. Key đặt trong secret của backend, không commit |
| `LLM_DEEPSEEK_RPM`, `LLM_DEEPSEEK_DAILY_CALLS` | `12` / `60` | Hạn mức gọi DeepSeek mỗi phút / mỗi ngày; `0` tắt gọi DeepSeek |

---

| Môi trường | Dataset | Trạng thái ứng dụng |
| --- | --- | --- |
| Local | SQLite BTC chỉ đọc | SQLite riêng hoặc PostgreSQL |
| Kiểm thử | Fixture SQLite hoặc SQLite BTC chỉ đọc | SQLite tạm và schema PostgreSQL cách ly |
| Production có đăng nhập | SQLite BTC đóng gói, chỉ đọc | PostgreSQL dùng chung |

Khi cả hai biến được đặt, DSN hợp lệ trong `H4B_APP_DATABASE_URL` được ưu tiên. DSN khác `postgresql://` hoặc `postgres://` bị từ chối. Chỉ khi DSN trống mới đọc `H4B_APP_DB`.

## 15. Kiểm thử hợp đồng

- `pytest` — unit + API, gồm `tests/test_stateless_instances.py` (consent/review qua 2 instance), `tests/test_openapi_contract.py` (OpenAPI không lệch code).
- `cd frontend && npm run test:e2e:serverless` — Playwright chạy 6 màn hình trên 2 backend có DB riêng sau proxy luân phiên (giả lập Vercel).

## 16. Danh mục, phân quyền và lịch sử

Chế độ `H4B_AUTH_MODE=required` xác thực Bearer token. Mọi thao tác theo hồ sơ xác minh phân công trên backend. Mọi truy xuất dữ liệu được bảo vệ vẫn cần consent phù hợp. Reviewer đã được phân công phê duyệt hoặc trả lại kèm lý do. RM ghi consent, tạo, sửa, gửi duyệt, xem trước và chốt. Người thao tác audit lấy từ phiên đăng nhập.

Đếm theo tags trong OpenAPI. Lõi: System 1, Consent 5, Mocks 3, Rules 3, Cashflow 4, Diagnosis 2, Stress 2, Advisory 4, Review 10. Mở rộng: Workspace access 6, Workspace 8.

| Thao tác | Đầu vào và quyền | Phản hồi thành công | Lỗi chính |
| --- | --- | --- | --- |
| GET `/api/v1/auth/config` | Không cần phiên | 200, `login_required`, `shared_database` | — |
| POST `/api/v1/auth/session` | JSON `username`, `password` | 200, token và `WorkspaceIdentityOut` | 401 sai thông tin, 404 sandbox, 422 dữ liệu sai |
| DELETE `/api/v1/auth/session` | Bearer phiên cần thu hồi | 200, `signed_out` | 401 phiên không hợp lệ |
| GET `/api/v1/auth/me` | Bearer | 200, tên, vai trò, hồ sơ và chế độ lưu trữ | 401 |
| GET `/api/v1/auth/assignments` | Admin | 200, tài khoản RM/Reviewer và hồ sơ được giao | 401, 403 |
| POST `/api/v1/auth/assignments` | Admin, JSON `username`, `sme_id` | 200, `assigned` | 401, 403, 404 hồ sơ/tài khoản, 422, 503 dataset |
| GET `/api/v1/workspace/portfolio` | `offset ≥ 0` (mặc định 0), `limit 1–25` (mặc định 10) | 200, `PortfolioOut`, gồm `cases`, `next_offset` và chỉ số trang được phép đọc | 401, 422, 503 |
| GET `/workspace/{sme_id}/scenarios` | Hồ sơ, Bearer và consent | 200, `SavedScenario[]` | 401, 403 |
| POST `/workspace/{sme_id}/scenarios` | RM, JSON `invoice_id`, `delay_days`, `non_credit` tùy chọn | 201, `SavedScenario` với `inputs`, `result` và người lưu | 401, 403, 404, 422, 503 |
| GET `/workspace/{sme_id}/alerts` | Hồ sơ, Bearer và consent | 200, `WorkspaceAlert[]` | 401, 403 |
| POST `/workspace/{sme_id}/events` | RM, `kind` và trường liên quan tùy loại sự kiện | 201, `WorkspaceAlert`: bản đối chiếu, số liệu tính lại, mức độ, vốn thiếu nếu giữ số tiền cũ | 401, 403, 404, 422, 503 |
| POST `/workspace/{sme_id}/alerts/{alert_id}/acknowledge` | RM, mã hồ sơ và cảnh báo | 200, cảnh báo kèm `resolved_by` và `resolved_at` | 401, 403, 404 |
| GET `/workspace/{sme_id}/productivity` | Hồ sơ, Bearer và consent | 200, `ProductivityOut`, từ lúc tạo tới lần chốt đầu và số bản lưu | 401, 403 |
| POST `/workspace/{sme_id}/handover` | Hồ sơ, Bearer và consent. `mode`: `summary`, `changes`, `pending`, `handover` | 200, `HandoverOut` với nguồn, tham chiếu, số liệu bản chốt và cờ `llm_used` | 401, 403, 404, 422, 503 |

Các route rút gọn ở trên dùng tiền tố `/api/v1`. Swagger cung cấp schema đầy đủ, gồm 422 do framework kiểm tra và 503 khi không mở được dataset. Trong chế độ đăng nhập, 401 là thiếu hoặc hết hiệu lực phiên, 403 là sai phạm vi hồ sơ, vai trò hoặc consent. 403 có thể mang `detail` hoặc `ErrorResponse`. Case không có consent vẫn có thể xuất hiện với chỉ số rỗng trong danh mục đã phân công.

Để mở lại bản tư vấn đã chốt, gọi `GET /api/v1/review/sessions/{session_id}/customer-advisory` với `sme_id` và `revision_no` tương ứng.

`ReviewSessionOut.revisions[].snapshot` mang nhu cầu vốn, vùng đệm, phương án, chi phí, ngày trả, giả định và chứng từ từ bản lưu. `CashflowForecast.calculation` và `ProductOptionEvaluation.pricing_evidence/score_evidence` cung cấp dữ kiện tính toán.

Ba mock API nhận `simulation=normal|timeout_once|timeout|unavailable|stale|conflict` sau kiểm tra consent. `timeout_once` mô phỏng thành công ở lần thử lại. `timeout` và `unavailable` trả 504/503 cùng gợi ý thử lại. `stale` và `conflict` trả 409 và yêu cầu đối chiếu lại.
