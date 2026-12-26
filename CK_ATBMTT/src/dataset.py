"""
dataset.py – Synthetic UNSW-NB15 security alert dataset generator
Inspired by PrivacyLens data/generate_demo.py (MIT licence).

Source: privacylens-main/data/generate_demo.py
Changes: domain changed from employees to security alerts (attack categories,
         severity, bytes, timestamp); schema aligned with UNSW-NB15 paper.

Dataset metadata
----------------
Name:         UNSW-NB15 (synthetic replica)
Original URL: https://research.unsw.edu.au/projects/unsw-nb15-dataset
Licence:      Non-commercial academic research (UNSW Sydney)
Citation:     Moustafa & Slay (2015), MilCIS 2015
Version:      2015-v1 (synthetic, seed=42)
Generated:    2026-10-16
Note:         This module generates a SYNTHETIC dataset that mirrors the
              class distribution and feature statistics of UNSW-NB15.
              When the real Parquet files are available, drop them into
              data/raw/ and set USE_SYNTHETIC=False in experiment_config.yaml.
"""
from __future__ import annotations

import hashlib
import json
import pathlib
import time
import numpy as np
import pandas as pd

# ── Attack category distribution (from UNSW-NB15 paper Table 2) ──────────────
CATEGORIES = ["Normal", "Generic", "Exploits", "Fuzzers", "DoS",
               "Reconnaissance", "Analysis", "Backdoors", "Shellcode", "Worms"]
CATEGORY_PROBS = [0.5600, 0.1800, 0.1100, 0.0600, 0.0400,
                   0.0200, 0.0100, 0.0100, 0.0050, 0.0050]

# Severity baselines per category (our design; not in UNSW-NB15 original)
_SEVERITY = {"Normal": 0.08, "Generic": 0.55, "Exploits": 0.80,
             "Fuzzers": 0.40, "DoS": 0.90, "Reconnaissance": 0.45,
             "Analysis": 0.50, "Backdoors": 0.85, "Shellcode": 0.95,
             "Worms": 0.92}

PROTOCOLS = ["tcp", "udp", "icmp"]
PROTO_PROBS = [0.60, 0.30, 0.10]
SERVICES = ["http", "ftp", "-", "smtp", "ssh", "dns"]
SERVICE_PROBS = [0.30, 0.10, 0.30, 0.10, 0.10, 0.10]


def generate(n: int = 50_000, seed: int = 42) -> pd.DataFrame:
    """
    Generate n synthetic security alert records.

    Fixed seed=42 ensures bit-for-bit reproducibility across runs.
    This mirrors the design in PrivacyLens generate_demo.py.

    Returns a DataFrame with columns:
      Stime, proto, service, dur, sbytes, dbytes,
      sbytes_clipped, severity_score, attack_cat, Label, hour_of_day
    """
    rng = np.random.default_rng(seed)

    attack_cat = rng.choice(CATEGORIES, size=n, p=CATEGORY_PROBS)
    label = (attack_cat != "Normal").astype(np.int8)

    # Timestamps: 30-day window starting 2015-01-01
    base = 1_420_000_000
    stime = np.sort(rng.integers(base, base + 30 * 86400, n))

    proto   = rng.choice(PROTOCOLS, size=n, p=PROTO_PROBS)
    service = rng.choice(SERVICES, size=n, p=SERVICE_PROBS)
    dur     = np.clip(rng.exponential(0.1, n), 0, 100.0).round(4)
    sbytes  = rng.integers(50, 50_001, n)
    dbytes  = rng.integers(0,  100_001, n)

    # Severity: category baseline + small Gaussian jitter
    sev_base = np.array([_SEVERITY[c] for c in attack_cat])
    severity = np.clip(sev_base + rng.normal(0, 0.05, n), 0.0, 1.0).round(4)

    df = pd.DataFrame({
        "Stime":          stime.astype(np.int64),
        "proto":          proto,
        "service":        service,
        "dur":            dur,
        "sbytes":         sbytes.astype(np.int32),
        "dbytes":         dbytes.astype(np.int32),
        "sbytes_clipped": np.clip(sbytes, 0, 100_000).astype(np.int32),
        "severity_score": severity,
        "attack_cat":     attack_cat,
        "Label":          label,
    })
    df["hour_of_day"] = (df["Stime"] % 86400) // 3600

    return df


