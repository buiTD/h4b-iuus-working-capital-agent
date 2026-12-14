# H4B Round 2 — AI Working Capital Financing Agent

> **HACK4BIZ S1 — Round 2, Topic 1**  
> MVP hệ thống AI tư vấn vốn lưu động cho SME Việt Nam (phân tích vị thế tài chính, dự báo dòng tiền 26 tuần, sàng lọc & so sánh phương án, khuyến nghị có trách nhiệm kèm nguồn trả nợ và human-in-the-loop review).

---

## 1. Cấu trúc Repository

```text
h4b-wc-agent/
├── .github/
│   ├── workflows/ci.yml            # GitHub Actions CI: ruff check, format check, pytest, frontend check
│   ├── CODEOWNERS                  # Cross-review DEV1 <-> DEV2
│   └── PULL_REQUEST_TEMPLATE.md    # Checklist tuân thủ Hack4Biz (Consent, PII, no loan-approval)
├── backend/
│   └── app/
│       ├── config.py               # Đọc cấu hình & H4B_DATA_DB
│       ├── db.py                   # Kết nối SQLite read-only (?mode=ro) & safe parsers
│       ├── main.py                 # FastAPI app (mocks, eligibility, cashflow, diagnosis, stress, advisory, review)
│       ├── mocks/                  # Dịch vụ giả lập ngoài (CIC, Core Banking, e-Invoice)
│       ├── rules/                  # Máy luật 10 điều kiện Appendix A (A1–A10) + checklist hồ sơ
│       ├── cashflow/               # Engine dự báo 26 tuần, định cỡ/xếp hạng phương án, điều kiện D11/D12, scoring
│       ├── diagnosis/              # Khối 1: chẩn đoán nguyên nhân + tối ưu phi tín dụng
│       ├── stress/                 # Khối 2: điều phối stress-test nguồn trả nợ + tự điều chỉnh khuyến nghị
│       ├── llm/                    # LLM client (OpenAI-compatible), prompts, guardrails, fallback deterministic
│       ├── review/                 # Khối 3: RM Review/Approve workflow + audit trail (SQLite riêng)
│       └── security/               # PII masking & quản lý Consent theo từng sme_id
├── docs/                           # api-specification.md (D7), prompt-engineering.md (D8)
├── frontend/                       # React + Vite + TS: 6 màn hình RM (dashboard → review)
├── scripts/                        # e2e_demo.py: kiểm chứng 4 tình huống demo qua API thật
├── tests/                          # Unit tests, API integration tests, real-dataset smoke tests
├── .env.example                    # Mẫu biến môi trường (copy thành .env, không commit .env)
├── .editorconfig
├── .gitignore                      # Loại trừ .venv, .env, *.sqlite
└── pyproject.toml                  # Dependencies & cấu hình Ruff / Pytest
```

---

## 2. Yêu cầu hệ thống & Cài đặt trên máy sạch

### Yêu cầu
* **Python 3.11+**
* **Git**
* Bộ dữ liệu `working_capital.sqlite` của BTC đặt **ngoài repo Git** (ví dụ `../ai-working-capital-financing/data/working_capital.sqlite`).

### Bước 1: Tạo virtual environment & cài đặt dependencies

**Windows (PowerShell):**
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -e ".[dev]"
```

**macOS / Linux (bash/zsh):**
```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -e ".[dev]"
```

### Bước 2: Cấu hình biến môi trường `H4B_DATA_DB`

**Windows (PowerShell):**
```powershell
Copy-Item .env.example .env
# Chỉnh H4B_DATA_DB trong .env nếu đường dẫn dataset khác mặc định:
# H4B_DATA_DB=..\ai-working-capital-financing\data\working_capital.sqlite
```

**macOS / Linux:**
```bash
cp .env.example .env
# Sửa H4B_DATA_DB trong .env trỏ tới file working_capital.sqlite thực tế
```

> **Lưu ý:** File `.env` và mọi file `*.sqlite` đều được `.gitignore` chặn tuyệt đối để tránh rò rỉ cấu hình hoặc đẩy dataset 73 MB lên GitHub.

---

## 3. Chạy API Server, Frontend & Kiểm thử các Mock Endpoints

Khởi động FastAPI server ở cổng `8000`:

```bash
uvicorn app.main:app --app-dir backend --reload
```

Truy cập Swagger UI tại: `http://127.0.0.1:8000/docs`

