# DT098 – Differential Privacy cho Thống Kê Log Bảo Mật

> **Tái lập có chọn lọc:** Jiang & Naumov (2025). *"De re/de dicto distinction: a logicians' perspective on data anonymity"*. Journal of Cybersecurity, 11(1), tyae025. DOI: 10.1093/cybsec/tyae025

---

## Project này làm gì?

Project thêm **Laplace / Gaussian noise** vào thống kê tổng hợp từ log bảo mật (security alert logs) theo lý thuyết **Differential Privacy (DP)**, sau đó đánh giá:
- **Error**: noise làm méo kết quả bao nhiêu %?
- **Decision Stability**: quyết định "có tấn công hay không" có nhất quán qua nhiều lần chạy không?
- **Privacy Budget**: tiêu hao bao nhiêu ε cho mỗi truy vấn?

---

## Chạy ngay (một lệnh)

```bash
pip install -r requirements.txt
python src/run_pipeline.py
```

> Dữ liệu UNSW-NB15 THẬT (tải UNSW-NB15_1..4.csv về data/raw/unsw/):
> ```bash
> python src/run_pipeline.py --real-data data/raw/unsw
> ```
>
> Chạy nhanh để test (~30 giây):
> ```bash
> python src/run_pipeline.py --quick
> ```

---

## Sản phẩm đầu ra sau khi chạy

### 📊 Dữ liệu (`data/`)

| File | Mô tả |
|------|-------|
| `data/processed/alerts.parquet` | Toàn bộ dataset (50,000 dòng × 11 cột) |
| `data/processed/train.csv` | Tập huấn luyện (35,000 dòng) |
| `data/processed/test.csv` | Tập kiểm tra (15,000 dòng) |
| `data/manifest.json` | Checksum SHA-256, provenance, giấy phép |

### 📁 Kết quả thực nghiệm (`results/raw/`)

125 file JSON, mỗi file là **1 lần chạy** với format tên:
```
{mechanism}_eps{epsilon}_seed{seed}.json
```
Ví dụ: `laplace_eps1.0000_seed42.json`, `gaussian_eps0.1000_seed43.json`

Mỗi file chứa: mechanism, epsilon, seed, runtime, 4 query results, budget snapshot.

### 📋 Bảng kết quả (`results/summary/`)

| File | Nội dung |
|------|---------|
| `error_summary.csv` | Relative Error % trung bình ± std theo (mechanism, ε, query) |
| `errors_per_run.csv` | Error chi tiết từng dòng, từng category, từng seed |
| `decision_stability.csv` | Tỷ lệ đồng thuận ALERT/NORMAL, Jaccard top-3, Spearman rank |
| `privacy_budget.csv` | ε tiêu thụ, noise scale (σ hoặc b), composition |
| `ablation_per_query.csv` | Contribution lỗi từng query tại ε=1.0 |
| `compute_cost.csv` | Runtime (giây) và memory (MB) mỗi run |
| `success_criteria.csv` | PASS/FAIL cho 5 tiêu chí đã đăng ký trước |
| `paper_mapping_table.csv` | Ánh xạ từng kết quả với bài báo tyae025 |
| `limitations.csv` | 7 hạn chế từ paper và từ thực nghiệm |
| `eda_report.json` | Phân tích EDA, threat model, trust boundary |
| `raw_runs.csv` | Tổng hợp nhanh tất cả 125 runs |

### 🖼️ Biểu đồ (`results/summary/plots/`)

**5 biểu đồ thực nghiệm chính:**

| File | Nội dung |
|------|---------|
| `fig1_noise_distributions.png` | So sánh phân phối Laplace vs Gaussian tại ε=0.1, 1.0, 10.0 |
| `fig2_error_vs_epsilon.png` | Relative Error % vs ε (log scale) cho cả 4 queries |
| `fig3_decision_stability.png` | Stability score và CI width vs ε |
| `fig4_privacy_utility_tradeoff.png` | Scatter: Error vs Stability (vùng tốt = góc dưới-trái) |
| `fig5_ablation_per_query.png` | Error từng query tại ε=1.0 (bar chart) |

**4 biểu đồ EDA (`plots/eda/`):**

| File | Nội dung |
|------|---------|
| `eda_category_distribution.png` | Phân phối 10 loại tấn công + mean severity |
| `eda_temporal_distribution.png` | Alert volume và attack ratio theo giờ trong ngày |
| `eda_sensitivity_analysis.png` | Noise scale vs ε cho từng query sensitivity |
| `eda_snr_heatmap.png` | Signal-to-Noise Ratio: category × ε (heatmap) |

### 📄 Báo cáo (`report/`)

| File | Nội dung |
|------|---------|
| `DT098_Report.md` | Báo cáo ~30 trang: lý thuyết, phương pháp, kết quả, phân tích |

---

## Số liệu chính (bản v2, dữ liệu UNSW-NB15 THẬT, 125 runs)

Dữ liệu: 4 file UNSW-NB15_1..4.csv, 2.540.047 dòng → 2.059.415 dòng sau khi bỏ 480.632 dòng trùng lặp.
Tỷ lệ tấn công 4,8% (mất cân bằng mạnh: Normal 1.959.772, Worms chỉ 171). Train 70% theo thời gian = 1.441.594 dòng (điểm cắt dời tới giây kế tiếp để train và test không chung mốc thời gian).
Kết quả: `results/`. Kết quả cũ trên dữ liệu synthetic: `results_synthetic/`.

