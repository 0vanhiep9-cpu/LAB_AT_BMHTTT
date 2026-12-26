# Thay đổi bản v2 (2026-12-06) so với bản giữa kỳ

Bản gốc giữa kỳ được sao lưu nguyên vẹn trong `_backup_giuaky/`.
Code v2 được sửa với hỗ trợ của AI (Claude), theo cho phép của giảng viên: sinh viên phải hiểu và tự báo cáo.
Mỗi chỗ sửa trong code có ghi chú `[SỬA v2]` hoặc `[THÊM v2]`.

Kiểm tra: 53/53 test pass, pipeline đầy đủ 125 runs chạy dưới 2 giây (Python 3.11.18, đúng phiên bản trong `requirements.txt`).

---

## Lỗi 1. ε bị trừ cứng 0,5 (nặng nhất)

**Ở đâu:** `src/queries.py`, `eps_q = max(epsilon - EPSILON_TEST, 1e-6)` với `EPSILON_TEST = 0.5`.

**Vì sao sai:** với ε = 0,01; 0,05; 0,1; 0,5, ε thực tế dùng cho truy vấn chỉ còn 0,000001. Nhiễu có thang b = 1.000.000, nên 4 mức ε này cho kết quả giống hệt nhau (sai số tương đối khoảng 136.891%). Một nửa lưới ε bị hỏng. Phần ε cho suppression còn bị tính lặp cho từng nhóm và từng truy vấn.

**Sửa:** mỗi truy vấn tiêu đúng ε. Suppression chuyển thành **hậu xử lý** trên số đếm đã thêm nhiễu: nếu số đếm nhiễu < 5 thì trả `None`. Theo định lý hậu xử lý (post-processing), bước này không tốn thêm ngân sách.

**Cách giải thích khi bảo vệ:** "Hậu xử lý một kết quả DP vẫn là DP. Nên ẩn nhóm nhỏ dựa trên số đếm đã có nhiễu thì miễn phí. Còn trừ một hằng số khỏi ε thì sai khi ε nhỏ hơn hằng số đó."

## Lỗi 2. Sổ ngân sách không khớp

**Ở đâu:** `src/experiments.py`. Một ledger dùng chung cho cả khối (nhiều seed, nhiều ε), nên `budget_consumed` cộng dồn (ví dụ 6,64 ở ε = 1).

**Sửa:** mỗi run là một lần công bố độc lập, có ledger riêng với ngân sách đúng 4ε. Bây giờ `budget_consumed = epsilon_total_4q` ở mọi dòng của `privacy_budget.csv`.

## Lỗi 3. Độ nhạy chia cho n thật (Q2, Q4)

**Ở đâu:** Q2 dùng độ nhạy (max − min)/n, Q4 dùng 1/n. Trong đó n là số bản ghi **thật** của nhóm hoặc của toàn bộ dữ liệu.

**Vì sao sai:** n là dữ liệu riêng tư. Thang nhiễu phụ thuộc n thì chính thang nhiễu làm lộ thông tin, và bảo đảm DP không còn đúng.

**Sửa:** tách mỗi truy vấn thành hai phép đo, mỗi phép đo dùng ε/2 (và δ/2 với Gaussian):
- Q2: tổng severity có nhiễu (độ nhạy 1 vì severity ∈ [0, 1]) chia cho số đếm có nhiễu (độ nhạy 1).
- Q4: số kết nối tấn công có nhiễu chia cho tổng số kết nối có nhiễu.

Phép chia là hậu xử lý. Tổng ngân sách của mỗi truy vấn vẫn là ε (composition tuần tự: ε/2 + ε/2).

Test hồi quy `test_ratio_noise_scale_independent_of_n` kiểm tra rằng cắt đôi dữ liệu không làm đổi thang nhiễu.

## Lỗi 4. Gaussian dùng công thức cổ điển cho cả ε ≥ 1

**Ở đâu:** `src/mechanisms.py`, σ = Δ·√(2 ln(1,25/δ))/ε.

**Vì sao sai:** công thức này chỉ được chứng minh khi ε < 1 (Dwork & Roth 2014, Định lý A.1). Test `test_classical_sigma_breaks_for_large_eps` cho thấy ở ε = 10 thì δ thực tế lớn hơn δ = 1e-5 yêu cầu.

