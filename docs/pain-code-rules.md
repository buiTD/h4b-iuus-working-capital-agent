# Rule Register — Nhãn nguyên nhân chuẩn P01–P16 (BR-03, §8.6)

Gán deterministic bởi `backend/app/diagnosis/pain_codes.py`. Mỗi mã trả về
`matched`, `severity`, `detail` và `evidence` truy vết được. Không suy diễn khi
thiếu dữ liệu — trường thiếu được báo là thiếu (Data Contract §8.6).

| Mã | Tên | Luật deterministic (bảng nguồn) | Severity |
|----|-----|---------------------------------|----------|
| P01 | Khách hàng trả chậm hơn điều khoản | Có AR `qua_han` còn dư > 0, hoặc AR mở có `ngay_thu_du_kien < 2026-12-03` (accounts_receivable) | critical nếu tổng ≥ need_26w, ngược lại warning |
| P02 | Đơn hàng lớn phải ứng nguyên liệu | Có sales_orders `da_ky_chua_giao` với `chi_phi_thuc_hien_vnd > 0` (sales_orders) | warning |
| P03 | Chuỗi bán lẻ/siêu thị chiếm dụng vốn | Có khách `phan_loai = sieu_thi` với `dieu_khoan_ngay ≥ 60` (customers) VÀ còn AR mở phân loại `sieu_thi` (accounts_receivable) | warning |
| P04 | Sàn TMĐT giữ doanh thu nhiều ngày | `doanh_thu_san_cho_ve_vnd > 0` (working_capital_cases) | warning |
| P05 | Không có dự báo dòng tiền 13 tuần | Số tuần dự báo < 13 (weekly_cashflow_forecast) | critical |
| P06 | Hạn mức ngân hàng đã dùng gần hết | `han_muc_tong_vnd > 0` và `han_muc_chua_dung_vnd / han_muc_tong_vnd < 10%` (working_capital_cases) | warning |
| P07 | Không đủ tài sản bảo đảm | `loai_tsbd = 'khong'` (working_capital_cases) | info |
| P08 | Hồ sơ tín dụng chưa đầy đủ | Có giấy tờ `trang_thai = 'thieu'` (credit_file_items) | warning |
| P09 | Mùa vụ gom nguyên liệu một lần | Có `ngay_thu_vu_du_kien` (working_capital_cases) | info |
| P10 | Chủ doanh nghiệp lấy tiền cá nhân đắp tạm | Có giao dịch `loai = 'rut_von_chu'` (bank_transactions). Đây là bút toán **balancing** của bộ dữ liệu: tách khỏi chẩn đoán chi phí vận hành, không cảnh báo là nguyên nhân thiếu tiền (Control 3) | info |
| P11 | Trả lương đúng hạn dù chưa thu nợ | Chi phí `loai = 'luong'` với `ngay_trong_thang ≤ 5` (recurring_expenses) | critical nếu `days_until ≤ 4` và `so_ngay_co_the_tu_xoay = 0`, ngược lại warning |
| P12 | NCC đe dọa ngừng giao nếu trễ hạn | Có AP `qua_han` còn dư > 0 (accounts_payable). Khoản AP quá hạn **không** được đề xuất dãn thêm (Control 4) | warning |
| P13 | Hợp đồng có lãi nhưng không đủ tiền nhận | Có sales_orders `da_ky_chua_giao` với `gia_tri_hop_dong_vnd > chi_phi_thuc_hien_vnd` VÀ `need_26w > 0` | warning |
| P14 | Khó so sánh chi phí giữa các kênh | ≥ 2 sản phẩm qua Appendix A (A1–A10) trong phạm vi tư vấn | info |
| P15 | Nợ cũ quá hạn, khó duyệt thêm | `no_qua_han = 1` hoặc `nhom_no_cic ≥ 3` (working_capital_cases) | critical |
| P16 | Doanh thu còn nhưng lợi nhuận vận hành âm | `loi_nhuan_gop_pct − chi_phi_van_hanh_tren_doanh_thu < −0,005` hoặc EBITDA âm ≥ 6/12 tháng (working_capital_cases + monthly_financials) | critical nếu vi phạm ngưỡng biên, ngược lại warning |

## Structural Loss Gate thống nhất (§8.2)

`gate_met = (biên gộp < chi phí vận hành/doanh thu − 0,5đpt) AND (need_26w > 1 tháng chi phí vận hành)`.
`ebitda_corroborates = EBITDA âm ≥ 6/12 tháng`.

- `gate_met ∧ corroborates` → nhánh 4a, quyết định `do_not_borrow_structural`.
- `gate_met ⊕ corroborates` (mâu thuẫn) → cờ `rm_review_required`, không tự động
  duyệt cũng không tự động chặn; RM quyết định trong workflow review.
- 25/25 hồ sơ `gate_met` trong dataset đều có EBITDA âm 12/12 tháng (khớp §8.2).

## Decision matrix 13w/26w (BR-02)

`backend/app/cashflow/decision_matrix.py` — kiểm chứng trên dataset: nhánh 1 = 120
hồ sơ, nhánh 3 = 968, nhánh 4a = 25, nhánh 4b = 237 (nhánh 2 rỗng tĩnh, xuất hiện
động khi dãn nợ NCC chuyển chi sang tuần 14–26).