| Sai số tương đối (ε = 1.0 mỗi truy vấn, tổng 4ε) | Laplace | Gaussian (analytic, δ=1e-5) | Adaptive Laplace v2 | Baseline |
|--------|--------|--------|--------|--------|
| Q1 count theo loại | 0.07% | 0.39% | 0.07% (= Laplace) | 0% |
| Q2 severity trung bình | 0.45% | 0.80% | 0.45% (= Laplace) | 0% |
| Q3 tổng bytes | 6.49% | 26.54% | 26.85% | 0% |
| Q4 tỷ lệ tấn công | < 0.01% | 0.01% | < 0.01% | 0% |

Cần đọc kỹ trước khi viết báo cáo:
- **SC3 FAIL**: δ = 1e-5 lớn hơn 1/n_train = 6,9e-7. Với dữ liệu thật nên dùng δ nhỏ hơn (ví dụ 1e-7).
- **Độ ổn định quyết định = 1.000 không có ý nghĩa**: ngưỡng 0,40 được đặt cho dữ liệu synthetic (tỷ lệ 44%), còn dữ liệu thật chỉ có 3,4% nên mọi run đều ra NORMAL (hạn chế L8).
- **Adaptive Laplace kém hơn Laplace ở Q3 và sai số đứng yên quanh 30% khi ε lớn**: clip ở quantile 95% cắt mất phần đuôi dài của sbytes (sai lệch do clip), lỗi này không giảm khi tăng ε.

---

## Cấu trúc thư mục

```
DT098/
├── src/
│   ├── run_pipeline.py    ← Entry point (chạy cái này)
│   ├── eda.py             ← EDA & threat model
│   ├── dataset.py         ← Sinh dữ liệu UNSW-NB15 synthetic
│   ├── mechanisms.py      ← Laplace / Gaussian / Adaptive Laplace
│   ├── sensitivity.py     ← Sensitivity definitions (COUNT/SUM/MEAN)
│   ├── budget.py          ← Privacy budget ledger
│   ├── queries.py         ← 4 DP queries (Q1–Q4)
│   ├── experiments.py     ← Ma trận 125 runs
│   ├── evaluation.py      ← Tính metrics + tables
│   └── plots.py           ← 5 biểu đồ
├── tests/
│   ├── test_mechanisms.py ← unit tests (math, analytic Gaussian, adaptive, attack resistance)
│   ├── test_queries.py    ← tests (queries, budget, dataset, hồi quy lỗi v2, loader dữ liệu thật)
│   └── conftest.py
├── configs/
│   └── experiment_config.yaml   ← Tham số thực nghiệm (locked)
├── data/
│   ├── manifest.json            ← SHA-256 checksum + provenance
│   └── processed/               ← CSV + Parquet (auto-generated)
├── results/
│   ├── raw/                     ← 125 JSON artifacts
│   └── summary/                 ← 11 CSV + 9 PNG
├── privacylens-main/            ← DP engine gốc (MIT licence, reference)
├── report/DT098_Report.md       ← Báo cáo hoàn chỉnh
├── requirements.txt
└── README.md
```

---

## Chạy từng bước riêng lẻ

```bash
# Bước 1: EDA & Threat Model (nên chạy đầu tiên)
python src/eda.py

# Bước 2: Chạy 125 thực nghiệm
python src/experiments.py

# Bước 3: Tính metrics & tạo tables
python src/evaluation.py

# Bước 4: Tạo biểu đồ
python src/plots.py

# Bước 5: Chạy tests (53 tests)
pytest tests/ -v
```

---

## Dataset

| | |
|---|---|
| **Tên** | UNSW-NB15: mặc định là bản synthetic để chạy thử; dùng `--real-data` cho dữ liệu thật |
| **Dòng × Cột** | 50,000 × 11 |
| **Nguồn gốc** | https://research.unsw.edu.au/projects/unsw-nb15-dataset |
| **Giấy phép** | Non-commercial academic research (UNSW Sydney) |
| **Seed** | 42 (cố định, tái lập hoàn toàn) |
| **Phân chia** | Temporal split 70/30 – không có data leakage |
| **Checksum** | Xem `data/manifest.json` |

**11 cột:** `Stime`, `proto`, `service`, `dur`, `sbytes`, `dbytes`, `sbytes_clipped`, `severity_score`, `attack_cat`, `Label`, `hour_of_day`

---

## Nguồn gốc code

Core DP engine ported & adapted từ **PrivacyLens** (MIT licence):
- `mechanisms.py` ← `privacylens-main/.../dp_engine/mechanisms.py`
- `sensitivity.py` ← `privacylens-main/.../dp_engine/sensitivity.py`
- `budget.py` ← `privacylens-main/.../budget/ledger.py`

**Thay đổi so với PrivacyLens:** bỏ FastAPI/PostgreSQL/Redis; thêm Adaptive Laplace variant; đổi domain từ employee HR → security alert log.

---

## Ràng buộc đạo đức

- Chỉ dùng dữ liệu synthetic (không có PII thật)
- Không quét mạng hoặc tấn công hệ thống thật
- Không có secret hay credentials trong repository
