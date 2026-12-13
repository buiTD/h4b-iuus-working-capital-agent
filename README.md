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
│       ├── main.py                 # FastAPI app (/health, /api/v1/consent, /api/v1/mocks/*, /api/v1/eligibility/*)
│       ├── mocks/                  # Dịch vụ giả lập ngoài (CIC, Core Banking, e-Invoice)
│       ├── rules/                  # Máy luật 10 điều kiện ràng buộc Appendix A (A1–A10)
│       └── security/               # PII masking & quản lý Consent theo từng sme_id
├── docs/                           # Tài liệu kỹ thuật (D7 API Spec, D8 Prompt Engineering Doc)
├── frontend/                       # Không gian UI (Designer / DEV1)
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

## 3. Chạy API Server & Kiểm thử các Mock Endpoints

Khởi động FastAPI server ở cổng `8000`:

```bash
uvicorn app.main:app --app-dir backend --reload
```

Truy cập Swagger UI tại: `http://127.0.0.1:8000/docs`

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

## 7. Assumptions, Limitations & Testing 4 Tình huống (Deliverable D10 — đang hoàn thiện ở W1/W2)

### Assumptions (Giả định hiện tại ở T-02)
* Ngày chốt đánh giá mặc định là `2026-12-03`; tỷ giá USD/VND minh họa cố định `25.400` theo `data/manifest.json`.
* Trong sandbox, consent được lưu in-memory qua `POST /api/v1/consent`; khi nâng cấp ở W2 có thể lưu bền vào DB ứng dụng riêng (tách biệt hoàn toàn khỏi `H4B_DATA_DB`).

### Limitations (Giới hạn hiện tại ở T-03)
* Scope tới T-03 đã hoàn thiện khung repo, CI, `H4B_DATA_DB`, Consent/PII masking, 3 mock APIs (`CIC`, `Core Banking`, `e-Invoice`) và **Máy luật 10 điều kiện Appendix A** (`A1`–`A10`, lưu `first_rule_id`, `first_reason`, `all_violations`).
* Engine dự báo dòng tiền 26 tuần, định cỡ/xếp hạng phương án (`/forecast`, `/evaluate`), tích hợp LLM và màn hình UI đang được phát triển ở các task tiếp theo trong W1–W2.

### Testing 4 Tình huống Demo (Scaffold cho W2)
* [ ] **Tình huống 1 — `SME0009` (Market):** Thiếu vốn do nhập tồn kho; so sánh ≥2 phương án + VPBank alternative *(mới pass smoke test mock data ở T-02)*.
* [ ] **Tình huống 2 — `SME1091` (VPBank scope):** Công nợ phải thu lớn; chỉ so sánh sản phẩm VPBank + phương án phi tín dụng *(mới pass smoke test mock data ở T-02)*.
* [ ] **Tình huống 3 — `SME0007` (Market):** Biên gộp mỏng hơn chi phí vận hành → khuyến nghị **không vay** + giải pháp thay thế *(mới pass smoke test mock data ở T-02)*.
* [ ] **Tình huống 4 — Case tự chọn:** Hộ kinh doanh / dữ liệu xung đột *(mới pass smoke test `SME1301` mock data ở T-02)*.