def save_parquet(df: pd.DataFrame, path: str = "data/processed/alerts.parquet") -> str:
    """Save DataFrame to Parquet and return SHA-256 checksum."""
    p = pathlib.Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(p, index=False, engine="pyarrow")
    return _sha256(p)


def _sha256(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def write_manifest(
    df: pd.DataFrame,
    parquet_path: str,
    checksum: str,
    is_synthetic: bool,
    out: str = "data/manifest.json",
    extra: dict | None = None,
) -> None:
    """Write dataset manifest – records provenance, licence, checksum."""
    manifest = {
        "dataset":        "UNSW-NB15",
        "is_synthetic":   is_synthetic,
        "source_url":     "https://research.unsw.edu.au/projects/unsw-nb15-dataset",
        "licence":        "Non-commercial academic research (UNSW Sydney)",
        "citation":       "Moustafa & Slay (2015), MilCIS 2015",
        "version":        "2015-v1",
        "generated":      time.strftime("%Y-%m-%d"),
        "generator_seed": 42 if is_synthetic else None,
        "n_rows":         len(df),
        "columns":        df.columns.tolist(),
        "parquet_path":   parquet_path,
        "sha256":         checksum,
        "terms":          "Dataset is used solely for non-commercial academic research. "
                          + ("Synthetic data generated with fixed seed=42." if is_synthetic
                             else "Real UNSW-NB15 data; cite Moustafa & Slay (2015)."),
        "source_details": extra or {},
        "quality": {
            "n_duplicates_dropped": int((extra or {}).get("rows_raw", len(df)) - (extra or {}).get("rows_after_dedup", len(df))),
            "missing_pct":          float(df.isnull().mean().mean()),
            "label_balance":        df["Label"].value_counts(normalize=True).to_dict(),
            "category_dist":        df["attack_cat"].value_counts().to_dict(),
        },
    }
    pathlib.Path(out).parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w") as f:
        json.dump(manifest, f, indent=2, default=str)


def temporal_split(
    df: pd.DataFrame,
    train_ratio: float = 0.70,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """
    Split by time (Stime) to prevent train-test leakage.
    First train_ratio rows (earliest) → train; rest → test.
    Verifies no timestamp overlap at the boundary.
    """
    df_s = df.sort_values("Stime", kind="stable").reset_index(drop=True)
    cut = int(len(df_s) * train_ratio)
    # [SỬA v2] Dữ liệu thật có nhiều bản ghi cùng một giây. Dời điểm cắt tới giây kế tiếp
    # để train và test không chung mốc thời gian nào (bản giữa kỳ cho phép trùng ở biên).
    if 0 < cut < len(df_s):
        boundary = df_s["Stime"].iloc[cut - 1]
        cut = int(df_s["Stime"].searchsorted(boundary, side="right"))
    train = df_s.iloc[:cut].copy()
    test  = df_s.iloc[cut:].copy()

    train_max = train["Stime"].max()
    test_min  = test["Stime"].min()
    assert train_max < test_min, (
        f"Temporal leakage: train_max={train_max} > test_min={test_min}"
    )
    return train, test


def data_quality_report(df: pd.DataFrame) -> dict:
    """Return EDA statistics before any DP processing."""
    return {
        "n_rows":             len(df),
        "n_cols":             df.shape[1],
        "missing_pct":        df.isnull().mean().to_dict(),
        "label_balance":      df["Label"].value_counts(normalize=True).to_dict(),
        "category_counts":    df["attack_cat"].value_counts().to_dict(),
        "rare_categories":    df["attack_cat"].value_counts()[
                                  df["attack_cat"].value_counts() / len(df) < 0.01
                              ].index.tolist(),
        "severity_stats":     df["severity_score"].describe().to_dict(),
        "sbytes_stats":       df["sbytes"].describe().to_dict(),
        "imbalance_ratio":    float(
            df["Label"].value_counts().max() / df["Label"].value_counts().min()
        ),
    }


# ─────────────────────────────────────────────────────────────────────────────
# [THÊM v2] Nạp dữ liệu UNSW-NB15 THẬT
# ─────────────────────────────────────────────────────────────────────────────
# Tải 4 file UNSW-NB15_1.csv … UNSW-NB15_4.csv (bản đầy đủ, KHÔNG có dòng tiêu đề)
# từ https://research.unsw.edu.au/projects/unsw-nb15-dataset, đặt vào data/raw/unsw/
# rồi chạy:  python src/run_pipeline.py --real-data data/raw/unsw
# Tên 49 cột theo file NUSW-NB15_features.csv đi kèm dataset.
UNSW_COLUMNS = [
    "srcip", "sport", "dstip", "dsport", "proto", "state", "dur", "sbytes", "dbytes",
    "sttl", "dttl", "sloss", "dloss", "service", "Sload", "Dload", "Spkts", "Dpkts",
    "swin", "dwin", "stcpb", "dtcpb", "smeansz", "dmeansz", "trans_depth",
    "res_bdy_len", "Sjit", "Djit", "Stime", "Ltime", "Sintpkt", "Dintpkt", "tcprtt",
    "synack", "ackdat", "is_sm_ips_ports", "ct_state_ttl", "ct_flw_http_mthd",
    "is_ftp_login", "ct_ftp_cmd", "ct_srv_src", "ct_srv_dst", "ct_dst_ltm",
    "ct_src_ltm", "ct_src_dport_ltm", "ct_dst_sport_ltm", "ct_dst_src_ltm",
    "attack_cat", "Label",
]
_CAT_NORMALISE = {"backdoor": "Backdoors", "backdoors": "Backdoors", "": "Normal",
                  "normal": "Normal", "dos": "DoS", "reconnaissance": "Reconnaissance",
                  "fuzzers": "Fuzzers", "exploits": "Exploits", "generic": "Generic",
                  "analysis": "Analysis", "shellcode": "Shellcode", "worms": "Worms"}


def load_real_unsw(data_dir: str) -> tuple[pd.DataFrame, dict]:
    """Đọc UNSW-NB15_*.csv, chuẩn hoá về schema của project, khử trùng lặp.

    severity_score KHÔNG có trong dataset gốc: được gán theo bảng chính sách _SEVERITY
    của từng loại tấn công (giả định của nhóm, phải nêu trong báo cáo).
    """
    files = sorted(pathlib.Path(data_dir).glob("UNSW-NB15_[0-9].csv"))
    if not files:
        raise FileNotFoundError(f"Không thấy UNSW-NB15_1..4.csv trong {data_dir}")
    frames, file_info = [], []
    for f in files:
        d = pd.read_csv(f, header=None, names=UNSW_COLUMNS, low_memory=False, encoding="latin-1")
        file_info.append({"file": f.name, "sha256": _sha256(f), "rows": int(len(d))})
        frames.append(d)
    raw = pd.concat(frames, ignore_index=True)
    n_raw = len(raw)
    raw = raw.drop_duplicates()
    n_dedup = len(raw)

    cat = raw["attack_cat"].fillna("").astype(str).str.strip().str.lower().map(_CAT_NORMALISE)
    df = pd.DataFrame({
        "Stime":   pd.to_numeric(raw["Stime"], errors="coerce"),
        "proto":   raw["proto"].astype(str),
        "service": raw["service"].astype(str),
        "dur":     pd.to_numeric(raw["dur"], errors="coerce").clip(0, 100.0),
        "sbytes":  pd.to_numeric(raw["sbytes"], errors="coerce"),
        "dbytes":  pd.to_numeric(raw["dbytes"], errors="coerce"),
        "attack_cat": cat,
        "Label":   pd.to_numeric(raw["Label"], errors="coerce"),
    }).dropna()
    df["sbytes_clipped"] = df["sbytes"].clip(0, 100_000).astype(np.int64)
    df["severity_score"] = df["attack_cat"].map(_SEVERITY).astype(float)
    df["Stime"] = df["Stime"].astype(np.int64)
    df["Label"] = df["Label"].astype(np.int8)
    df["hour_of_day"] = (df["Stime"] % 86400) // 3600
    df = df.sort_values("Stime", kind="stable").reset_index(drop=True)
    info = {"input_files": file_info, "rows_raw": int(n_raw),
            "rows_after_dedup": int(n_dedup), "rows_after_cleaning": int(len(df)),
            "unknown_categories_dropped": int(cat.isna().sum())}
    return df, info


def load_dataset(real_data_dir: str | None = None, n: int = 50_000, seed: int = 42):
    """Trả (df, is_synthetic, info). Có real_data_dir → dữ liệu thật; không → synthetic."""
    if real_data_dir:
        df, info = load_real_unsw(real_data_dir)
        return df, False, info
    return generate(n=n, seed=seed), True, {}
