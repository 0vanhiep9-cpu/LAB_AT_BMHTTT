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

import functools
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
# [SỬA v2] Bản giữa kỳ dùng công thức cổ điển σ = Δ·sqrt(2·ln(1.25/δ))/ε cho MỌI ε,
# nhưng công thức này chỉ được chứng minh đúng khi ε < 1 (Dwork & Roth 2014, Thm A.1).
# Bản v2 dùng Analytic Gaussian (Balle & Wang, ICML 2018): tìm σ nhỏ nhất thoả
#   Φ(Δ/(2σ) − εσ/Δ) − e^ε · Φ(−Δ/(2σ) − εσ/Δ) ≤ δ
# Điều kiện này là điều kiện cần và đủ, nên đúng với mọi ε > 0 và cho σ nhỏ hơn.

def _gaussian_sigma_classical(sensitivity: float, epsilon: float, delta: float) -> float:
    """Công thức cổ điển (chỉ hợp lệ khi epsilon < 1). Giữ lại để so sánh trong báo cáo."""
    if not (0.0 < delta < 1.0):
        raise ValueError(f"delta must be in (0,1), got {delta}")
    return sensitivity * math.sqrt(2.0 * math.log(1.25 / delta)) / epsilon


def _analytic_delta(sigma: float, sensitivity: float, epsilon: float) -> float:
    """δ thực tế mà cơ chế Gaussian với độ lệch chuẩn sigma đạt được (Balle & Wang 2018, Thm 8)."""
    from scipy.stats import norm
    a = sensitivity / (2.0 * sigma)
    b = epsilon * sigma / sensitivity
    # Dùng logcdf để tránh tràn số khi epsilon lớn: e^ε·Φ(x) = exp(ε + logΦ(x))
    return float(norm.cdf(a - b) - math.exp(epsilon + norm.logcdf(-a - b)))


@functools.lru_cache(maxsize=4096)
def _gaussian_sigma(sensitivity: float, epsilon: float, delta: float) -> float:
    """σ nhỏ nhất đạt (ε,δ)-DP theo Analytic Gaussian, tìm bằng chia đôi (bisection)."""
    if epsilon <= 0:
        raise ValueError(f"epsilon must be > 0, got {epsilon}")
    if not (0.0 < delta < 1.0):
        raise ValueError(f"delta must be in (0,1), got {delta}")
    if sensitivity <= 0:
        raise ValueError(f"sensitivity must be > 0, got {sensitivity}")
    lo, hi = 1e-12 * sensitivity, sensitivity
    while _analytic_delta(hi, sensitivity, epsilon) > delta:   # mở rộng cận trên
        hi *= 2.0
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if _analytic_delta(mid, sensitivity, epsilon) > delta:
            lo = mid
        else:
            hi = mid
        if hi - lo <= 1e-12 * hi:
            break
    return hi   # luôn trả cận trên để bảo đảm δ thực tế ≤ δ yêu cầu


def gaussian_mechanism(
    true_value: float,
    sensitivity: float,
    epsilon: float,
    delta: float,
    rng: np.random.Generator,
) -> tuple[float, NoiseMetadata]:
    """Add N(0, σ²) noise for (ε,δ)-DP, σ từ Analytic Gaussian. Returns (noisy, meta)."""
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
# [SỬA v2] Bản giữa kỳ KHÔNG thoả DP: thang nhiễu của bước ước lượng quantile dùng
# max−min tính từ chính dữ liệu riêng tư, và thêm nhiễu Laplace vào quantile thực
# (độ nhạy của quantile không bị chặn bởi giá trị đó). Ngoài ra độ nhạy của tổng sau
# clip được tính 2·C, trong khi với quan hệ thêm/bớt 1 bản ghi và giá trị ≥ 0 thì là C.
#
# Bản v2:
#   1. Clip mọi giá trị vào khoảng CÔNG KHAI [lower, upper] (từ SECURITY_BOUNDS).
#   2. Ước lượng quantile bằng Exponential Mechanism (Smith 2011), dùng ε_clip.
#      Đây là cách ước lượng quantile có DP chuẩn; độ nhạy của hàm utility bằng 1.
#   3. Clip theo ngưỡng C vừa ước lượng, cộng Laplace(C/ε_query) vào tổng.
#   Tổng ngân sách = ε_clip + ε_query = ε (composition tuần tự).

def dp_quantile_exponential(
    values: np.ndarray,
    q: float,
    epsilon: float,
    lower: float,
    upper: float,
    rng: np.random.Generator,
) -> float:
    """Quantile thứ q có ε-DP bằng Exponential Mechanism (Smith 2011).

    Sắp xếp các giá trị đã clip, thêm hai đầu mút công khai lower/upper, tạo n+1 khoảng.
    Khoảng i có utility u_i = −|i − q·n| (độ nhạy 1) và được chọn với xác suất
    ∝ độ_dài_khoảng · exp(ε·u_i/2). Kết quả là một điểm ngẫu nhiên đều trong khoảng đó.
    """
    if epsilon <= 0:
        raise ValueError("epsilon must be > 0")
    if not 0.0 <= q <= 1.0:
        raise ValueError("q must be in [0,1]")
    x = np.sort(np.clip(np.asarray(values, dtype=float), lower, upper))
    n = len(x)
    edges = np.concatenate(([lower], x, [upper]))
    widths = np.diff(edges)                       # n+1 khoảng
    idx = np.arange(n + 1)
    utility = -np.abs(idx - q * n)
    with np.errstate(divide="ignore"):
        log_w = np.log(widths) + epsilon * utility / 2.0
    log_w -= np.max(log_w[np.isfinite(log_w)])
    probs = np.exp(log_w)
    probs[~np.isfinite(probs)] = 0.0
    probs /= probs.sum()
    k = rng.choice(n + 1, p=probs)
    return float(rng.uniform(edges[k], edges[k + 1]))


def adaptive_laplace_mechanism(
    values: np.ndarray,
    epsilon: float,
    clip_quantile: float,
    rng: np.random.Generator,
    epsilon_split: float = 0.2,
    lower: float = 0.0,
    upper: float = 100_000.0,
) -> tuple[float, NoiseMetadata]:
    """
    Adaptive Laplace cho truy vấn SUM của giá trị không âm.

    Args:
        values:         Giá trị thô của một nhóm.
        epsilon:        Tổng ngân sách cho truy vấn này.
        clip_quantile:  Quantile dùng làm ngưỡng clip (0–1).
        rng:            NumPy Generator có seed.
        epsilon_split:  Tỷ lệ ε dành cho ước lượng ngưỡng clip.
        lower, upper:   Khoảng giá trị CÔNG KHAI (không lấy từ dữ liệu).

    Returns: (noisy_sum, NoiseMetadata)
    """
    if not 0 < epsilon_split < 1:
        raise ValueError("epsilon_split must be in (0,1)")
    if lower < 0:
        raise ValueError("adaptive_laplace chỉ hỗ trợ giá trị không âm (lower >= 0)")

    eps_clip = epsilon * epsilon_split
    eps_query = epsilon * (1.0 - epsilon_split)

    bounded = np.clip(np.asarray(values, dtype=float), lower, upper)
    clip_bound = dp_quantile_exponential(bounded, clip_quantile, eps_clip, lower, upper, rng)
    clip_bound = max(clip_bound, 1.0)             # tránh ngưỡng 0 (hằng số công khai)

    clipped = np.clip(bounded, 0.0, clip_bound)
    true_sum = float(clipped.sum())

    # Thêm/bớt một bản ghi trong [0, C] làm tổng thay đổi tối đa C
    adaptive_sens = clip_bound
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