**Sửa:** dùng **Analytic Gaussian** (Balle & Wang, ICML 2018, [arXiv:1805.06530](https://arxiv.org/abs/1805.06530)). σ là giá trị nhỏ nhất thỏa điều kiện cần và đủ, tìm bằng chia đôi:

Φ(Δ/(2σ) − εσ/Δ) − e^ε · Φ(−Δ/(2σ) − εσ/Δ) ≤ δ

Điều kiện này đúng với mọi ε > 0 và cho σ nhỏ hơn công thức cổ điển. Ở ε = 1, δ = 1e-5: σ giảm từ 4,84 xuống 3,73. Hàm cổ điển vẫn được giữ (`_gaussian_sigma_classical`) để so sánh trong báo cáo.

## Lỗi 5. Biến thể Adaptive Laplace không thỏa DP

**Ở đâu:** `adaptive_laplace_mechanism`.

**Vì sao sai:**
1. Nhiễu cho bước ước lượng quantile có thang `(max − min)/ε` với max, min lấy từ **dữ liệu riêng tư**.
2. Cộng nhiễu Laplace trực tiếp vào quantile thật là sai, vì độ nhạy của quantile không bị chặn bởi giá trị đó.
3. Độ nhạy của tổng sau clip được tính là 2C. Với quan hệ thêm/bớt 1 bản ghi không âm thì nó là C.
4. Nhánh adaptive của Q4 không bao giờ chạy tới (bị nhánh Laplace bắt trước).

**Sửa:**
1. Clip vào khoảng **công khai** [0, 100.000].
2. Ước lượng quantile 95% bằng **Exponential Mechanism** (Smith, STOC 2011), dùng 20% ε.
3. Clip theo ngưỡng vừa ước lượng, rồi cộng Laplace(C/ε_query), dùng 80% ε.

Adaptive chỉ khác Laplace ở Q3. Với Q1, Q2, Q4 nó dùng Laplace thường, nên số liệu giống hệt Laplace (có ghi trong README).

**Kết quả trung thực:** trên dữ liệu synthetic (sbytes phân bố đều đến 50.000), Adaptive **không tốt hơn** Laplace ở Q3. Ví dụ ở ε = 1, sai số 0,84% so với 0,58%. Lý do là phải chia ngân sách và có sai lệch do clip. Trên dữ liệu thật (sbytes đuôi dài) kết quả có thể khác. Không được tuyên bố "giảm ≥ 15%" như bản giữa kỳ.

## Thay đổi khác

| Thay đổi | File |
| --- | --- |
| Số seed 3 → 5, tổng 125 runs | `experiments.py`, config |
| Miền nhóm 10 loại tấn công cố định (công khai), không lấy từ dữ liệu | `queries.py` |
| Thêm bộ nạp UNSW-NB15 thật (`--real-data`), khử trùng lặp, ghi checksum từng file vào manifest | `dataset.py`, `run_pipeline.py`, `eda.py` |
| Bảng ánh xạ paper: bỏ "Confirmed" và "giảm ≥ 15%"; ghi rõ cái nào không có trong paper | `evaluation.py` |
| Thêm hạn chế L8 (ngưỡng 0,40 làm độ ổn định = 1 gần như mặc nhiên) và L9 (severity là thuộc tính tự gán) | `evaluation.py` |
| `environment.yml` đồng bộ với `requirements.txt` (Python 3.11) | |
| Test mới: analytic Gaussian, adaptive, hồi quy 5 lỗi, loader dữ liệu thật (32 → 53 test) | `tests/` |

## Chạy trên dữ liệu thật (2026-12-06, 22:00)

- Đã chạy `python src/run_pipeline.py --real-data data/raw/unsw` trên 4 file UNSW-NB15_1..4.csv bạn tải về (checksum SHA-256 từng file trong `data/manifest.json`).
- 2.540.047 dòng → bỏ 480.632 dòng trùng → 2.059.415 dòng. Chạy hết khoảng 1,5 phút.
- `results/` = kết quả dữ liệu thật. Kết quả synthetic v2 chuyển sang `results_synthetic/` và `data/processed_synthetic/`.
- **Sửa rò rỉ train/test ở biên thời gian**: dữ liệu thật có nhiều bản ghi cùng một giây, điểm cắt 70% rơi giữa một giây nên train và test chung mốc 1424237811 (EDA báo "FAIL – leakage detected"). `temporal_split` giờ dời điểm cắt tới giây kế tiếp; EDA báo PASS.
- Dữ liệu dẫn xuất lưu dạng parquet (`data/processed/*.parquet`) vì CSV quá lớn.
- Ba điểm cần phân tích trong báo cáo: SC3 FAIL (δ quá lớn so với 1/n), độ ổn định quyết định vô nghĩa với ngưỡng 0,40, và Adaptive bị sai lệch do clip ở Q3 (xem README).

## Bạn cần tự làm tiếp

1. **Dữ liệu thật:** đã chạy (xem mục trên). Để tự chạy lại trên máy, chép 4 file CSV từ `OneDrive_2026-12-06\CSV Files\` vào `data\raw\unsw\` rồi chạy lệnh trên.
2. **Báo cáo:** `report/DT098_Report.md` vẫn là số liệu cũ (sai). Cần viết lại phần phương pháp và kết quả theo v2, và giải thích 5 lỗi trên như một phần đóng góp ("phát hiện và sửa lỗi bản giữa kỳ").
3. **Phân tích:** đọc `results/summary/*.csv` và 9 biểu đồ, tự viết nhận xét. Gợi ý: so sánh Laplace và Gaussian ở cùng ε, vì sao Adaptive không thắng trên dữ liệu này, và vì sao độ ổn định luôn bằng 1.
