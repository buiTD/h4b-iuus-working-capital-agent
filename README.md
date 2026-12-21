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
├── docs/                           # api-specification.md (D7), prompt-engineering.md (D8), pain-code-rules.md
├── frontend/                       # React + Vite + TS: 6 màn hình RM (dashboard → review)
├── scripts/                        # e2e_demo.py: bốn hồ sơ demo và một hồ sơ kiểm thử bổ sung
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
* Bản demo dùng dữ liệu mô phỏng BTC đi kèm repo tại `backend/data/working_capital.sqlite`. Hai CSV đối chiếu 50 hồ sơ và 684 cặp sản phẩm nằm trong `practice_set` của BTC.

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
# H4B_DATA_DB=backend/data/working_capital.sqlite
```

**macOS / Linux:**
```bash
cp .env.example .env
# Sửa H4B_DATA_DB trong .env trỏ tới file working_capital.sqlite thực tế
```

> Repo chứa đúng database mô phỏng dùng để demo. `.env` và SQLite sinh ra cho consent, phiên duyệt và nhật ký thao tác được bỏ qua.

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
3. **Ghi nhận Consent cho `SME0009`** (response có `consent_token`):
   ```bash
   TOKEN=$(curl -s -X POST http://127.0.0.1:8000/api/v1/consent \
     -H "Content-Type: application/json" \
     -d '{"sme_id": "SME0009", "scopes": ["cic", "core_banking", "e_invoice"], "granted_by": "chu_doanh_nghiep", "channel": "sandbox_ui"}' \
     | python -c "import json,sys; print(json.load(sys.stdin)['consent_token'])")
   ```
4. **Truy vấn 3 hệ thống giả lập & Máy luật Appendix A cho `SME0009`** (gửi kèm `X-H4B-Consent`; bắt buộc trên Vercel, tùy chọn khi chạy local):
   ```bash
   H="X-H4B-Consent: $TOKEN"
   curl -H "$H" http://127.0.0.1:8000/api/v1/mocks/cic/SME0009
   curl -H "$H" http://127.0.0.1:8000/api/v1/mocks/core-banking/SME0009
   curl -H "$H" http://127.0.0.1:8000/api/v1/mocks/e-invoice/SME0009
   curl -H "$H" http://127.0.0.1:8000/api/v1/eligibility/SME0009
   curl -H "$H" http://127.0.0.1:8000/api/v1/eligibility/SME0009/P-VPB-REV
   ```

Đặc tả đầy đủ (request/response, mã lỗi, header, luồng gọi, khung API bên thứ ba): [`docs/api-specification.md`](docs/api-specification.md) · OpenAPI: [`docs/openapi.json`](docs/openapi.json).

---

## 4. Chạy Lint & Test Suite (CI cục bộ)

```bash
ruff check backend tests
ruff format --check backend tests
pytest -v
```

* Trong môi trường CI (GitHub Actions) không có file `working_capital.sqlite`, bộ test dùng fixture SQLite giả lập trong `tests/conftest.py` (tự gán `H4B_DATA_DB`).
* Sau khi đổi API, chạy `python scripts/export_openapi.py` để cập nhật `docs/openapi.json` (test `tests/test_openapi_contract.py` sẽ báo nếu quên).
* Khi chạy trên máy local có sẵn `../ai-working-capital-financing/data/working_capital.sqlite` (hoặc đặt `H4B_REAL_DATA_DB`), `tests/test_real_dataset_smoke.py` kiểm chứng 6 hồ sơ thực tế (`SME0009`, `SME1091`, `SME0007`, `SME0043`, `SME0193`, `SME1301`) và `tests/test_practice_eligibility_684.py` đối chiếu khớp **684/684** cặp trong `practice_set/practice_t1_eligibility.csv`.

### Kiểm thử end-to-end bằng Playwright

```bash
cd frontend
npx playwright install chromium        # lần đầu
npm run test:e2e:serverless            # 2 backend có DB riêng sau proxy luân phiên (giả lập Vercel), tự bật/tắt server
npm run test:e2e                       # dùng backend :8000 + Vite :5173 đang chạy sẵn
E2E_BASE_URL=https://<deploy>.vercel.app npm run test:e2e   # chạy trên bản deploy
npm run test:e2e:report                # xem báo cáo HTML, trace khi lỗi
```

Để đo tải API nội bộ, chạy backend local với dataset BTC và dùng
`python scripts/load_test.py --concurrency 1 5 10 --rounds 20`.
Script dùng `SME0009`, đo p50/p95 và tỷ lệ lỗi qua consent, chẩn đoán, tối ưu,
dự báo, đánh giá và stress-test thủ công. Bài đo không gọi LLM. Có thể trỏ đến
proxy loopback cổng 8000 khi hai backend độc lập đang chạy.

Bộ test (`frontend/e2e/`) kiểm tra bốn hồ sơ demo và một hồ sơ bổ sung. Các bài kiểm tra bao phủ consent, áp dụng phi tín dụng xuyên suốt so sánh và duyệt, trợ lý ở 1440/1280/1024px và luồng duyệt lại sau khi sửa. Khi tải lại trang, hệ thống kiểm tra quyền trước khi khôi phục hồ sơ và màn hình. CI chạy job `e2e-playwright`.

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

* **Phương án phi tín dụng:** RM thấy nhu cầu cơ sở và nhu cầu còn lại cạnh nhau. Sau khi RM chọn áp dụng giả định, hệ thống tính lại số tiền, xếp hạng, stress-test và bản tư vấn trên cùng dòng tiền. Khoản chi dời ra ngoài 26 tuần vẫn phải thanh toán và cần thêm dữ liệu để kết luận.
* **Xác nhận trước khi duyệt:** API yêu cầu số phiên bản hiện tại và ba xác nhận của RM về số tiền/nguồn trả, rủi ro/hồ sơ và nội dung dự kiến tư vấn. Bản sửa phải được xác nhận lại. Sau khi duyệt, RM xem trước rồi chốt đúng phiên bản tư vấn để chia sẻ.
* **Bản tư vấn cho khách hàng:** nêu số tiền, chi phí ước tính, ngày giải ngân và tất toán, ngày thu của từng nguồn trả cùng hồ sơ cần bổ sung. Nếu RM sửa số tiền, lịch trả và chi phí cũ được bỏ để RM xác minh lại.

* **Read-only Dataset (`H4B_DATA_DB`):** mọi truy vấn đều mở SQLite với `?mode=ro`, đảm bảo không làm sai lệch dữ liệu gốc.
* **Consent bắt buộc & Cách ly theo `sme_id`:** tất cả endpoint mock (`cic`, `core-banking`, `e-invoice`) đều kiểm tra `ConsentStore` theo đúng cặp `(sme_id, scope)`. Consent của SME này không bao giờ mở quyền cho SME khác.
* **PII Masking:** mã số thuế (`SYN****009`), số tài khoản (`880***901`) và nội dung giao dịch được che trước khi trả ra hoặc ghi log.
* **Tách bạch VND & USD:** tài khoản USD (`loai_tien = 'USD'`) được trả riêng ở `usd_accounts` với cờ `excluded_from_vnd_forecast = true`, tuyệt đối không cộng vào dòng tiền VND.
* **Không tuyên bố phê duyệt vay:** mọi response mock đều gắn `is_mock = true`, `provenance` truy vết tới bảng/bản ghi gốc, và `disclaimer` nêu rõ đây là dữ liệu tư vấn mô phỏng.

---

## 7. Assumptions, Limitations & Testing 4 Tình huống

### Assumptions
* Ngày chốt đánh giá mặc định là `2026-12-03`; tỷ giá USD/VND minh họa cố định `25.400` theo `data/manifest.json`.
* `H4B_APP_DATABASE_URL` bật PostgreSQL dùng chung cho đăng nhập, phân công, consent, bản duyệt, audit, cảnh báo, kịch bản, trace và hạn mức DeepSeek. Mọi instance đọc cùng nguồn trạng thái. Dữ liệu BTC vẫn đến từ SQLite chỉ đọc.
* Khi chưa khai báo DSN, app dùng SQLite ứng dụng `H4B_APP_DB`. Sandbox Vercel dùng SQLite tạm theo instance và token trạng thái. Khi chạy sandbox đó, đặt `H4B_STATE_SECRET` giống nhau trên mọi instance. Cảnh báo, kịch bản và trace bền vững trên Vercel cần DSN PostgreSQL.
* Máy chủ có thể dùng LLM để hiểu câu hỏi. Các số tiền và kết luận được tính từ dữ liệu dự báo. Khi thiếu cấu hình hoặc gặp lỗi, trợ lý chuyển sang phân tích theo quy tắc và hiển thị lý do. Kiểm tra `GET /api/v1/advisory/status` để xem đã cấu hình hay chưa. Một câu trả lời thực tế có `llm_used: true` mới xác nhận AI đã tham gia xử lý lượt đó.

### Limitations
* Chấm điểm phương án (`score` 0–100) theo trọng số của `recommendation-logic.md`; thành phần "điểm kỳ hạn" được định nghĩa là mức sử dụng kỳ hạn `min(1, days_used/tenor)` vì tài liệu tham chiếu không quy định công thức con.
* `score` là điểm tham khảo. Hệ thống xếp hạng lần lượt theo khả năng thực hiện, kịp hạn chi, thiếu hụt còn lại, tổng chi phí, ngày giải ngân sớm nhất và mã sản phẩm. Appendix A kiểm tra điều kiện sản phẩm. D11/D12 kiểm tra tiếp số tiền và kỳ hạn của phương án.
* Trợ lý điều phối mô phỏng, giải thích, tối ưu hoặc hỏi lại. Khi yêu cầu có cả mô phỏng và tìm nguyên nhân, hệ thống chạy lần lượt hai công cụ. Dữ liệu hồ sơ trong demo là dữ liệu mô phỏng. Buyer Payment Reliability nằm ở Roadmap sau MVP.
* [Đánh giá trợ lý và cấu hình kỹ thuật](docs/prompt-engineering.md) ghi kết quả chạy model thật và fallback, cách chạy MCP local, theo dõi bằng OpenTelemetry và đo prompt caching.
* [Cấu hình model và chi phí demo Stress-test](docs/stress-test-provider.md) ghi rõ cách bật DeepSeek cho phân loại câu hỏi, hạn mức, chế độ dự phòng và kế hoạch dùng Gemini cho chatbot.

### Danh mục, lịch sử và bàn giao

* Hồ sơ được phân công xuất hiện ở **Danh mục doanh nghiệp**. Các chỉ số tài chính chỉ dùng những hồ sơ đã đủ quyền truy cập và có dữ liệu trên trang đang xem.
* **Lịch sử tư vấn** lọc theo thời gian và trạng thái phiên, so sánh hai bản lưu, mở đúng bản đã chốt và tạo nháp mới từ giả định. Bản nháp chạy lại engine. Quyết định duyệt và điều chỉnh thủ công của bản cũ cần được xác nhận lại.
* **Dự báo dòng tiền**, **So sánh phương án** và **Stress-test** cho phép kiểm tra công thức nhu cầu vốn, lãi và phí, trọng số xếp điểm, ngày dời khoản thu và kết quả đối chiếu. Có thể lưu và so sánh tối đa ba kịch bản cùng một hồ sơ.
* **Cảnh báo thay đổi** có bảy sự kiện mô phỏng. Engine tính lại trên bản dữ liệu tạm và đối chiếu bản đã chốt gần nhất, hoặc dự báo gốc khi chưa có bản chốt. Sự kiện thu hồi đóng quyền truy cập của hồ sơ trong app. CIC, Core Banking và e-Invoice dùng mock có tình huống lỗi chủ động.
* **Bàn giao hồ sơ** dẫn về dự báo, phiên đã lưu và cảnh báo. LLM tùy chọn sắp xếp bằng mã thứ tự và loại nguồn. Phần hiển thị dùng dữ kiện đã xác minh bởi engine và audit.
* Thời gian vận hành tính từ lúc tạo phiên tới lần chốt đầu tiên, gồm cả thời gian chờ duyệt. Con số hòa vốn 23,6 phút/hồ sơ là giả định kinh doanh. Đo hiệu quả pilot bằng cùng bốn tác vụ, đổi thứ tự thao tác thủ công/IuuS, ghi số người, thời gian và độ chính xác trước khi công bố chênh lệch.

### Bật chế độ có phân quyền

Thiết lập `H4B_AUTH_MODE=required` và `H4B_APP_DATABASE_URL` trên backend dùng chung. Chạy lệnh sau trong môi trường đã cấu hình DSN để tạo tài khoản. Mật khẩu được nhập riêng trong terminal.

```bash
python scripts/create_workspace_user.py advisor01 rm
python scripts/create_workspace_user.py reviewer01 reviewer
python scripts/create_workspace_user.py admin01 admin
```

Admin vào màn hình **Phân công hồ sơ** để gán SME cho RM và Reviewer. RM tạo bản nháp, gửi duyệt và chốt bản đã được duyệt. Reviewer có quyền trả lại hoặc phê duyệt hồ sơ được phân công. Backend lấy tên người thao tác từ phiên đăng nhập. SQLite ứng dụng cũ được đọc qua chế độ local. Khi đổi sang PostgreSQL, dữ liệu vận hành cũ cần được chuyển theo quy trình riêng.

Dùng `H4B_TEST_POSTGRES_DSN` trỏ đến PostgreSQL dành riêng cho kiểm thử để chạy các bài multi-instance trong `tests/test_workspace.py`. Bộ test tạo schema riêng và dọn schema sau khi hoàn tất. Chạy tải trên môi trường local với `python scripts/load_test.py --workspace --base-url http://127.0.0.1:8000`.

