## Tóm tắt thay đổi (Summary)
<!-- Mô tả ngắn gọn thay đổi và mục tiêu của PR -->

## Buildtolaunch Task
- Task ID: `T-xx`
- Deliverable: `D9` / `D7` / `D8` / `D10`
- Owner:
- Reviewer:

## Các thay đổi chính (Changes)
-

## Kiểm chứng đã chạy (Verification)
```bash
ruff check backend tests
ruff format --check backend tests
pytest -v
```

## Checklist Tuân thủ Hack4Biz Round 2 (Bắt buộc)
- [ ] Không commit dataset (`*.sqlite`, `*.csv` >5MB) hay secrets (`.env`, API keys) lên Git.
- [ ] Đọc dataset qua biến môi trường `H4B_DATA_DB` ở chế độ read-only.
- [ ] Dữ liệu cá nhân / định danh (`ma_so_thue`, `so_tai_khoan`, ...) được mask trong prompt, log và response khi cần.
- [ ] Có kiểm tra ghi nhận Consent (CIC / dữ liệu khách hàng) trước khi truy cập dữ liệu ngoài.
- [ ] Đảm bảo cách ly dữ liệu giữa các khách hàng (không rò rỉ cross-SME).
- [ ] Không có ngôn từ tuyên bố hoặc ngụ ý khoản vay đã được phê duyệt / giải ngân.
- [ ] Toàn bộ CI checks (`backend-ci`) đều pass xanh.
