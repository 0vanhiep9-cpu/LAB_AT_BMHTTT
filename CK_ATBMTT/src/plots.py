"""plots.py – Tạo toàn bộ biểu đồ kết quả thực nghiệm DT098."""
from __future__ import annotations
import warnings
warnings.filterwarnings("ignore")

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import seaborn as sns
import numpy as np
import pandas as pd
from pathlib import Path

sns.set_style("whitegrid")
plt.rcParams.update({"font.size": 11, "figure.dpi": 120})
COLORS = {"none": "#888888", "laplace": "#e74c3c",
          "gaussian": "#3498db", "adaptive_laplace": "#2ecc71"}
OUT = Path("results/summary/plots")


def _save(fig, name: str):
    OUT.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT / name, bbox_inches="tight")
    plt.close(fig)
    print(f"  ✓ {name}")


# ── Fig 1: Noise distribution comparison ─────────────────────────────────────
def plot_noise_dist():
    import math
    from scipy.stats import laplace, norm
    fig, axes = plt.subplots(1, 3, figsize=(14, 4))
    for ax, eps in zip(axes, [0.1, 1.0, 10.0]):
        x = np.linspace(-30, 30, 1000)
        b = 1.0 / eps
        sigma = math.sqrt(2 * math.log(1.25 / 1e-5)) / eps
        ax.plot(x, laplace.pdf(x, scale=b), "r-", lw=2, label=f"Laplace(b={b:.1f})")
        ax.plot(x, norm.pdf(x, scale=min(sigma, 20)), "b--", lw=2,
                label=f"Gaussian(σ={sigma:.1f})")
        ax.set_title(f"ε = {eps}", fontsize=12)
        ax.set_xlabel("Noise magnitude")
        ax.set_ylabel("Density")
        ax.legend(fontsize=8)
        ax.set_ylim(bottom=0)
    plt.suptitle("Noise Distributions: Laplace vs Gaussian (Δ=1)", y=1.02)
    plt.tight_layout()
    _save(fig, "fig1_noise_distributions.png")


# ── Fig 2: Relative error vs epsilon ─────────────────────────────────────────
def plot_error_vs_epsilon(df_err: pd.DataFrame):
    if df_err.empty:
        return
    # Clip absurd values: at very low ε noise dominates, relative error explodes.
    # Cap at 200% so the plot remains readable (document this in caption).
    df_err = df_err.copy()
    df_err["rel_error_pct"] = df_err["rel_error_pct"].clip(upper=200)

    queries = df_err["query"].unique()
    fig, axes = plt.subplots(1, min(len(queries), 4), figsize=(15, 4), sharey=False)
    if len(queries) == 1:
        axes = [axes]

    for ax, qname in zip(axes, queries):
        sub = df_err[(df_err["query"] == qname) & (df_err["mechanism"] != "none")]
        if sub.empty:
            continue
        agg = sub.groupby(["mechanism", "epsilon"])["rel_error_pct"].agg(["mean", "std"]).reset_index()
        for mech, mdf in agg.groupby("mechanism"):
            mdf = mdf.sort_values("epsilon")
            ax.plot(mdf["epsilon"], mdf["mean"], "o-",
                    label=mech.replace("_", " ").title(),
                    color=COLORS.get(mech, "gray"), lw=2, ms=5)
            ax.fill_between(mdf["epsilon"],
                            (mdf["mean"] - mdf["std"].fillna(0)).clip(lower=0),
                            (mdf["mean"] + mdf["std"].fillna(0)).clip(upper=200),
                            alpha=0.12, color=COLORS.get(mech, "gray"))
        ax.set_xscale("log")
        ax.axvline(1.0, color="gray", ls="--", alpha=0.5, label="ε=1.0")
        ax.axhline(10, color="orange", ls=":", alpha=0.6, label="SC1 threshold (10%)")
        ax.set_xlabel("ε (log scale)")
        ax.set_ylabel("Relative Error (%)")
        ax.set_title(qname.replace("_", " ") + " (clipped at 200%)", fontsize=10)
        ax.legend(fontsize=7)
    plt.suptitle("Relative Error vs Privacy Budget (ε)", fontsize=13)
    plt.tight_layout()
    _save(fig, "fig2_error_vs_epsilon.png")


