"""
queries.py – DP aggregate queries on security alert logs
Adapted from PrivacyLens dp_engine/pipeline.py _process_row() (MIT licence).

Queries defined:
  Q1  alert_count_by_category  – COUNT per attack_cat   (sensitivity=1)
  Q2  avg_severity_by_category – AVG = noisy SUM / noisy COUNT  (mỗi phần ε/2)
  Q3  total_bytes_by_category  – SUM sbytes_clipped     (sensitivity=clip_bound)
  Q4  attack_ratio             – noisy COUNT(attack) / noisy COUNT(*) (mỗi phần ε/2)

[SỬA v2] Ngữ nghĩa ngân sách: mỗi truy vấn tiêu đúng ε (các nhóm attack_cat rời nhau
nên dùng parallel composition trong một truy vấn); 4 truy vấn → tổng 4ε (sequential).
Miền nhóm (10 loại attack_cat) là công khai, không lấy từ dữ liệu.

Each query supports three mechanisms: laplace | gaussian | adaptive_laplace.
Baseline (no noise) is mechanism="none".

Suppression [SỬA v2]: chỉ áp dụng như HẬU XỬ LÝ trên số đếm đã thêm nhiễu
(noisy_count < min_group_size → None). Hậu xử lý không tốn thêm ngân sách.
Bản giữa kỳ trừ cứng EPSILON_TEST=0.5 khỏi ε, làm ε ≤ 0.5 thành 1e-6.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

from mechanisms import (
    laplace_mechanism,
    gaussian_mechanism,
    adaptive_laplace_mechanism,
    NoiseMetadata,
)
from sensitivity import (
    count_sensitivity,
    sum_sensitivity,
    ColumnBounds,
    SECURITY_BOUNDS,
)
from budget import PrivacyBudgetLedger

# Miền nhóm công khai (danh sách loại tấn công của UNSW-NB15)
CATEGORIES = ["Analysis", "Backdoors", "DoS", "Exploits", "Fuzzers", "Generic",
              "Normal", "Reconnaissance", "Shellcode", "Worms"]


@dataclass
class QueryResult:
    query_name: str
    mechanism:  str
    epsilon:    float
    delta:      float
    groups:     Dict[str, Optional[float]]   # category → noisy value (None if suppressed)
    noise_meta: Dict[str, Optional[NoiseMetadata]]
    true_values: Dict[str, float]            # ground truth (kept for evaluation only)
    suppressed_groups: List[str]
    ci_95:      Dict[str, Optional[tuple]]   # (lo, hi) from noise_meta


@dataclass
class RunResult:
    """All four queries for one (mechanism, epsilon, seed) combination."""
    run_id:     str = field(default_factory=lambda: str(uuid.uuid4())[:8])
    mechanism:  str = ""
    epsilon:    float = 0.0
    delta:      float = 0.0
    seed:       int = 42
    n_samples:  int = 0
    runtime_s:  float = 0.0
    memory_mb:  float = -1.0
    status:     str = "pending"
    error:      str = ""
    queries:    Dict[str, QueryResult] = field(default_factory=dict)
    budget_snapshot: Dict = field(default_factory=dict)


# ─────────────────────────────────────────────────────────────────────────────
# Internal helpers
# ─────────────────────────────────────────────────────────────────────────────

def _ci(value: float, meta: NoiseMetadata) -> tuple:
    return (value - meta.ci_half_width_95, value + meta.ci_half_width_95)


def _run_laplace(true_val: float, sens: float, eps_q: float,
                 rng: np.random.Generator) -> tuple[float, NoiseMetadata]:
    return laplace_mechanism(true_val, sens, eps_q, rng)


def _run_gaussian(true_val: float, sens: float, eps_q: float, delta: float,
                  rng: np.random.Generator) -> tuple[float, NoiseMetadata]:
    return gaussian_mechanism(true_val, sens, eps_q, delta, rng)


def _noisy(mechanism: str, true_val: float, sens: float, eps: float, delta: float,
           rng: np.random.Generator) -> tuple[float, Optional[NoiseMetadata]]:
    """Thêm nhiễu theo cơ chế. adaptive_laplace dùng Laplace cho COUNT/AVG/RATIO."""
    if mechanism == "none":
        return float(true_val), None
    if mechanism in ("laplace", "adaptive_laplace"):
        return _run_laplace(float(true_val), sens, eps, rng)
    if mechanism == "gaussian":
        return _run_gaussian(float(true_val), sens, eps, delta, rng)
    raise ValueError(f"Unknown mechanism: {mechanism}")


# ─────────────────────────────────────────────────────────────────────────────
# Q1 – alert_count_by_category
# ─────────────────────────────────────────────────────────────────────────────

def q1_alert_count(
    df: pd.DataFrame,
    mechanism: str,
    epsilon: float,
    delta: float,
    rng: np.random.Generator,
    min_group_size: int = 5,
) -> QueryResult:
    """
    COUNT of alerts per attack_cat. Sensitivity = 1. Tiêu ε (parallel composition).
    """
    sens = count_sensitivity()
    counts = df["attack_cat"].value_counts()
    true_counts = {c: float(counts.get(c, 0)) for c in CATEGORIES}
    groups, noise_meta, suppressed, ci_95 = {}, {}, [], {}

    for cat in CATEGORIES:
        noisy, meta = _noisy(mechanism, true_counts[cat], sens, epsilon, delta, rng)
        noisy = max(0.0, noisy)  # hậu xử lý: số đếm không âm
        if meta is not None and noisy < min_group_size:   # hậu xử lý, không tốn ε
            groups[cat] = None; noise_meta[cat] = None; ci_95[cat] = None
            suppressed.append(cat)
            continue
        groups[cat] = noisy
        noise_meta[cat] = meta
        ci_95[cat] = _ci(noisy, meta) if meta else None

    return QueryResult(
        query_name="alert_count_by_category",
        mechanism=mechanism, epsilon=epsilon, delta=delta,
        groups=groups, noise_meta=noise_meta,
        true_values=true_counts,
        suppressed_groups=suppressed, ci_95=ci_95,
    )


# ─────────────────────────────────────────────────────────────────────────────
# Q2 – avg_severity_by_category
# ─────────────────────────────────────────────────────────────────────────────

def q2_avg_severity(
    df: pd.DataFrame,
    mechanism: str,
    epsilon: float,
    delta: float,
    rng: np.random.Generator,
    min_group_size: int = 5,
) -> QueryResult:
    """
    MEAN severity_score per attack_cat = noisy SUM / noisy COUNT.

    [SỬA v2] Bản giữa kỳ dùng độ nhạy (max−min)/n với n là số bản ghi THẬT của nhóm.
    n là dữ liệu riêng tư, nên thang nhiễu tự nó làm lộ thông tin. Bản v2 chia ngân sách:
      SUM(severity) với severity ∈ [0,1]: độ nhạy 1, dùng ε/2 (và δ/2 nếu Gaussian)
      COUNT:                              độ nhạy 1, dùng ε/2 (và δ/2)
    rồi lấy thương (hậu xử lý). Tổng: ε, δ.
    """
    bounds = SECURITY_BOUNDS["severity_score"]  # [0, 1]
    sum_sens = sum_sensitivity(bounds)           # = 1.0
    eps_half, delta_half = epsilon / 2.0, delta / 2.0

    sev = df["severity_score"].clip(bounds.configured_min, bounds.configured_max)
    sums = sev.groupby(df["attack_cat"]).sum()
    counts = df["attack_cat"].value_counts()
    true_vals = {c: float(sums.get(c, 0.0) / counts[c]) for c in CATEGORIES if counts.get(c, 0) > 0}

    groups, noise_meta, suppressed, ci_95 = {}, {}, [], {}
    for cat in sorted(true_vals):
        if mechanism == "none":
            groups[cat] = true_vals[cat]; noise_meta[cat] = None; ci_95[cat] = None
            continue
        noisy_sum, meta_s = _noisy(mechanism, float(sums.get(cat, 0.0)), sum_sens, eps_half, delta_half, rng)
        noisy_cnt, _meta_c = _noisy(mechanism, float(counts.get(cat, 0)), 1.0, eps_half, delta_half, rng)
        if noisy_cnt < min_group_size:           # hậu xử lý
            groups[cat] = None; noise_meta[cat] = None; ci_95[cat] = None
            suppressed.append(cat)
            continue
        noisy = float(np.clip(noisy_sum / noisy_cnt, 0.0, 1.0))
        groups[cat] = noisy
        noise_meta[cat] = meta_s
        # CI xấp xỉ cho tỷ số: nửa-độ-rộng của tổng chia số đếm nhiễu
        hw = meta_s.ci_half_width_95 / noisy_cnt
        ci_95[cat] = (noisy - hw, noisy + hw)

    return QueryResult(
        query_name="avg_severity_by_category",
        mechanism=mechanism, epsilon=epsilon, delta=delta,
        groups=groups, noise_meta=noise_meta,
        true_values=true_vals,
        suppressed_groups=suppressed, ci_95=ci_95,
    )


# ─────────────────────────────────────────────────────────────────────────────
# Q3 – total_bytes_by_category
# ─────────────────────────────────────────────────────────────────────────────

def q3_total_bytes(
    df: pd.DataFrame,
    mechanism: str,
    epsilon: float,
    delta: float,
    rng: np.random.Generator,
    min_group_size: int = 5,
) -> QueryResult:
    """
    SUM sbytes_clipped per attack_cat. Sensitivity = upper bound = 100,000.
    adaptive_laplace: ngưỡng clip ước lượng bằng DP quantile (xem mechanisms.py).
    """
    bounds = SECURITY_BOUNDS["sbytes"]
    sens = sum_sensitivity(bounds)   # = 100,000
    vals_all = df["sbytes"].clip(bounds.configured_min, bounds.configured_max).astype(float)
    sums = vals_all.groupby(df["attack_cat"]).sum()
    true_vals = {c: float(sums.get(c, 0.0)) for c in CATEGORIES}

    groups, noise_meta, suppressed, ci_95 = {}, {}, [], {}
    for cat in CATEGORIES:
        if mechanism == "adaptive_laplace":
            vals = vals_all[df["attack_cat"] == cat].to_numpy()
            noisy, meta = adaptive_laplace_mechanism(
                values=vals, epsilon=epsilon, clip_quantile=0.95, rng=rng,
                lower=bounds.configured_min, upper=bounds.configured_max,
            )
        else:
            noisy, meta = _noisy(mechanism, true_vals[cat], sens, epsilon, delta, rng)
        noisy = max(0.0, noisy)
        groups[cat] = noisy
        noise_meta[cat] = meta
        ci_95[cat] = _ci(noisy, meta) if meta else None

    return QueryResult(
        query_name="total_bytes_by_category",
        mechanism=mechanism, epsilon=epsilon, delta=delta,
        groups=groups, noise_meta=noise_meta,
        true_values=true_vals,
        suppressed_groups=suppressed, ci_95=ci_95,
    )


# ─────────────────────────────────────────────────────────────────────────────
# Q4 – attack_ratio  (OUR CONTRIBUTION: not in PrivacyLens)
# ─────────────────────────────────────────────────────────────────────────────

def q4_attack_ratio(
    df: pd.DataFrame,
    mechanism: str,
    epsilon: float,
    delta: float,
    rng: np.random.Generator,
) -> QueryResult:
    """
    PROPORTION of connections classified as attack = noisy COUNT(attack) / noisy COUNT(*).

    [SỬA v2] Bản giữa kỳ chia cho n thật (riêng tư) và nhánh adaptive không bao giờ
    được chạy. Bản v2 thêm nhiễu cho cả tử và mẫu, mỗi phần ε/2 (δ/2).
    Decision threshold: ratio > ALERT_THRESHOLD → ALERT (pre-registered in config).
    """
    n = len(df)
    true_count = float(df["Label"].sum())
    true_ratio = true_count / n

    if mechanism == "none":
        noisy_ratio, meta = true_ratio, None
    else:
        eps_half, delta_half = epsilon / 2.0, delta / 2.0
        noisy_att, meta = _noisy(mechanism, true_count, count_sensitivity(), eps_half, delta_half, rng)
        noisy_all, _ = _noisy(mechanism, float(n), count_sensitivity(), eps_half, delta_half, rng)
        noisy_ratio = max(noisy_att, 0.0) / max(noisy_all, 1.0)
        meta = NoiseMetadata(
            mechanism=meta.mechanism, noise_scale=meta.noise_scale,
            sensitivity=meta.sensitivity,
            ci_half_width_68=meta.ci_half_width_68 / max(noisy_all, 1.0),
            ci_half_width_95=meta.ci_half_width_95 / max(noisy_all, 1.0),
            signal_to_noise_ratio=meta.signal_to_noise_ratio,
            noise_dominates=meta.noise_dominates,
        )

    noisy_ratio = float(np.clip(noisy_ratio, 0.0, 1.0))

    return QueryResult(
        query_name="attack_ratio",
        mechanism=mechanism, epsilon=epsilon, delta=delta,
        groups={"attack_ratio": noisy_ratio},
        noise_meta={"attack_ratio": meta},
        true_values={"attack_ratio": true_ratio},
        suppressed_groups=[],
        ci_95={"attack_ratio": _ci(noisy_ratio, meta) if meta else None},
    )


# ─────────────────────────────────────────────────────────────────────────────
# Run all queries
# ─────────────────────────────────────────────────────────────────────────────

SUPPORTED_MECHANISMS = ["none", "laplace", "gaussian", "adaptive_laplace"]


def run_all_queries(
    df: pd.DataFrame,
    mechanism: str,
    epsilon: float,
    delta: float,
    rng: np.random.Generator,
    ledger: Optional[PrivacyBudgetLedger] = None,
    dataset_id: str = "alerts",
    min_group_size: int = 5,
) -> Dict[str, QueryResult]:
    """
    Execute all four DP queries. Tracks budget via ledger if provided.
    Matches PrivacyLens pipeline pattern: reserve → execute → commit/rollback.
    """
    results = {}
    for i, (name, fn) in enumerate([
        ("q1_count",    lambda: q1_alert_count(df, mechanism, epsilon, delta, rng, min_group_size)),
        ("q2_severity", lambda: q2_avg_severity(df, mechanism, epsilon, delta, rng, min_group_size)),
        ("q3_bytes",    lambda: q3_total_bytes(df, mechanism, epsilon, delta, rng, min_group_size)),
        ("q4_ratio",    lambda: q4_attack_ratio(df, mechanism, epsilon, delta, rng)),
    ]):
        qid = f"{name}_{mechanism}_eps{epsilon:.3f}"
        if ledger and mechanism != "none":
            try:
                ledger.reserve(dataset_id, qid, epsilon, delta, mechanism)
            except Exception:
                results[name] = None
                continue
        try:
            results[name] = fn()
            if ledger and mechanism != "none":
                ledger.commit(qid)
        except Exception as e:
            if ledger and mechanism != "none":
                ledger.rollback(qid)
            raise

    return results