### Frontend (6 màn hình RM)

```bash
cd frontend
npm install
npm run dev        # http://localhost:5173 (proxy /api -> 127.0.0.1:8000)
npm run build      # build production (CI chạy lệnh này)
```

Luồng UI: (1) Dashboard ghi consent → (2) Dự báo 26 tuần → (3) Chẩn đoán & chọn đòn bẩy phi tín dụng → (4) So sánh phương án + VPBank alternative + checklist hồ sơ → (5) Stress-test bằng chat tự nhiên hoặc chọn thủ công → (6) RM Review/Approve/Publish kèm audit trail.

### Luồng gọi thử chuẩn (tuân thủ Consent trước khi truy xuất dữ liệu)

1. **Kiểm tra health & kết nối `H4B_DATA_DB`:**
   ```bash
   curl http://127.0.0.1:8000/health
   ```
2. **Thử gọi Mock CIC khi chưa có Consent (trả về `403 CONSENT_REQUIRED`):**
   ```bash
   curl http://127.0.0.1:8000/api/v1/mocks/cic/SME0009
   ```
3. **Ghi nhận Consent cho `SME0009`:**
   ```bash
   curl -X POST http://127.0.0.1:8000/api/v1/consent \
     -H "Content-Type: application/json" \
     -d '{"sme_id": "SME0009", "scopes": ["cic", "core_banking", "e_invoice"], "granted_by": "chu_doanh_nghiep", "channel": "sandbox_ui"}'
   ```
4. **Truy vấn 3 hệ thống giả lập & Máy luật Appendix A cho `SME0009`:**
   ```bash
   curl http://127.0.0.1:8000/api/v1/mocks/cic/SME0009
   curl http://127.0.0.1:8000/api/v1/mocks/core-banking/SME0009
   curl http://127.0.0.1:8000/api/v1/mocks/e-invoice/SME0009
   curl http://127.0.0.1:8000/api/v1/eligibility/SME0009
   curl http://127.0.0.1:8000/api/v1/eligibility/SME0009/P-VPB-REV
   ```

---

## 4. Chạy Lint & Test Suite (CI cục bộ)

```bash
ruff check backend tests
ruff format --check backend tests
pytest -v
```

* Trong môi trường CI (GitHub Actions) không có file `working_capital.sqlite`, bộ test dùng fixture SQLite giả lập trong `tests/conftest.py` (tự gán `H4B_DATA_DB`).
* Khi chạy trên máy local có sẵn `../ai-working-capital-financing/data/working_capital.sqlite` (hoặc đặt `H4B_REAL_DATA_DB`), `tests/test_real_dataset_smoke.py` kiểm chứng 6 hồ sơ thực tế (`SME0009`, `SME1091`, `SME0007`, `SME0043`, `SME0193`, `SME1301`) và `tests/test_practice_eligibility_684.py` đối chiếu khớp **684/684** cặp trong `practice_set/practice_t1_eligibility.csv`.

---

## 5. Quy trình Git, PR Review & Thiết lập Branch Protection trên GitHub

### Quy ước nhánh & Pull Request
1. **Nhánh chính (`main`):** luôn giữ sạch, có code chạy được và pass CI. Không push trực tiếp lên `main`.
2. **Nhánh công việc:** tạo nhánh theo đúng tên nhánh trên tab **Việc** của Buildtolaunch (ví dụ `t-02-setup-ci-mocks`).
3. **Mở Pull Request** vào `main` (dùng sẵn `.github/PULL_REQUEST_TEMPLATE.md`) → Buildtolaunch tự chuyển task sang **Đang làm**.
4. **DEV1 / DEV2 review chéo** + CI workflow `backend-ci` báo xanh → **Merge PR** → Buildtolaunch tự chuyển task sang **Hoàn thành**.

### Hướng dẫn bật Branch Protection cho `main` trên GitHub (Settings → Branches)
1. Vào **Settings → Branches → Add branch protection rule**.
2. Branch name pattern: `main`.
3. Tích chọn:
   * **Require a pull request before merging** → **Require approvals: 1** (và bật *Require review from Code Owners* sau khi cập nhật `@username` trong `.github/CODEOWNERS`).
   * **Require status checks to pass before merging** → chọn check **`Backend Lint & Test (Python 3.11)`** (`backend-ci`).
   * **Do not allow bypassing the above settings** (khuyến nghị).

