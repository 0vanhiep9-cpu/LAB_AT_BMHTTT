"""
experiments.py – Controlled experiment matrix
3 mechanisms × 8 epsilon × 3 seeds = 72 runs + 3 baseline runs = 75 total.

All raw results are saved immediately after each run (fault-tolerant).
Seeds are fixed; no cherry-picking of results.
"""
from __future__ import annotations

import json
import os
import sys
import time
import traceback
from pathlib import Path
from typing import Dict, List

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from dataset import generate, temporal_split, data_quality_report, save_parquet, write_manifest
from mechanisms import should_suppress
from queries import run_all_queries, SUPPORTED_MECHANISMS, QueryResult
from budget import PrivacyBudgetLedger

# ── Experiment grid (pre-registered; do not change after first run) ───────────
EPSILON_GRID = [0.01, 0.05, 0.1, 0.5, 1.0, 2.0, 5.0, 10.0]
SEEDS = [42, 43, 44]       # 3 independent runs per config
DELTA = 1e-5               # for Gaussian (approximate DP)
MIN_GROUP_SIZE = 5         # suppression threshold (from PrivacyLens default)
ALERT_THRESHOLD = 0.40     # attack_ratio > this → ALERT decision (pre-registered)
N_SAMPLES = 50_000
TRAIN_RATIO = 0.70

MECHANISMS_TO_RUN = [
    {"name": "none",             "has_epsilon": False},
    {"name": "laplace",          "has_epsilon": True},
    {"name": "gaussian",         "has_epsilon": True},
    {"name": "adaptive_laplace", "has_epsilon": True},
]


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _get_memory_mb() -> float:
    try:
        import psutil
        return psutil.Process(os.getpid()).memory_info().rss / 1024 / 1024
    except ImportError:
        return -1.0


def _qresult_to_dict(qr: QueryResult) -> Dict:
    """Serialise a QueryResult to a JSON-safe dict."""
    return {
        "query_name": qr.query_name,
        "groups": {
            k: (float(v) if v is not None else None)
            for k, v in qr.groups.items()
        },
        "true_values": {k: float(v) for k, v in qr.true_values.items()},
        "suppressed_groups": qr.suppressed_groups,
        "ci_95": {
            k: ([float(v[0]), float(v[1])] if v is not None else None)
            for k, v in qr.ci_95.items()
        },
        "noise_meta": {
            k: ({
                "mechanism":   m.mechanism,
                "noise_scale": m.noise_scale,
                "sensitivity": m.sensitivity,
                "ci_half_width_95": m.ci_half_width_95,
                "snr":         m.signal_to_noise_ratio,
                "noise_dominates": m.noise_dominates,
            } if m else None)
            for k, m in qr.noise_meta.items()
        },
    }


# ─────────────────────────────────────────────────────────────────────────────
# Single run
# ─────────────────────────────────────────────────────────────────────────────

def single_run(
    df_train: pd.DataFrame,
    mechanism: str,
    epsilon: float,
    delta: float,
    seed: int,
    ledger: PrivacyBudgetLedger,
) -> Dict:
    """Execute one (mechanism, epsilon, seed) configuration."""
    np.random.seed(seed)                  # global seed for reproducibility
    rng = np.random.default_rng(seed)

    t0 = time.perf_counter()
    mem0 = _get_memory_mb()

    record = {
        "mechanism": mechanism,
        "epsilon":   epsilon,
        "delta":     delta,
        "seed":      seed,
        "n_train":   len(df_train),
        "status":    "pending",
        "runtime_s": None,
        "memory_mb": None,
        "queries":   {},
        "budget_snapshot": {},
        "error":     "",
    }

    try:
        query_results = run_all_queries(
            df=df_train,
            mechanism=mechanism,
            epsilon=epsilon,
            delta=delta,
            rng=rng,
            ledger=ledger,
            dataset_id="alerts",
            min_group_size=MIN_GROUP_SIZE,
        )
        record["queries"] = {
            k: _qresult_to_dict(v)
            for k, v in query_results.items()
            if v is not None
        }
        record["budget_snapshot"] = ledger.snapshot("alerts")
        record["status"] = "success"
    except Exception as e:
        record["status"] = "error"
        record["error"] = f"{type(e).__name__}: {e}\n{traceback.format_exc()}"

    record["runtime_s"] = time.perf_counter() - t0
    record["memory_mb"] = _get_memory_mb() - mem0
    return record


# ─────────────────────────────────────────────────────────────────────────────
# Full matrix
# ─────────────────────────────────────────────────────────────────────────────