Lần đo local trên hai API và PostgreSQL dùng chung với 10 request đồng thời xử lý 200/200 request thành công, gồm 10 endpoint và 0 lượt LLM. P95 danh mục là 1,32 giây và Stress-test là 1,41 giây. Đây là kết quả đo trên máy thử.

### Bốn hồ sơ demo chính
* [x] **`SME0009` (toàn thị trường):** MB và VPBank cùng đáp ứng 5,306 tỷ, dùng vốn 124 ngày. `P-VPB-REV` cần giảm tổng chi phí ít nhất 32.964.070 đồng về 229.195.941 đồng để xếp trước khi các yếu tố khác giữ nguyên. Ở mức hòa chi phí, VPBank có ngày có thể giải ngân sớm hơn. Nếu SME cần vốn ngày 11–12/12/2026, RM có thể ưu tiên kiểm tra phương án VPBank theo hạn chi mới.
  * Demo hóa đơn `AR-SME0009-0055` chậm 14 ngày, ngày thu chuyển từ 26/12/2026 sang 09/01/2027. Nhu cầu vốn tăng lên **6,035 tỷ đồng**. Khoản vay gốc thiếu **729 triệu đồng** so với nhu cầu có tính dự phòng. Cùng sản phẩm được tính lại ở mức 6,035 tỷ đồng và đạt kiểm tra theo tuần. Tại tuần trả ngày 28/04/2027, số dư dự kiến sau gốc và 260,7 triệu đồng chi phí là khoảng 1,462 tỷ đồng, cao hơn mức dự phòng 345,848 triệu đồng. Các khoản thu được liệt kê đã nằm trong dự báo. RM cần xác minh lịch thu chi và hồ sơ trước khi tư vấn.
  * Hỏi tiếp “Nếu tăng lên 21 ngày thì sao?” để giữ cùng hóa đơn và so sánh. Chọn **Áp dụng kịch bản +14 ngày** và chuyển bản +14 sang RM duyệt theo đường chính của demo.
