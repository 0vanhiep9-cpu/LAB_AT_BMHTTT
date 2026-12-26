"""
evaluation.py – Tính toán toàn bộ metrics theo yêu cầu đề tài DT098
Metrics bắt buộc: privacy budget, error, decision stability.
Phân tích lỗi, CI, ablation, chi phí tính toán.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from scipy.stats import spearmanr, t as t_dist

ALERT_THRESHOLD = 0.40   # pre-registered decision threshold for attack_ratio
TOP_K = 3                # top-K categories for Jaccard stability


# ─────────────────────────────────────────────────────────────────────────────
# Load raw results
# ─────────────────────────────────────────────────────────────────────────────

def load_results(raw_dir: str = "results/raw") -> List[Dict]:
    results = []
    for fp in sorted(Path(raw_dir).glob("*.json")):
        with open(fp) as f:
            results.append(json.load(f))
    return [r for r in results if r.get("status") == "success"]


# ─────────────────────────────────────────────────────────────────────────────
# 1. ERROR ANALYSIS
# ─────────────────────────────────────────────────────────────────────────────

def compute_errors(results: List[Dict]) -> pd.DataFrame:
    """
    Per (mechanism, epsilon, seed, query, category) absolute and relative error.
    """
    rows = []
    for r in results:
        for qname, qdata in r.get("queries", {}).items():
            true_vals = qdata.get("true_values", {})
            noisy_vals = qdata.get("groups", {})
            for cat, noisy in noisy_vals.items():
                if noisy is None:
                    continue
                true = true_vals.get(cat, 0.0)
                ae = abs(float(noisy) - float(true))
                re = ae / (abs(float(true)) + 1e-9) * 100
                rows.append({
                    "mechanism":   r["mechanism"],
                    "epsilon":     r["epsilon"],
                    "seed":        r["seed"],
                    "query":       qname,
                    "category":    cat,
                    "true_value":  float(true),
                    "noisy_value": float(noisy),
                    "abs_error":   ae,
                    "rel_error_pct": re,
                })
    return pd.DataFrame(rows)


def error_summary(df_err: pd.DataFrame) -> pd.DataFrame:
    """Aggregate mean ± std over seeds per (mechanism, epsilon, query)."""
    if df_err.empty:
        return pd.DataFrame()
    grp = df_err.groupby(["mechanism", "epsilon", "query"])
    agg = grp[["abs_error", "rel_error_pct"]].agg(["mean", "std", "count"])
    agg.columns = ["_".join(c) for c in agg.columns]
    return agg.reset_index()


# ─────────────────────────────────────────────────────────────────────────────
# 2. DECISION STABILITY
# ─────────────────────────────────────────────────────────────────────────────

def _jaccard(set_a: set, set_b: set) -> float:
    u = set_a | set_b
    return len(set_a & set_b) / len(u) if u else 1.0


def compute_stability(results: List[Dict]) -> pd.DataFrame:
    """
    Per (mechanism, epsilon): decision stability across 3 seeds.
    Metrics:
      - threshold_crossing_agreement : fraction of seeds agreeing on ALERT/NORMAL
      - top3_jaccard_mean            : mean Jaccard of top-3 attack categories
      - spearman_rank_corr           : rank correlation run0 vs run1
      - attack_ratio_mean/std        : central tendency of attack_ratio
      - ci_width_95                  : 95% CI width of attack_ratio across seeds
    """
    from itertools import combinations

    # Group by (mechanism, epsilon)
    groups: Dict[Tuple, List[Dict]] = {}
    for r in results:
        key = (r["mechanism"], r["epsilon"])
        groups.setdefault(key, []).append(r)

    rows = []
    for (mech, eps), runs in groups.items():
        if len(runs) < 2:
            continue

        # --- attack_ratio across runs ---
        ratios = []
        decisions = []
        for run in runs:
            qd = run.get("queries", {}).get("q4_ratio", {})
            ratio = qd.get("groups", {}).get("attack_ratio")
            if ratio is not None:
                ratios.append(float(ratio))
                decisions.append(1 if float(ratio) > ALERT_THRESHOLD else 0)

        # threshold crossing agreement
        if decisions:
            majority = 1 if sum(decisions) > len(decisions) / 2 else 0
            agreement = sum(1 for d in decisions if d == majority) / len(decisions)
        else:
            agreement = float("nan")

        # CI across seeds
        if len(ratios) >= 2:
            mean_r = np.mean(ratios)
            std_r  = np.std(ratios, ddof=1)
            se     = std_r / math.sqrt(len(ratios))
            margin = t_dist.ppf(0.975, df=len(ratios) - 1) * se
            ci_width = 2 * margin
        else:
            mean_r, std_r, ci_width = (ratios[0] if ratios else float("nan"),) * 3

        # --- top-K Jaccard ---
        top_k_sets = []
        for run in runs:
            qd = run.get("queries", {}).get("q1_count", {})
            counts = {k: v for k, v in qd.get("groups", {}).items()
                      if v is not None}
            if counts:
                top_cats = sorted(counts, key=lambda c: counts[c], reverse=True)[:TOP_K]
                top_k_sets.append(set(top_cats))

        jaccard_scores = [
            _jaccard(a, b)
            for a, b in combinations(top_k_sets, 2)
        ] if len(top_k_sets) >= 2 else []

        # --- Spearman rank correlation (run0 vs run1) ---
        spearman_r = float("nan")
        if len(runs) >= 2:
            cats = sorted(runs[0].get("queries", {})
                          .get("q1_count", {}).get("groups", {}).keys())
            v0 = [runs[0]["queries"].get("q1_count", {}).get("groups", {}).get(c, 0) or 0
                  for c in cats]
            v1 = [runs[1]["queries"].get("q1_count", {}).get("groups", {}).get(c, 0) or 0
                  for c in cats]
            if len(v0) >= 2 and len(set(v0)) > 1:
                try:
                    corr, _ = spearmanr(v0, v1)
                    spearman_r = float(corr)
                except Exception:
                    pass

        rows.append({
            "mechanism":                  mech,
            "epsilon":                    eps,
            "n_runs":                     len(runs),
            "attack_ratio_mean":          float(np.mean(ratios)) if ratios else float("nan"),
            "attack_ratio_std":           float(np.std(ratios, ddof=1)) if len(ratios) > 1 else 0.0,
            "ci_width_95":                ci_width,
            "threshold_crossing_agreement": agreement,
            "majority_decision":          "ALERT" if (decisions and sum(decisions) > len(decisions)/2) else "NORMAL",
            "top3_jaccard_mean":          float(np.mean(jaccard_scores)) if jaccard_scores else float("nan"),
            "spearman_rank_corr":         spearman_r,
        })

    return pd.DataFrame(rows)


# ─────────────────────────────────────────────────────────────────────────────
# 3. PRIVACY BUDGET SUMMARY
# ─────────────────────────────────────────────────────────────────────────────

def compute_budget_summary(results: List[Dict]) -> pd.DataFrame:
    """Per (mechanism, epsilon): total ε spent, σ or scale, composition."""
    rows = []
    seen = set()
    for r in results:
        key = (r["mechanism"], r["epsilon"])
        if key in seen:
            continue
        seen.add(key)

        snap = r.get("budget_snapshot", {})
        # Extract noise scale from first query's first category
        scale = float("nan")
        for qname in ["q1_count", "q2_severity", "q3_bytes", "q4_ratio"]:
            qd = r.get("queries", {}).get(qname, {})
            for cat, meta in qd.get("noise_meta", {}).items():
                if meta is not None:
                    scale = meta.get("noise_scale", float("nan"))
                    break
            if not math.isnan(scale):
                break

        rows.append({
            "mechanism":       r["mechanism"],
            "epsilon_req":     r["epsilon"],
            "delta":           r["delta"],
            "noise_scale":     scale,
            "budget_consumed": snap.get("consumed", float("nan")),
            "budget_remaining": snap.get("remaining", float("nan")),
            "n_queries":       len(r.get("queries", {})),
            "composition":     "sequential",
            "epsilon_total_4q": r["epsilon"] * len(r.get("queries", {})),
        })

    return pd.DataFrame(rows)


# ─────────────────────────────────────────────────────────────────────────────
# 4. COMPUTE COST
# ─────────────────────────────────────────────────────────────────────────────

def compute_cost(results: List[Dict]) -> pd.DataFrame:
    rows = []
    for r in results:
        rows.append({
            "mechanism": r["mechanism"],
            "epsilon":   r["epsilon"],
            "seed":      r["seed"],
            "runtime_s": r.get("runtime_s", float("nan")),
            "memory_mb": r.get("memory_mb", float("nan")),
        })
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    return (df.groupby(["mechanism", "epsilon"])
              .agg(runtime_mean=("runtime_s", "mean"),
                   runtime_std=("runtime_s", "std"),
                   memory_mean=("memory_mb", "mean"))
              .reset_index())


# ─────────────────────────────────────────────────────────────────────────────
# 5. ABLATION – contribution per query
# ─────────────────────────────────────────────────────────────────────────────

def ablation_per_query(df_err: pd.DataFrame) -> pd.DataFrame:
    """Mean relative error per query at ε=1.0 across all mechanisms."""
    if df_err.empty:
        return pd.DataFrame()
    subset = df_err[df_err["epsilon"] == 1.0]
    if subset.empty:
        subset = df_err  # fallback
    return (subset.groupby(["mechanism", "query"])["rel_error_pct"]
                  .mean()
                  .reset_index()
                  .rename(columns={"rel_error_pct": "mean_rel_error_pct_at_eps1"}))


# ─────────────────────────────────────────────────────────────────────────────
# 6. PAPER MAPPING TABLE
# ─────────────────────────────────────────────────────────────────────────────

PAPER_MAPPING = [
    {
        "paper_concept":       "De dicto anonymity",
        "paper_claim":         "Knowledge about a category (not individual) preserves anonymity",
        "our_implementation":  "Noisy aggregate COUNT per attack_cat (DP-protected)",
        "metric_used":         "Relative error % of Q1 alert_count_by_category",
        "expected_outcome":    "Low ε → high noise → de dicto category info preserved",
        "replication_status":  "Conceptual (paper is pure theory; we validate empirically)",
    },
    {
        "paper_concept":       "De re knowledge threat",
        "paper_claim":         "Exact individual-level knowledge violates anonymity",
        "our_implementation":  "Baseline (mechanism=none) exposes exact true counts",
        "metric_used":         "Decision stability = 1.0 for baseline (no noise variance)",
        "expected_outcome":    "Baseline is perfectly stable but privacy-unsafe",
        "replication_status":  "Illustrated only (paper is theory; not a replication)",
    },
    {
        "paper_concept":       "Privacy-utility tradeoff",
        "paper_claim":         "Stronger anonymity reduces data utility",
        "our_implementation":  "ε grid 0.01→10, all three mechanisms",
        "metric_used":         "Relative error vs ε (joint plot)",
        "expected_outcome":    "ε* ≈ 1.0 balances error < 10 % and stability ≥ 0.8",
        "replication_status":  "Our experiment (paper has no numbers to compare)",
    },
    {
        "paper_concept":       "Anonymity robustness",
        "paper_claim":         "Not stated in paper (our hypothesis)",
        "our_implementation":  "5 seeds × 8 ε: decision stability, Jaccard, Spearman",
        "metric_used":         "threshold_crossing_agreement, top3_jaccard_mean",
        "expected_outcome":    "Stability ≥ 0.8 at ε ≥ 1.0",
        "replication_status":  "Our experiment (not in paper)",
    },
    {
        "paper_concept":       "Query composition",
        "paper_claim":         "Not in paper (standard DP composition theorem)",
        "our_implementation":  "Sequential composition: 4 queries × ε_i = ε_total",
        "metric_used":         "budget_consumed in ledger snapshot",
        "expected_outcome":    "Total ε spent = sum of per-query ε",
        "replication_status":  "Implemented",
    },
    {
        "paper_concept":       "Context-aware anonymization",
        "paper_claim":         "Not in paper (our hypothesis)",
        "our_implementation":  "Adaptive Laplace v2: clip bound from DP quantile (exponential mechanism, Smith 2011)",
        "metric_used":         "Relative error improvement vs fixed Laplace at same ε",
        "expected_outcome":    "Hypothesis: lower error than fixed Laplace on Q3; check error_summary.csv (synthetic data v2: NOT better)",
        "replication_status":  "Our variant (not in paper)",
    },
]

LIMITATIONS = [
    {
        "id": "L1",
        "source": "paper",
        "description": "Paper is pure modal-logic theory with no experiments.",
        "impact":      "Cannot replicate numerical results; only conceptual validation.",
        "severity":    "High",
    },
    {
        "id": "L2",
        "source": "paper",
        "description": "De re/de dicto mapping to DP is informal in the paper.",
        "impact":      "Our DP → anonymity bridge is an interpretation, not a proof.",
        "severity":    "High",
    },
    {
        "id": "L3",
        "source": "paper",
        "description": "Paper assumes one-to-one individual-to-record mapping.",
        "impact":      "Network traffic via NAT violates this; sensitivity may be underestimated.",
        "severity":    "Medium",
    },
    {
        "id": "L4",
        "source": "paper",
        "description": "No treatment of temporal correlation in log data.",
        "impact":      "Slow-scan attacks create cross-record correlation; DP independence assumption breaks.",
        "severity":    "Medium",
    },
    {
        "id": "L5",
        "source": "paper",
        "description": "Paper does not quantify utility loss under anonymization.",
        "impact":      "No numeric baseline from paper to compare against; our metrics are our contribution.",
        "severity":    "Low",
    },
    {
        "id": "L6",
        "source": "ours",
        "description": "Synthetic dataset; may not capture real traffic distributions.",
        "impact":      "Generalisability to production IDS logs is unconfirmed.",
        "severity":    "Medium",
    },
    {
        "id": "L7",
        "source": "ours",
        "description": "Only n=5 seeds; statistical power for rare-category claims is limited.",
        "impact":      "Confidence intervals for rare categories (Backdoors, Shellcode) are wide.",
        "severity":    "Medium",
    },
    {
        "id": "L8",
        "source": "ours",
        "description": "Pre-registered alert threshold 0.40 is far from the true attack ratio (~0.44) relative to noise.",
        "impact":      "Decision stability is 1.0 almost by construction; it does not stress-test decisions near the threshold.",
        "severity":    "Medium",
    },
    {
        "id": "L9",
        "source": "ours",
        "description": "severity_score is not in UNSW-NB15; it is assigned from a per-category policy table.",
        "impact":      "Q2 measures noise on a constructed attribute, not a real measurement.",
        "severity":    "Low",
    },
]


# ─────────────────────────────────────────────────────────────────────────────
# Success-criteria evaluation (pre-registered in experiment_config.yaml)
# ─────────────────────────────────────────────────────────────────────────────

def evaluate_success_criteria(
    df_err: pd.DataFrame,
    df_stab: pd.DataFrame,
    df_cost: pd.DataFrame,
    n_train: int,
) -> pd.DataFrame:
    criteria = [
        {
            "id": "SC1",
            "criterion": "Relative error < 10 % for ε ≥ 1.0 (Q1 alert_count)",
            "threshold": "< 10 %",
        },
        {
            "id": "SC2",
            "criterion": "Decision stability ≥ 0.8 for ε ≥ 1.0",
            "threshold": "≥ 0.80",
        },
        {
            "id": "SC3",
            "criterion": "Gaussian δ ≤ 1/n",
            "threshold": f"≤ {1/n_train:.2e}",
        },
        {
            "id": "SC4",
            "criterion": "Top-3 ranking Jaccard ≥ 0.67 at ε ≥ 1.0",
            "threshold": "≥ 0.67",
        },
        {
            "id": "SC5",
            "criterion": "Full grid runtime < 120 s",
            "threshold": "< 120 s",
        },
    ]

    results_sc = []
    for sc in criteria:
        met = "N/A"
        actual = "N/A"
        try:
            if sc["id"] == "SC1":
                sub = df_err[(df_err["epsilon"] >= 1.0) & (df_err["query"] == "q1_count")]
                if not sub.empty:
                    val = sub["rel_error_pct"].mean()
                    actual = f"{val:.2f} %"
                    met = "PASS" if val < 10 else "FAIL"

            elif sc["id"] == "SC2":
                sub = df_stab[df_stab["epsilon"] >= 1.0]
                if not sub.empty:
                    val = sub["threshold_crossing_agreement"].mean()
                    actual = f"{val:.3f}"
                    met = "PASS" if val >= 0.8 else "FAIL"

            elif sc["id"] == "SC3":
                actual = f"δ = 1e-5, 1/n = {1/n_train:.2e}"
                met = "PASS" if 1e-5 <= 1 / n_train else "FAIL"

            elif sc["id"] == "SC4":
                sub = df_stab[df_stab["epsilon"] >= 1.0]
                if not sub.empty:
                    val = sub["top3_jaccard_mean"].mean()
                    actual = f"{val:.3f}"
                    met = "PASS" if val >= 0.67 else "FAIL"

            elif sc["id"] == "SC5":
                if not df_cost.empty:
                    total = df_cost["runtime_mean"].sum()
                    actual = f"{total:.1f} s"
                    met = "PASS" if total < 120 else "FAIL"

        except Exception as e:
            actual = f"Error: {e}"

        results_sc.append({**sc, "actual": actual, "met": met})

    return pd.DataFrame(results_sc)


# ─────────────────────────────────────────────────────────────────────────────
# Main
# ─────────────────────────────────────────────────────────────────────────────

def main():
    import warnings
    warnings.filterwarnings("ignore")

    out = Path("results/summary")
    out.mkdir(parents=True, exist_ok=True)

    print("Loading raw results...")
    results = load_results("results/raw")
    if not results:
        print("No successful results found. Run experiments.py first.")
        return

    print(f"  {len(results)} successful runs loaded")
    n_train = results[0].get("n_train", 35000)

    # 1. Errors
    df_err = compute_errors(results)
    df_err_sum = error_summary(df_err)
    df_err.to_csv(out / "errors_per_run.csv", index=False)
    df_err_sum.to_csv(out / "error_summary.csv", index=False)
    print("✓ Error tables saved")

    # 2. Decision stability
    df_stab = compute_stability(results)
    df_stab.to_csv(out / "decision_stability.csv", index=False)
    print("✓ Decision stability saved")

    # 3. Budget
    df_bud = compute_budget_summary(results)
    df_bud.to_csv(out / "privacy_budget.csv", index=False)
    print("✓ Privacy budget saved")

    # 4. Compute cost
    df_cost = compute_cost(results)
    df_cost.to_csv(out / "compute_cost.csv", index=False)
    print("✓ Compute cost saved")

    # 5. Ablation
    df_abl = ablation_per_query(df_err)
    df_abl.to_csv(out / "ablation_per_query.csv", index=False)
    print("✓ Ablation table saved")

    # 6. Paper mapping
    pd.DataFrame(PAPER_MAPPING).to_csv(out / "paper_mapping_table.csv", index=False)
    pd.DataFrame(LIMITATIONS).to_csv(out / "limitations.csv", index=False)
    print("✓ Paper mapping + limitations saved")

    # 7. Success criteria
    df_sc = evaluate_success_criteria(df_err, df_stab, df_cost, n_train)
    df_sc.to_csv(out / "success_criteria.csv", index=False)
    print("\n=== SUCCESS CRITERIA ===")
    print(df_sc[["id", "criterion", "actual", "met"]].to_string(index=False))

    # 8. Console summary
    if not df_stab.empty:
        print("\n=== DECISION STABILITY @ ε=1.0 ===")
        sub = df_stab[df_stab["epsilon"] == 1.0]
        if not sub.empty:
            print(sub[["mechanism", "epsilon",
                        "threshold_crossing_agreement",
                        "attack_ratio_mean",
                        "top3_jaccard_mean"]].to_string(index=False))

    if not df_err_sum.empty:
        print("\n=== MEAN RELATIVE ERROR @ ε=1.0 (Q1 alert_count) ===")
        sub = df_err_sum[(df_err_sum["epsilon"] == 1.0) &
                         (df_err_sum["query"] == "q1_count")]
        if not sub.empty:
            print(sub[["mechanism", "epsilon",
                        "rel_error_pct_mean",
                        "rel_error_pct_std"]].to_string(index=False))


if __name__ == "__main__":
    main()
