"""
mechanisms.py – Laplace, Gaussian, và Adaptive Laplace mechanisms
Ported & adapted from PrivacyLens (MIT licence).

Source: privacylens-main/packages/backend/app/core/dp_engine/mechanisms.py
Changes: removed FastAPI/Pydantic deps; added AdaptiveLaplace variant;
         kept all math identical to original for reproducibility.

Laplace CI half-width multipliers:
  68%: -ln(0.32) ≈ 1.13943
  95%: -ln(0.05) ≈ 2.99573
Gaussian CI z-values: 1.0 / 1.96 / 2.576
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

import numpy as np

# ── CI multipliers (from PrivacyLens mechanisms.py) ─────────────────────────
_CI_68_LAP = -math.log(0.32)   # ≈ 1.13943
_CI_95_LAP = -math.log(0.05)   # ≈ 2.99573
_CI_99_LAP = -math.log(0.01)   # ≈ 4.60517
_Z_68 = 1.0
_Z_95 = 1.96
_Z_99 = 2.576


# ── Noise metadata ────────────────────────────────────────────────────────────

@dataclass
class NoiseMetadata:
    """Per-column noise characterisation returned with every query result."""
    mechanism: str          # "laplace" | "gaussian" | "adaptive_laplace"
    noise_scale: float      # b (Laplace scale) or σ (Gaussian std-dev)
    sensitivity: float      # Δf used
    ci_half_width_68: float
    ci_half_width_95: float
    signal_to_noise_ratio: float
    noise_dominates: bool


# ── Laplace mechanism (pure ε-DP) ────────────────────────────────────────────
# Identical math to PrivacyLens laplace_mechanism(); added metadata helper.

def laplace_mechanism(
    true_value: float,
    sensitivity: float,
    epsilon: float,
    rng: np.random.Generator,
) -> tuple[float, NoiseMetadata]:
    """Add Laplace(0, sensitivity/epsilon) noise. Returns (noisy, meta)."""
    if epsilon <= 0:
        raise ValueError(f"epsilon must be > 0, got {epsilon}")
    if sensitivity < 0:
        raise ValueError(f"sensitivity must be >= 0, got {sensitivity}")
    scale = sensitivity / epsilon
    noisy = true_value + float(rng.laplace(loc=0.0, scale=scale))
    abs_val = abs(true_value)
    snr = abs_val / scale if scale > 0 else float("inf")
    meta = NoiseMetadata(
        mechanism="laplace",
        noise_scale=scale,
        sensitivity=sensitivity,
        ci_half_width_68=_CI_68_LAP * scale,
        ci_half_width_95=_CI_95_LAP * scale,
        signal_to_noise_ratio=snr,
        noise_dominates=(scale >= abs_val),
    )
    return noisy, meta


# ── Gaussian mechanism (approximate (ε,δ)-DP) ────────────────────────────────
# σ formula from PrivacyLens gaussian_sigma():  σ = Δ·sqrt(2·ln(1.25/δ))/ε

def _gaussian_sigma(sensitivity: float, epsilon: float, delta: float) -> float:
    """Analytic Gaussian σ (non-optimal classical bound, same as PrivacyLens)."""
    if not (0.0 < delta < 1.0):
        raise ValueError(f"delta must be in (0,1), got {delta}")
    return sensitivity * math.sqrt(2.0 * math.log(1.25 / delta)) / epsilon


def gaussian_mechanism(
    true_value: float,
    sensitivity: float,
    epsilon: float,
    delta: float,
    rng: np.random.Generator,
) -> tuple[float, NoiseMetadata]:
    """Add N(0, σ²) noise for (ε,δ)-DP. Returns (noisy, meta)."""
    if epsilon <= 0:
        raise ValueError(f"epsilon must be > 0, got {epsilon}")
    sigma = _gaussian_sigma(sensitivity, epsilon, delta)
    noisy = true_value + float(rng.normal(loc=0.0, scale=sigma))
    abs_val = abs(true_value)
    snr = abs_val / sigma if sigma > 0 else float("inf")
    meta = NoiseMetadata(
        mechanism="gaussian",
        noise_scale=sigma,
        sensitivity=sensitivity,
        ci_half_width_68=_Z_68 * sigma,
        ci_half_width_95=_Z_95 * sigma,
        signal_to_noise_ratio=snr,
        noise_dominates=(sigma >= abs_val),
    )
    return noisy, meta


# ── Adaptive Laplace variant (OUR CONTRIBUTION) ──────────────────────────────
# Not in PrivacyLens. Splits epsilon: ε_clip for DP quantile clipping,
# ε_query for the Laplace query. Tighter sensitivity → lower noise at same ε.
# Reference: Andrew et al. (2021) "Differentially Private Learning with
# Adaptive Clipping". We use a simpler version: DP quantile via Laplace on
# the empirical quantile.

def adaptive_laplace_mechanism(
    values: np.ndarray,
    epsilon: float,
    clip_quantile: float,
    rng: np.random.Generator,
    epsilon_split: float = 0.5,
) -> tuple[float, NoiseMetadata]:
    """
    Adaptive Laplace for SUM queries: estimate clip bound with ε_clip,
    then add Laplace noise with sensitivity = 2 * clip_bound.

    Args:
        values:         1-D array of raw values for one group.
        epsilon:        Total privacy budget for this query.
        clip_quantile:  Quantile used for automatic sensitivity estimation (0–1).
        rng:            Seeded NumPy Generator.
        epsilon_split:  Fraction of epsilon reserved for clip estimation.

    Returns: (noisy_sum, NoiseMetadata)
    """
    if not 0 < epsilon_split < 1:
        raise ValueError("epsilon_split must be in (0,1)")

    eps_clip = epsilon * epsilon_split
    eps_query = epsilon * (1.0 - epsilon_split)

    # DP quantile estimate for the clip bound
    true_q = float(np.quantile(np.abs(values), clip_quantile))
    data_range = float(np.abs(values).max()) - float(np.abs(values).min())
    data_range = max(data_range, 1e-6)
    clip_scale = data_range / eps_clip
    noisy_q = true_q + float(rng.laplace(0.0, clip_scale))
    clip_bound = max(abs(noisy_q), 1e-6)

    # Clip and sum
    clipped = np.clip(values, -clip_bound, clip_bound)
    true_sum = float(clipped.sum())

    # Sensitivity of sum after clipping = 2 * clip_bound (add/remove 1 record)
    adaptive_sens = 2.0 * clip_bound
    query_scale = adaptive_sens / eps_query
    noisy_sum = true_sum + float(rng.laplace(0.0, query_scale))

    abs_val = abs(true_sum)
    snr = abs_val / query_scale if query_scale > 0 else float("inf")
    meta = NoiseMetadata(
        mechanism="adaptive_laplace",
        noise_scale=query_scale,
        sensitivity=adaptive_sens,
        ci_half_width_68=_CI_68_LAP * query_scale,
        ci_half_width_95=_CI_95_LAP * query_scale,
        signal_to_noise_ratio=snr,
        noise_dominates=(query_scale >= abs_val),
    )
    return noisy_sum, meta


# ── Noisy suppression threshold (from PrivacyLens suppression.py) ────────────

def should_suppress(
    true_count: int,
    min_group_size: int,
    rng: np.random.Generator,
    epsilon_test: float = 0.5,
) -> bool:
    """Return True if group should be suppressed (too small).
    Adds Laplace noise so the exact threshold is not leaked.
    Ported verbatim from PrivacyLens suppression.py."""
    if epsilon_test <= 0:
        raise ValueError("epsilon_test must be positive")
    noise_scale = 1.0 / epsilon_test
    return (true_count + float(rng.laplace(0.0, noise_scale))) < min_group_size