def run_matrix(
    df_train: pd.DataFrame,
    output_dir: str = "results/raw",
    quick: bool = False,
) -> List[Dict]:
    """Run the full experiment matrix. Saves each run immediately."""
    Path(output_dir).mkdir(parents=True, exist_ok=True)

    eps_grid  = [0.1, 1.0, 10.0] if quick else EPSILON_GRID
    seeds     = [42, 43]          if quick else SEEDS

    all_results = []
    run_n = 0

    for mech_cfg in MECHANISMS_TO_RUN:
        mech = mech_cfg["name"]
        eps_list = [1.0] if not mech_cfg["has_epsilon"] else eps_grid

        # Fresh ledger per mechanism block — budget = ε_max × n_queries × n_seeds
        total_budget = max(eps_list) * 4 * len(seeds) * 10   # generous headroom
        ledger = PrivacyBudgetLedger({"alerts": total_budget})

        for epsilon in eps_list:
            for seed in seeds:
                run_n += 1
                print(f"  Run {run_n:3d}: mech={mech:<18s} ε={epsilon:<5} seed={seed}")
                rec = single_run(df_train, mech, epsilon, DELTA, seed, ledger)

                # Save raw immediately (fault-tolerant)
                fname = f"{mech}_eps{epsilon:.4f}_seed{seed}.json"
                with open(Path(output_dir) / fname, "w") as f:
                    json.dump(rec, f, indent=2, default=str)

                all_results.append(rec)

    print(f"\n✓ {run_n} runs completed")
    return all_results


# ─────────────────────────────────────────────────────────────────────────────
# Main entrypoint
# ─────────────────────────────────────────────────────────────────────────────

def main(quick: bool = False):
    print("=== DT098 Experiment Matrix ===")
    print(f"Mechanisms : {[m['name'] for m in MECHANISMS_TO_RUN]}")
    print(f"Epsilon grid: {EPSILON_GRID}")
    print(f"Seeds       : {SEEDS}\n")

    # Step 1: generate / load dataset
    print("Generating synthetic UNSW-NB15 dataset (seed=42, n=50000)...")
    df = generate(n=N_SAMPLES, seed=42)

    # Step 2: quality report + manifest
    qr = data_quality_report(df)
    print(f"  Rows: {qr['n_rows']:,}  |  Imbalance: {qr['imbalance_ratio']:.2f}:1")
    print(f"  Rare categories (<1%): {qr['rare_categories']}")

    # Step 3: temporal split (no leakage)
    df_train, df_test = temporal_split(df, TRAIN_RATIO)
    print(f"  Train: {len(df_train):,}  |  Test: {len(df_test):,}")

    # Step 4: save parquet + manifest
    cksum = save_parquet(df, "data/processed/alerts.parquet")
    df_train.to_csv("data/processed/train.csv", index=False)
    df_test.to_csv("data/processed/test.csv", index=False)
    write_manifest(df, "data/processed/alerts.parquet", cksum,
                   is_synthetic=True, out="data/manifest.json")
    print(f"  SHA-256: {cksum[:16]}...")

    # Step 5: run matrix
    print("\nRunning experiment matrix...")
    results = run_matrix(df_train, output_dir="results/raw", quick=quick)

    # Step 6: aggregate summary
    rows = []
    for r in results:
        if r["status"] != "success":
            continue
        base = {"mechanism": r["mechanism"], "epsilon": r["epsilon"],
                "seed": r["seed"], "runtime_s": r["runtime_s"]}
        for qname, qdata in r["queries"].items():
            for cat, noisy_v in qdata["groups"].items():
                if noisy_v is None:
                    continue
                true_v = qdata["true_values"].get(cat, 0.0)
                base[f"{qname}_{cat}_noisy"]    = noisy_v
                base[f"{qname}_{cat}_true"]     = true_v
                base[f"{qname}_{cat}_abs_error"] = abs(noisy_v - true_v)
                base[f"{qname}_{cat}_rel_error"] = (
                    abs(noisy_v - true_v) / (abs(true_v) + 1e-9) * 100
                )
        rows.append(base)

    Path("results/summary").mkdir(parents=True, exist_ok=True)
    if rows:
        pd.DataFrame(rows).to_csv("results/summary/raw_runs.csv", index=False)
        print("✓ results/summary/raw_runs.csv")

    return results


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true",
                    help="Reduced grid for fast testing")
    args = ap.parse_args()
    main(quick=args.quick)
