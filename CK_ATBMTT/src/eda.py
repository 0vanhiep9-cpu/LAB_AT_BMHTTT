"""
eda.py – Exploratory Data Analysis & Threat Model
Bước 4 trong pipeline DT098 (phải chạy TRƯỚC khi huấn luyện/triển khai).

Mục tiêu:
  1. Phân phối dữ liệu, class imbalance, rare categories
  2. Temporal leakage check
  3. Privacy trust boundary (de re vs de dicto – liên hệ paper tyae025)
  4. Pre-registered success criteria
  5. Threat model: differencing / averaging attack risk
  6. Xuất eda_report.json cho báo cáo
"""
from __future__ import annotations

import json
import sys
import warnings
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns

warnings.filterwarnings("ignore")
sys.path.insert(0, str(Path(__file__).parent))
from dataset import generate, temporal_split, data_quality_report

sns.set_style("whitegrid")
plt.rcParams.update({"font.size": 11, "figure.dpi": 120})
OUT_PLOTS = Path("results/summary/plots/eda")
OUT_PLOTS.mkdir(parents=True, exist_ok=True)


# ─────────────────────────────────────────────────────────────────────────────
# 1. CLASS IMBALANCE
# ─────────────────────────────────────────────────────────────────────────────

def analyse_imbalance(df: pd.DataFrame) -> dict:
    counts = df["attack_cat"].value_counts()
    total = len(df)
    result = {
        "binary_balance": df["Label"].value_counts(normalize=True).to_dict(),
        "binary_imbalance_ratio": float(
            df["Label"].value_counts().max() / df["Label"].value_counts().min()
        ),
        "category_counts": counts.to_dict(),
        "rare_categories_lt1pct": counts[counts / total < 0.01].index.tolist(),
        "dp_risk_note": (
            "Rare categories (<1%) will have very low true counts. "
            "DP noise (scale = Δ/ε) can dominate the signal for these groups — "
            "suppress or merge before publishing DP statistics."
        ),
    }
    return result


# ─────────────────────────────────────────────────────────────────────────────
# 2. TEMPORAL LEAKAGE CHECK
# ─────────────────────────────────────────────────────────────────────────────

def check_leakage(train: pd.DataFrame, test: pd.DataFrame) -> dict:
    train_max = int(train["Stime"].max())
    test_min  = int(test["Stime"].min())
    leakage   = train_max >= test_min
    return {
        "train_time_range": [int(train["Stime"].min()), train_max],
        "test_time_range":  [test_min, int(test["Stime"].max())],
        "overlap_detected": leakage,
        "status": "FAIL – leakage detected!" if leakage else "PASS – no temporal leakage",
        "note": "Temporal split ensures DP queries on train data cannot leak test distributions.",
    }


# ─────────────────────────────────────────────────────────────────────────────
# 3. PRIVACY TRUST BOUNDARY (de re / de dicto – paper tyae025)
# ─────────────────────────────────────────────────────────────────────────────

def privacy_trust_boundary(df: pd.DataFrame) -> dict:
    all_cols = df.columns.tolist()
    # De re: fields that can identify an individual connection/host
    de_re_candidates   = [c for c in ["srcip", "dstip", "sport", "dsport"]
                          if c in all_cols]
    # De dicto: aggregate-safe fields (what our DP queries operate on)
    de_dicto_fields    = [c for c in
                          ["attack_cat", "Label", "severity_score",
                           "sbytes_clipped", "dur", "hour_of_day"]
                          if c in all_cols]
    return {
        "de_re_fields": de_re_candidates,
        "de_dicto_fields": de_dicto_fields,
        "present_de_re": de_re_candidates,
        "privacy_boundary": (
            "DP queries operate ONLY on de dicto fields. "
            "De re fields (IP addresses, ports) are excluded from all published statistics. "
            "This implements the anonymity model of Jiang & Naumov (2025): "
            "publishing de dicto knowledge (category counts) while suppressing de re knowledge "
            "(individual connection identity)."
        ),
        "trusted_curator": True,
        "trust_model": "Central curator (this script) adds noise before release. "
                       "Analysts only see noisy aggregates.",
    }