# ── Fig 3: Decision stability vs epsilon ─────────────────────────────────────
def plot_stability(df_stab: pd.DataFrame):
    if df_stab.empty:
        return
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12, 4))
    for mech, mdf in df_stab[df_stab["mechanism"] != "none"].groupby("mechanism"):
        mdf = mdf.sort_values("epsilon")
        c = COLORS.get(mech, "gray")
        ax1.plot(mdf["epsilon"], mdf["threshold_crossing_agreement"], "o-",
                 label=mech.replace("_", " ").title(), color=c, lw=2, ms=6)
        ax2.plot(mdf["epsilon"], mdf["ci_width_95"], "s--",
                 label=mech.replace("_", " ").title(), color=c, lw=2, ms=5)

    ax1.axhline(0.80, color="orange", ls="--", alpha=0.7, label="SC2 threshold (0.8)")
    ax1.set_xscale("log"); ax1.set_xlabel("ε"); ax1.set_ylabel("Stability Score")
    ax1.set_title("Decision Stability vs ε"); ax1.legend(fontsize=8); ax1.set_ylim(0, 1.05)

    ax2.set_xscale("log"); ax2.set_xlabel("ε"); ax2.set_ylabel("95% CI Width")
    ax2.set_title("Uncertainty in Attack Ratio"); ax2.legend(fontsize=8)
    plt.tight_layout()
    _save(fig, "fig3_decision_stability.png")


# ── Fig 4: Privacy-Utility trade-off scatter ─────────────────────────────────
def plot_tradeoff(df_err: pd.DataFrame, df_stab: pd.DataFrame):
    if df_err.empty or df_stab.empty:
        return
    sub_err = (df_err[(df_err["query"] == "q1_count") & (df_err["mechanism"] != "none")]
               .groupby(["mechanism", "epsilon"])["rel_error_pct"].mean().reset_index())
    merged = pd.merge(sub_err, df_stab[["mechanism", "epsilon",
                                         "threshold_crossing_agreement"]],
                      on=["mechanism", "epsilon"], how="inner")
    if merged.empty:
        return
    fig, ax = plt.subplots(figsize=(8, 6))
    for mech, mdf in merged.groupby("mechanism"):
        sc = ax.scatter(mdf["rel_error_pct"], mdf["threshold_crossing_agreement"],
                        c=mdf["epsilon"], cmap="plasma", s=90,
                        edgecolors=COLORS.get(mech, "gray"), linewidths=2,
                        label=mech.replace("_", " ").title(), zorder=5)
    plt.colorbar(sc, ax=ax, label="ε")
    ax.axhline(0.8, color="orange", ls="--", alpha=0.6, label="SC2 (stability≥0.8)")
    ax.axvline(10, color="green", ls=":", alpha=0.6, label="SC1 (error<10%)")
    ax.set_xlabel("Relative Error % (lower=better)")
    ax.set_ylabel("Decision Stability (higher=better)")
    ax.set_title("Privacy-Utility Trade-off\n(color = ε, good region: bottom-left)")
    ax.legend(fontsize=9)
    _save(fig, "fig4_privacy_utility_tradeoff.png")


# ── Fig 5: Ablation per query ─────────────────────────────────────────────────
def plot_ablation(df_abl: pd.DataFrame):
    if df_abl.empty:
        return
    pivot = df_abl.pivot(index="query", columns="mechanism",
                         values="mean_rel_error_pct_at_eps1").fillna(0)
    fig, ax = plt.subplots(figsize=(9, 4))
    pivot.plot(kind="bar", ax=ax, color=[COLORS.get(c, "gray") for c in pivot.columns])
    ax.set_xlabel("Query"); ax.set_ylabel("Mean Relative Error % at ε=1.0")
    ax.set_title("Ablation: Error Contribution per Query (ε=1.0)")
    ax.legend(title="Mechanism", fontsize=8)
    plt.xticks(rotation=30, ha="right")
    plt.tight_layout()
    _save(fig, "fig5_ablation_per_query.png")


def main():
    print("Generating plots...")
    plot_noise_dist()

    err_path  = Path("results/summary/errors_per_run.csv")
    stab_path = Path("results/summary/decision_stability.csv")
    abl_path  = Path("results/summary/ablation_per_query.csv")

    df_err  = pd.read_csv(err_path)  if err_path.exists()  else pd.DataFrame()
    df_stab = pd.read_csv(stab_path) if stab_path.exists() else pd.DataFrame()
    df_abl  = pd.read_csv(abl_path)  if abl_path.exists()  else pd.DataFrame()

    plot_error_vs_epsilon(df_err)
    plot_stability(df_stab)
    plot_tradeoff(df_err, df_stab)
    plot_ablation(df_abl)
    print(f"All plots saved to {OUT}/")


if __name__ == "__main__":
    main()