---

## 6. Kiến trúc & Nguyên tắc tuân thủ (Mục 6.4 Đề bài)

* **Read-only Dataset (`H4B_DATA_DB`):** mọi truy vấn đều mở SQLite với `?mode=ro`, đảm bảo không làm sai lệch dữ liệu gốc.
* **Consent bắt buộc & Cách ly theo `sme_id`:** tất cả endpoint mock (`cic`, `core-banking`, `e-invoice`) đều kiểm tra `ConsentStore` theo đúng cặp `(sme_id, scope)`. Consent của SME này không bao giờ mở quyền cho SME khác.
* **PII Masking:** mã số thuế (`SYN****009`), số tài khoản (`880***901`) và nội dung giao dịch được che trước khi trả ra hoặc ghi log.
* **Tách bạch VND & USD:** tài khoản USD (`loai_tien = 'USD'`) được trả riêng ở `usd_accounts` với cờ `excluded_from_vnd_forecast = true`, tuyệt đối không cộng vào dòng tiền VND.
* **Không tuyên bố phê duyệt vay:** mọi response mock đều gắn `is_mock = true`, `provenance` truy vết tới bảng/bản ghi gốc, và `disclaimer` nêu rõ đây là dữ liệu tư vấn mô phỏng.

---

## 7. Assumptions, Limitations & Testing 4 Tình huống

### Assumptions
* Ngày chốt đánh giá mặc định là `2026-12-03`; tỷ giá USD/VND minh họa cố định `25.400` theo `data/manifest.json`.
* Consent trong sandbox lưu in-memory qua `POST /api/v1/consent`.
* RM review sessions & audit trail lưu trong SQLite ứng dụng riêng (`H4B_APP_DB`, mặc định `./h4b_app.sqlite`) — tách biệt hoàn toàn dataset read-only.
* LLM là tuỳ chọn: để trống `LLM_API_KEY`/`LLM_MODEL` thì hệ thống chạy bằng fallback deterministic (parse từ khóa + narrative từ engine), đảm bảo demo 100% offline (rủi ro R2).

### Limitations
* Chấm điểm phương án (`score` 0–100) theo trọng số của `recommendation-logic.md`; thành phần "điểm kỳ hạn" được định nghĩa là mức sử dụng kỳ hạn `min(1, days_used/tenor)` vì tài liệu tham chiếu không quy định công thức con.
* Thứ tự xếp hạng phương án vẫn theo tiêu chí deterministic (ready → timely → residual → chi phí → tốc độ); `score` hiển thị tham khảo cho RM.
* LLM hiện chỉ điều phối 3 hành động (`stress_test`, `explain`, `optimize`); Buyer Payment Reliability nằm ở Roadmap sau MVP.

### Testing 4 Tình huống Demo (đã chạy end-to-end trên dataset thật + UI)
* [x] **Tình huống 1 — `SME0009` (thi_truong):** nhu cầu 5,31 tỷ; 5 phương án eligible; top `P-MB-WC` (5,31 tỷ, điểm 77); VPBank alternative `P-VPB-REV` kèm reason_gap (chi phí cao hơn ~26,8 triệu, điểm 76); stress-test hóa đơn đầu `AR-SME0009-0057` chậm 14 ngày → nguồn trả nợ an toàn.
* [x] **Tình huống 2 — `SME1091` (chi_vpbank):** chỉ xét sản phẩm VPBank; top `P-VPB-FACT` (4,035 tỷ, điểm 81); chẩn đoán phát hiện khách chậm trả; 4 phương án nội bộ VPBank.
* [x] **Tình huống 3 — `SME0007` (thi_truong):** phát hiện lỗ vận hành cơ cấu (`lo_van_hanh_co_cau`) → quyết định `do_not_borrow_structural` dù có 6 phương án đủ điều kiện hồ sơ — Responsible financing.
* [x] **Tình huống 4 — `SME1305` (hộ kinh doanh, chi_vpbank):** chỉ có `P-VPB-HKD` đủ điều kiện đối tượng hộ kinh doanh; top `P-VPB-HKD` (1,533 tỷ, điểm 75).
* [x] Cả 4 tình huống chạy đủ flow: consent → diagnosis → analyze → stress-test → advisory chat → review (submit → approve → publish) — script `scripts/e2e_demo.py`, kết quả `FAILURES: none`.