# ─────────────────────────────────────────────────────────────────────────────
# 4. THREAT MODEL
# ─────────────────────────────────────────────────────────────────────────────

def threat_model(df_train: pd.DataFrame) -> dict:
    n = len(df_train)
    attack_ratio = float(df_train["Label"].mean())
    # Differencing attack risk: if an attacker queries with/without one record
    # the sensitivity determines how much info leaks.
    # COUNT sensitivity = 1 → Laplace scale = 1/ε
    # At ε=1: scale=1, true counts ~6000 (Normal) → SNR >> 1 → differencing is hard
    # At ε=0.01: scale=100 → differencing trivially fails (noise >> signal)
    return {
        "n_train": n,
        "attack_ratio": attack_ratio,
        "attack_types_detected": df_train["attack_cat"].unique().tolist(),
        "threats_considered": [
            {
                "name": "Differencing attack",
                "description": "Attacker queries with/without a target record to infer membership.",
                "mitigation": "Laplace/Gaussian noise with sensitivity=1 for COUNT queries.",
                "risk_at_eps1": "LOW – noise scale=1 vs typical group size ~3500.",
            },
            {
                "name": "Averaging attack",
                "description": "Attacker repeats nearly-identical queries to average out noise.",
                "mitigation": "Per-query ε budget; budget exhaustion blocks repeated queries.",
                "risk_at_eps1": "MEDIUM – after k queries noise reduces by √k; budget limits k.",
            },
            {
                "name": "Rare-category inference",
                "description": "Groups with n<5 records are nearly uniquely identifiable.",
                "mitigation": "Suppression: groups below min_group_size=5 return null.",
                "risk_at_eps1": "LOW after suppression.",
            },
            {
                "name": "Composition attack",
                "description": "Running all 4 queries accumulates ε_total = 4ε.",
                "mitigation": "Budget ledger enforces total ε; tracked in privacy_budget.csv.",
                "risk_at_eps1": "ACCEPTABLE – ε_total=4 with δ=1e-5 for Gaussian.",
            },
        ],
        "out_of_scope": [
            "Active network attacks against real infrastructure",
            "Model inversion / gradient leakage (no ML model here)",
            "Side-channel timing attacks on the noise generation",
        ],
    }


# ─────────────────────────────────────────────────────────────────────────────
# 5. SUCCESS CRITERIA (pre-registered BEFORE experiments)
# ─────────────────────────────────────────────────────────────────────────────

def preregister_criteria(n_train: int) -> dict:
    return {
        "SC1": {"criterion": "Relative error < 10% for ε ≥ 1.0",
                "rationale": "10% acceptable for trend monitoring in SOC dashboards."},
        "SC2": {"criterion": "Decision stability ≥ 0.80 for ε ≥ 1.0 (3 seeds)",
                "rationale": "SOC analysts need ≥80% agreement on ALERT/NORMAL decisions."},
        "SC3": {"criterion": f"Gaussian δ ≤ 1/n_train = {1/n_train:.2e}",
                "rationale": "Standard condition for meaningful approximate DP guarantee."},
        "SC4": {"criterion": "Top-3 attack category ranking Jaccard ≥ 0.67 at ε ≥ 1.0",
                "rationale": "Attack priority order must be stable for incident response."},
        "SC5": {"criterion": "Full experiment grid runtime < 120 seconds",
                "rationale": "Must be feasible on standard laptop without GPU."},
        "registered_before_experiments": True,
        "note": "These criteria were written into experiment_config.yaml before any run.",
    }


# ─────────────────────────────────────────────────────────────────────────────
# 6. PLOTS
# ─────────────────────────────────────────────────────────────────────────────

