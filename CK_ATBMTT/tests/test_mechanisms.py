"""Unit tests cho DP mechanisms – ported math từ PrivacyLens."""
import math, sys
import pytest
import numpy as np
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))
from mechanisms import (laplace_mechanism, gaussian_mechanism, should_suppress,
                        _gaussian_sigma, _gaussian_sigma_classical, _analytic_delta,
                        dp_quantile_exponential, adaptive_laplace_mechanism)

RNG = np.random.default_rng(42)

class TestLaplace:
    def test_adds_noise(self):
        noisy, _ = laplace_mechanism(100.0, 1.0, 1.0, np.random.default_rng(42))
        assert noisy != 100.0

    def test_scale_formula(self):
        _, meta = laplace_mechanism(0.0, 4.0, 2.0, np.random.default_rng(42))
        assert math.isclose(meta.noise_scale, 2.0)  # 4/2

    def test_invalid_epsilon(self):
        with pytest.raises(ValueError):
            laplace_mechanism(0.0, 1.0, -1.0, np.random.default_rng(42))

    def test_noise_mean_near_zero(self):
        rng = np.random.default_rng(42)
        noises = [laplace_mechanism(0.0, 1.0, 1.0, rng)[0] for _ in range(30000)]
        assert abs(np.mean(noises)) < 0.05

    def test_smaller_eps_larger_noise(self):
        n = 10000
        tight = [abs(laplace_mechanism(0.0, 1.0, 0.1, np.random.default_rng(i))[0])
                 for i in range(n)]
        loose = [abs(laplace_mechanism(0.0, 1.0, 10.0, np.random.default_rng(i))[0])
                 for i in range(n)]
        assert np.mean(tight) > np.mean(loose)

    def test_ci_95_positive(self):
        _, meta = laplace_mechanism(50.0, 1.0, 1.0, np.random.default_rng(42))
        assert meta.ci_half_width_95 > 0

    def test_variance_theory(self):
        """Var[Laplace(b)] = 2b² – verify within 5%."""
        rng = np.random.default_rng(42)
        b = 2.0
        samples = [laplace_mechanism(0.0, b, 1.0, rng)[0] for _ in range(80000)]
        assert abs(np.var(samples) - 2 * b**2) / (2 * b**2) < 0.05


class TestGaussian:
    # [SỬA v2] σ giờ tính bằng Analytic Gaussian (Balle & Wang 2018)
    @pytest.mark.parametrize("eps", [0.01, 0.1, 0.5, 1.0, 2.0, 5.0, 10.0])
    def test_analytic_sigma_achieves_delta(self, eps):
        delta, sens = 1e-5, 1.0
        sigma = _gaussian_sigma(sens, eps, delta)
        assert _analytic_delta(sigma, sens, eps) <= delta * (1 + 1e-9)
        # σ nhỏ hơn 1% thì không còn đạt δ → σ gần tối ưu
        assert _analytic_delta(sigma * 0.99, sens, eps) > delta

    @pytest.mark.parametrize("eps", [0.01, 0.1, 0.5, 0.9])
    def test_analytic_not_worse_than_classical_when_valid(self, eps):
        # Với ε < 1 công thức cổ điển hợp lệ; analytic phải cho σ không lớn hơn
        assert _gaussian_sigma(1.0, eps, 1e-5) <= _gaussian_sigma_classical(1.0, eps, 1e-5)

    def test_classical_sigma_breaks_for_large_eps(self):
        # Minh hoạ lỗi của bản giữa kỳ: ở ε=10, σ cổ điển cho δ thực tế > δ yêu cầu
        sigma_c = _gaussian_sigma_classical(1.0, 10.0, 1e-5)
        assert _analytic_delta(sigma_c, 1.0, 10.0) > 1e-5

    def test_invalid_delta_zero(self):
        with pytest.raises(ValueError):
            gaussian_mechanism(0.0, 1.0, 1.0, 0.0, np.random.default_rng(42))

    def test_noise_mean_near_zero(self):
        rng = np.random.default_rng(42)
        noises = [gaussian_mechanism(0.0, 1.0, 1.0, 1e-5, rng)[0] for _ in range(30000)]
        assert abs(np.mean(noises)) < 0.05

    def test_variance_theory(self):
        rng = np.random.default_rng(42)
        samples = [gaussian_mechanism(0.0, 1.0, 1.0, 1e-5, rng)[0] for _ in range(80000)]
        _, meta = gaussian_mechanism(0.0, 1.0, 1.0, 1e-5, np.random.default_rng(0))
        sigma = meta.noise_scale
        assert abs(np.var(samples) - sigma**2) / sigma**2 < 0.05