* [x] **`SME1091` (chỉ VPBank):** bao thanh toán `P-VPB-FACT` đáp ứng 4,035 tỷ trong 54 ngày với chi phí 97,9 triệu. Các phương án 500 triệu có chi phí tuyệt đối thấp hơn nhưng để lại hơn 3,5 tỷ nhu cầu. RM có thể thử thu sớm, giãn chi hoặc vốn chủ trước khi đánh giá lại.
* [x] **Tình huống 3 — `SME0007` (thi_truong, nhánh 4a):** biên gộp 15,24% < chi phí vận hành/doanh thu 25,14%, EBITDA âm 12/12 tháng → `do_not_borrow_structural` dù 6/14 sản phẩm qua Appendix A và đủ 5 giấy tờ chung — eligibility không đồng nghĩa affordability.
  * [x] **Tình huống 4 — `SME1305` (hộ kinh doanh, nhánh 4b):** `P-VPB-HKD` định cỡ 1,533 tỷ/124 ngày nhưng chi phí 77,8 triệu vượt số dư tối thiểu sau phục hồi (42,6 triệu tuần 26) → `defer_and_restructure`. Mô phỏng thu sớm mặc định với chiết khấu 2% làm nhu cầu tăng lên 1,535 tỷ. RM có thể thử giãn khoản chi hoặc bổ sung vốn chủ. `P-VPB-LIMIT` 40,6 triệu dưới sàn 50 triệu (D11).