def plot_category_distribution(df_train: pd.DataFrame, df_test: pd.DataFrame):
    fig, axes = plt.subplots(1, 2, figsize=(14, 4))

    # Category bar chart (log scale)
    ax = axes[0]
    counts = df_train["attack_cat"].value_counts()
    colors = ["#e74c3c" if c != "Normal" else "#3498db" for c in counts.index]
    bars = ax.bar(range(len(counts)), counts.values, color=colors)
    ax.set_xticks(range(len(counts)))
    ax.set_xticklabels(counts.index, rotation=40, ha="right", fontsize=8)
    ax.set_yscale("log")
    ax.set_ylabel("Count (log)")
    ax.set_title("Attack Category Distribution – Train Set\n(red=attack, blue=normal)")
    for b in bars:
        h = b.get_height()
        ax.text(b.get_x() + b.get_width()/2, h*1.15, f"{int(h):,}",
                ha="center", va="bottom", fontsize=7)

    # Severity distribution per category
    ax = axes[1]
    cat_sev = df_train.groupby("attack_cat")["severity_score"].mean().sort_values()
    palette = ["#e74c3c" if c != "Normal" else "#3498db" for c in cat_sev.index]
    ax.barh(cat_sev.index, cat_sev.values, color=palette)
    ax.axvline(0.5, color="orange", ls="--", alpha=0.7, label="Severity = 0.5")
    ax.set_xlabel("Mean Severity Score")
    ax.set_title("Mean Severity per Attack Category")
    ax.legend(fontsize=9)

    plt.tight_layout()
    fig.savefig(OUT_PLOTS / "eda_category_distribution.png", bbox_inches="tight")
    plt.close(fig)
    print("  ✓ eda_category_distribution.png")


def plot_temporal_distribution(df_train: pd.DataFrame):
    fig, axes = plt.subplots(1, 2, figsize=(13, 4))

    # Hour of day
    ax = axes[0]
    hour_counts = df_train.groupby("hour_of_day")["Label"].agg(
        total="count", attacks="sum"
    ).reset_index()
    ax.bar(hour_counts["hour_of_day"], hour_counts["total"],
           label="Total", color="#bdc3c7", width=0.8)
    ax.bar(hour_counts["hour_of_day"], hour_counts["attacks"],
           label="Attacks", color="#e74c3c", width=0.8, alpha=0.8)
    ax.set_xlabel("Hour of Day")
    ax.set_ylabel("Alert Count")
    ax.set_title("Alert Volume by Hour of Day")
    ax.legend(fontsize=9)

    # Attack ratio by hour
    ax = axes[1]
    hour_counts["ratio"] = hour_counts["attacks"] / hour_counts["total"]
    ax.plot(hour_counts["hour_of_day"], hour_counts["ratio"],
            "o-", color="#e74c3c", lw=2, ms=5)
    ax.axhline(0.40, color="orange", ls="--", alpha=0.7, label="Alert threshold (0.40)")
    ax.set_xlabel("Hour of Day")
    ax.set_ylabel("Attack Ratio")
    ax.set_title("Attack Ratio by Hour (de dicto: category-level info)")
    ax.legend(fontsize=9)

    plt.tight_layout()
    fig.savefig(OUT_PLOTS / "eda_temporal_distribution.png", bbox_inches="tight")
    plt.close(fig)
    print("  ✓ eda_temporal_distribution.png")


def plot_sensitivity_analysis():
    """Visualise how noise scale changes with ε for each query sensitivity."""
    import math
    eps_vals = np.logspace(-2, 1, 100)
    sensitivities = {
        "Q1 COUNT (Δ=1)":         1.0,
        "Q2 AVG severity (Δ≈3e-5)": 1.0 / 35000,
        "Q3 SUM bytes (Δ=100k)":  100_000.0,
        "Q4 RATIO (Δ=1/n)":       1.0 / 35000,
    }
    fig, ax = plt.subplots(figsize=(9, 5))
    colors = ["#e74c3c", "#3498db", "#2ecc71", "#f39c12"]
    for (label, sens), color in zip(sensitivities.items(), colors):
        scales = sens / eps_vals
        ax.plot(eps_vals, scales, lw=2, label=label, color=color)

    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.axvline(1.0, color="gray", ls="--", alpha=0.5, label="ε=1.0 reference")
    ax.set_xlabel("Privacy Budget ε (log)")
    ax.set_ylabel("Laplace Noise Scale b = Δ/ε (log)")
    ax.set_title("Sensitivity × Noise Scale per Query\n(lower scale = lower noise = better utility)")
    ax.legend(fontsize=9)
    ax.grid(True, which="both", alpha=0.3)
    plt.tight_layout()
    fig.savefig(OUT_PLOTS / "eda_sensitivity_analysis.png", bbox_inches="tight")
    plt.close(fig)
    print("  ✓ eda_sensitivity_analysis.png")


