"""
queries.py – DP aggregate queries on security alert logs
Adapted from PrivacyLens dp_engine/pipeline.py _process_row() (MIT licence).

Queries defined:
  Q1  alert_count_by_category  – COUNT per attack_cat   (sensitivity=1)
  Q2  avg_severity_by_category – AVG severity_score     (sensitivity=(max-min)/n)
  Q3  total_bytes_by_category  – SUM sbytes_clipped     (sensitivity=clip_bound)
  Q4  attack_ratio             – PROPORTION attacks/all (sensitivity=1/n)

Each query supports three mechanisms: laplace | gaussian | adaptive_laplace.
Baseline (no noise) is mechanism="none".

Suppression: groups below min_group_size are returned as None (never 0),
matching PrivacyLens suppression contract.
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
    should_suppress,
    NoiseMetadata,
)
from sensitivity import (
    count_sensitivity,
    sum_sensitivity,
    avg_sensitivity,
    proportion_sensitivity,
    ColumnBounds,
    SECURITY_BOUNDS,
)
from budget import PrivacyBudgetLedger

EPSILON_TEST = 0.5   # Reserved for suppression threshold (from PrivacyLens)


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
    COUNT of alerts per attack_cat.
    Sensitivity = 1 (adding/removing 1 record changes count by 1).
    Adapted from PrivacyLens count_sensitivity() + _process_row().
    """
    sens = count_sensitivity()   # = 1.0
    eps_q = max(epsilon - EPSILON_TEST, 1e-6)

    true_counts = df["attack_cat"].value_counts().to_dict()
    groups, noise_meta, suppressed, ci_95 = {}, {}, [], {}

    for cat, true_val in sorted(true_counts.items()):
        # Suppression check (ported from PrivacyLens should_suppress)
        if should_suppress(int(true_val), min_group_size, rng, EPSILON_TEST):
            groups[cat] = None
            noise_meta[cat] = None
            ci_95[cat] = None
            suppressed.append(cat)
            continue

        if mechanism == "none":
            noisy, meta = true_val, None
        elif mechanism in ("laplace", "adaptive_laplace"):
            # adaptive_laplace falls back to Laplace for COUNT
            # (adaptive clipping only meaningful for SUM with raw values)
            noisy, meta = _run_laplace(float(true_val), sens, eps_q, rng)
        elif mechanism == "gaussian":
            noisy, meta = _run_gaussian(float(true_val), sens, eps_q, delta, rng)
        else:
            raise ValueError(f"Unknown mechanism: {mechanism}")

        noisy = max(0.0, noisy)  # counts can't be negative
        groups[cat] = noisy
        noise_meta[cat] = meta
        ci_95[cat] = _ci(noisy, meta) if meta else None

    return QueryResult(
        query_name="alert_count_by_category",
        mechanism=mechanism, epsilon=epsilon, delta=delta,
        groups=groups, noise_meta=noise_meta,
        true_values={k: float(v) for k, v in true_counts.items()},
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
    MEAN severity_score per attack_cat.
    Sensitivity = (max - min) / n  (from PrivacyLens avg_sensitivity).
    """
    bounds = SECURITY_BOUNDS["severity_score"]  # [0, 1]
    eps_q = max(epsilon - EPSILON_TEST, 1e-6)

    grouped = df.groupby("attack_cat")["severity_score"]
    true_vals = grouped.mean().to_dict()
    group_sizes = df["attack_cat"].value_counts().to_dict()

    groups, noise_meta, suppressed, ci_95 = {}, {}, [], {}

    for cat, true_val in sorted(true_vals.items()):
        n = group_sizes.get(cat, 1)
        if should_suppress(n, min_group_size, rng, EPSILON_TEST):
            groups[cat] = None; noise_meta[cat] = None
            ci_95[cat] = None; suppressed.append(cat)
            continue

        sens = avg_sensitivity(bounds, n)
        if mechanism == "none":
            noisy, meta = true_val, None
        elif mechanism in ("laplace", "adaptive_laplace"):
            noisy, meta = _run_laplace(float(true_val), sens, eps_q, rng)
        elif mechanism == "gaussian":
            noisy, meta = _run_gaussian(float(true_val), sens, eps_q, delta, rng)
        else:
            raise ValueError(f"Unknown mechanism: {mechanism}")

        noisy = float(np.clip(noisy, 0.0, 1.0))  # severity in [0,1]
        groups[cat] = noisy
        noise_meta[cat] = meta
        ci_95[cat] = _ci(noisy, meta) if meta else None

    return QueryResult(
        query_name="avg_severity_by_category",
        mechanism=mechanism, epsilon=epsilon, delta=delta,
        groups=groups, noise_meta=noise_meta,
        true_values={k: float(v) for k, v in true_vals.items()},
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
    SUM sbytes_clipped per attack_cat.
    Sensitivity = clip_bound = 100,000 (from PrivacyLens sum_sensitivity).
    Adaptive Laplace variant uses DP quantile for automatic sensitivity.
    """
    bounds = SECURITY_BOUNDS["sbytes"]
    eps_q = max(epsilon - EPSILON_TEST, 1e-6)
    sens = sum_sensitivity(bounds)   # = 100,000

    grouped = df.groupby("attack_cat")["sbytes_clipped"]
    true_vals = grouped.sum().to_dict()
    group_sizes = df["attack_cat"].value_counts().to_dict()
    raw_groups = {cat: df[df["attack_cat"] == cat]["sbytes_clipped"].values
                  for cat in true_vals}

    groups, noise_meta, suppressed, ci_95 = {}, {}, [], {}

    for cat, true_val in sorted(true_vals.items()):
        n = group_sizes.get(cat, 1)
        if should_suppress(n, min_group_size, rng, EPSILON_TEST):
            groups[cat] = None; noise_meta[cat] = None
            ci_95[cat] = None; suppressed.append(cat)
            continue

        if mechanism == "none":
            noisy, meta = true_val, None
        elif mechanism == "laplace":
            noisy, meta = _run_laplace(float(true_val), sens, eps_q, rng)
        elif mechanism == "gaussian":
            noisy, meta = _run_gaussian(float(true_val), sens, eps_q, delta, rng)
        elif mechanism == "adaptive_laplace":
            # OUR CONTRIBUTION: use the adaptive variant
            vals = raw_groups[cat].astype(float)
            noisy, meta = adaptive_laplace_mechanism(
                values=vals, epsilon=epsilon,
                clip_quantile=0.95, rng=rng,
            )
        else:
            raise ValueError(f"Unknown mechanism: {mechanism}")

        noisy = max(0.0, noisy)
        groups[cat] = noisy
        noise_meta[cat] = meta
        ci_95[cat] = _ci(noisy, meta) if meta else None

    return QueryResult(
        query_name="total_bytes_by_category",
        mechanism=mechanism, epsilon=epsilon, delta=delta,
        groups=groups, noise_meta=noise_meta,
        true_values={k: float(v) for k, v in true_vals.items()},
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
    PROPORTION of connections classified as attack.
    Sensitivity = 1/n.
    Decision threshold: ratio > 0.40 → ALERT (pre-registered in config).
    """
    n = len(df)
    true_ratio = float(df["Label"].mean())
    sens = proportion_sensitivity(n)
    eps_q = max(epsilon - EPSILON_TEST, 1e-6)

    if mechanism == "none":
        noisy_ratio, meta = true_ratio, None
    elif mechanism in ("laplace", "adaptive_laplace"):
        # Noise the count then divide — equivalent and more stable
        true_count = float(df["Label"].sum())
        noisy_count, meta_c = _run_laplace(true_count, count_sensitivity(), eps_q, rng)
        noisy_count = float(np.clip(noisy_count, 0, n))
        noisy_ratio = noisy_count / n
        meta = meta_c
    elif mechanism == "gaussian":
        true_count = float(df["Label"].sum())
        noisy_count, meta_c = _run_gaussian(true_count, count_sensitivity(), eps_q, delta, rng)
        noisy_count = float(np.clip(noisy_count, 0, n))
        noisy_ratio = noisy_count / n
        meta = meta_c
    elif mechanism == "adaptive_laplace":
        # Original code path: use adaptive mechanism on labels
        labels = df["Label"].astype(float).values
        noisy_count, meta = adaptive_laplace_mechanism(
            values=labels, epsilon=epsilon, clip_quantile=0.95, rng=rng,
        )
        noisy_count = float(np.clip(noisy_count, 0, n))
        noisy_ratio = noisy_count / n
    else:
        raise ValueError(f"Unknown mechanism: {mechanism}")

    noisy_ratio = float(np.clip(noisy_ratio, 0.0, 1.0))

    return QueryResult(
        query_name="attack_ratio",
        mechanism=mechanism, epsilon=epsilon, delta=delta,
        groups={"attack_ratio": noisy_ratio},
        noise_meta={"attack_ratio": meta},
        true_values={"attack_ratio": true_ratio, "n": float(n)},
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