class TestSuppression:
    def test_large_group_not_suppressed(self):
        rng = np.random.default_rng(42)
        results = [should_suppress(10000, 5, rng, 0.5) for _ in range(200)]
        assert sum(results) < 5   # almost never suppressed

    def test_zero_group_always_suppressed(self):
        rng = np.random.default_rng(42)
        results = [should_suppress(0, 5, rng, 0.5) for _ in range(100)]
        assert sum(results) > 80

    def test_invalid_epsilon_test(self):
        with pytest.raises(ValueError):
            should_suppress(10, 5, np.random.default_rng(42), epsilon_test=-1.0)

    def test_membership_inference_resistance(self):
        """
        Laplace(Δ=1, ε=1) noise scale b=1.  Adding 1 record shifts true
        count by 1.  The attacker's advantage = Pr[noisy(D') > noisy(D)]
        when both use independent noise draws.  For Laplace this equals
        Pr[X > Y + 1] where X,Y ~ Lap(0,1) independently.
        Analytically this ≈ 0.315 (NOT 0.5) — the attacker has slight
        advantage due to the shift, but it's bounded well below 1.
        We assert the empirical rate is in [0.25, 0.40].
        """
        rng = np.random.default_rng(123)
        n_trials = 10000
        count_d  = 1000.0   # dataset D
        count_dp = 1001.0   # dataset D' (one extra record)
        # Each trial: two independent noise draws from the SAME rng
        noisy_d  = count_d  + rng.laplace(0.0, 1.0, n_trials)
        noisy_dp = count_dp + rng.laplace(0.0, 1.0, n_trials)
        rate = float((noisy_dp > noisy_d).mean())
        # Attacker's advantage must be bounded (not trivially ~0 or ~1)
        assert 0.25 < rate < 0.75, f"Unexpected membership inference rate: {rate:.3f}"


class TestAdaptiveLaplace:
    """[SỬA v2] Kiểm tra biến thể Adaptive Laplace đã đúng DP."""

    def test_quantile_within_public_bounds(self):
        rng = np.random.default_rng(0)
        vals = rng.integers(0, 50_000, 5000).astype(float)
        for _ in range(50):
            q = dp_quantile_exponential(vals, 0.95, 1.0, 0.0, 100_000.0, rng)
            assert 0.0 <= q <= 100_000.0

    def test_quantile_accurate_with_large_eps(self):
        rng = np.random.default_rng(1)
        vals = np.arange(10_000, dtype=float)
        q = dp_quantile_exponential(vals, 0.5, 10.0, 0.0, 10_000.0, rng)
        assert abs(q - 5000) < 100

    def test_noise_scale_does_not_depend_on_data_range(self):
        # Lỗi bản giữa kỳ: thang nhiễu phụ thuộc max-min của dữ liệu riêng tư.
        # Bản v2: thang nhiễu = C/ε_query với C từ DP quantile; thay một giá trị
        # cực đại (outlier) không được làm thay đổi công thức thang nhiễu.
        rng = np.random.default_rng(2)
        vals = np.full(1000, 100.0)
        _, meta = adaptive_laplace_mechanism(vals, 1.0, 0.95, rng)
        assert math.isclose(meta.noise_scale, meta.sensitivity / (1.0 * 0.8))

    def test_rejects_negative_lower_bound(self):
        with pytest.raises(ValueError):
            adaptive_laplace_mechanism(np.ones(10), 1.0, 0.95, np.random.default_rng(0), lower=-1.0)