**Kiểm thử bổ sung:** `SME1339` kiểm tra trường hợp hộ kinh doanh thiếu BCTC vẫn có thể được đánh giá qua hóa đơn điện tử. `scripts/e2e_demo.py` chạy bốn hồ sơ chính và hồ sơ bổ sung. `scripts/evaluate_advisory.py` đo khả năng xử lý hội thoại của AI và đối chiếu kết quả với thao tác thủ công.

### Tính năng bổ sung theo BRD 16/12/2026
* **Decision matrix 13w/26w (BR-02):** mọi hồ sơ được phân nhánh 1/2/3/4a/4b kèm hành động bắt buộc và định hướng kỳ hạn (nhánh 3: 45–180 ngày; nhánh 4b: 270–365 ngày), hiển thị ở Decision Banner trên UI.
* **Nhãn nguyên nhân chuẩn P01–P16 (BR-03, §8.6):** gán deterministic từ đủ 15 bảng; payroll-day-5 (P11, 115 hồ sơ), anchor buyer mở bao thanh toán/SCF, quá hạn AR/AP (P01/P12), lỗ cơ cấu (P16).
* **Structural gate thống nhất (§8.2):** biên gộp + EBITDA 12 tháng; mâu thuẫn bằng chứng → cờ `rm_review_required` thay vì tự động duyệt/từ chối.
* **Data Contract 5 kiểm soát (§8.6):** parsing an toàn, loại 85 tài khoản USD, tách 260 bút toán `rut_von_chu` (balancing), đối soát VND 1.350/1.350 tài khoản, không cộng dồn kép khi dịch chuyển dòng tiền.
* **Two-tier D12 (§8.5):** khuyến nghị vô điều kiện (ready) yêu cầu `days_used ≤ kỳ hạn catalogue`; D12 (>1,5× loại; >1,25× trừ 25 điểm) chỉ áp cho ứng viên có điều kiện; coverage band ≥70%/45–70%/<45%.
* **Feasibility gate (§8.4):** gắn giải ngân/trả nợ vào đúng tuần; thủng buffer sau tất toán hiển thị riêng, không phục hồi trước tuần 26 → không ready.
* **Checklist BR-11:** tách giấy tờ ngân hàng truy xuất (có consent: `sao_ke`, `uy_quyen_cic`) vs khách hàng cung cấp (`dk_kd`/`dk_hkd`, `to_khai_thue`, `bctc`), gắn nhãn "không rõ" khi thiếu dữ liệu.
* **Stress-test (§8.4):** preset mặc định +7/+14/+28 ngày qua `POST /api/v1/stress-test/{sme_id}/presets`; kịch bản vượt tuần 26 được gắn cờ `horizon_exceeded` (unverified), không giả định tiền sau kỳ dự báo.