def plot_snr_heatmap(df_train: pd.DataFrame):
    """Signal-to-Noise Ratio heatmap: category × epsilon."""
    epsilons = [0.01, 0.05, 0.1, 0.5, 1.0, 2.0, 5.0, 10.0]
    counts = df_train["attack_cat"].value_counts()
    categories = counts.index.tolist()

    snr_matrix = np.zeros((len(categories), len(epsilons)))
    for i, cat in enumerate(categories):
        true_count = float(counts[cat])
        for j, eps in enumerate(epsilons):
            noise_scale = 1.0 / eps   # Laplace scale for COUNT query (Δ=1)
            snr_matrix[i, j] = true_count / noise_scale   # SNR = signal / noise_scale

    fig, ax = plt.subplots(figsize=(10, 5))
    im = ax.imshow(np.log10(snr_matrix + 1e-9), cmap="RdYlGn", aspect="auto",
                   vmin=-1, vmax=4)
    ax.set_xticks(range(len(epsilons)))
    ax.set_xticklabels([f"ε={e}" for e in epsilons], rotation=30)
    ax.set_yticks(range(len(categories)))
    ax.set_yticklabels(categories)
    plt.colorbar(im, ax=ax, label="log₁₀(SNR)")
    ax.set_title("Signal-to-Noise Ratio Heatmap: Attack Category × ε\n"
                 "(Q1 COUNT query, Δ=1 | green=high SNR=good utility, red=noise dominates)")
    # Add text annotations for SNR values
    for i in range(len(categories)):
        for j in range(len(epsilons)):
            snr = snr_matrix[i, j]
            label = f"{snr:.0f}" if snr >= 1 else f"{snr:.2f}"
            ax.text(j, i, label, ha="center", va="center", fontsize=6,
                    color="black" if 0.1 < snr < 1000 else "gray")
    plt.tight_layout()
    fig.savefig(OUT_PLOTS / "eda_snr_heatmap.png", bbox_inches="tight")
    plt.close(fig)
    print("  ✓ eda_snr_heatmap.png")


# ─────────────────────────────────────────────────────────────────────────────
# MAIN
# ─────────────────────────────────────────────────────────────────────────────

def main(real_data_dir=None):
    print("=== EDA & Threat Model ===")

    # Load / generate data  [SỬA v2: hỗ trợ dữ liệu thật]
    from dataset import load_dataset
    df, _is_synth, _ = load_dataset(real_data_dir, n=50_000, seed=42)
    train, test = temporal_split(df, 0.70)
    n_train = len(train)

    print(f"  Train: {n_train:,}  |  Test: {len(test):,}")

    # Run analyses
    imbalance    = analyse_imbalance(train)
    leakage      = check_leakage(train, test)
    boundary     = privacy_trust_boundary(train)
    threats      = threat_model(train)
    criteria     = preregister_criteria(n_train)

    report = {
        "class_imbalance":     imbalance,
        "temporal_leakage":    leakage,
        "privacy_boundary":    boundary,
        "threat_model":        threats,
        "success_criteria":    criteria,
    }

    # Save JSON report
    Path("results/summary").mkdir(parents=True, exist_ok=True)
    with open("results/summary/eda_report.json", "w") as f:
        json.dump(report, f, indent=2, default=str)
    print("✓ results/summary/eda_report.json")

    # Print key findings
    print(f"\n  Binary imbalance ratio : {imbalance['binary_imbalance_ratio']:.2f}:1")
    print(f"  Rare categories (<1%)  : {imbalance['rare_categories_lt1pct']}")
    print(f"  Temporal leakage       : {leakage['status']}")
    print(f"  De re fields present   : {boundary['present_de_re']}")

    print("\n  Threat model summary:")
    for t in threats["threats_considered"]:
        print(f"    [{t['risk_at_eps1']}] {t['name']}")

    # Generate EDA plots
    print("\nGenerating EDA plots...")
    plot_category_distribution(train, test)
    plot_temporal_distribution(train)
    plot_sensitivity_analysis()
    plot_snr_heatmap(train)
    print(f"  All EDA plots → {OUT_PLOTS}/")

    return report


if __name__ == "__main__":
    main()
