"""Unit + integration tests cho queries và budget ledger."""
import sys, math, pytest
import numpy as np
import pandas as pd
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))
from dataset import generate, temporal_split
from queries import q1_alert_count, q2_avg_severity, q3_total_bytes, q4_attack_ratio, run_all_queries
from budget import PrivacyBudgetLedger, BudgetExhaustedError

SEED = 42

@pytest.fixture(scope="module")
def df_small():
    return generate(n=2000, seed=SEED)

@pytest.fixture(scope="module")
def df_train(df_small):
    train, _ = temporal_split(df_small, 0.7)
    return train


class TestQ1:
    def test_no_negative_counts(self, df_train):
        rng = np.random.default_rng(SEED)
        r = q1_alert_count(df_train, "laplace", 1.0, 1e-5, rng)
        for v in r.groups.values():
            if v is not None:
                assert v >= 0.0

    def test_baseline_exact(self, df_train):
        rng = np.random.default_rng(SEED)
        r = q1_alert_count(df_train, "none", 1.0, 0, rng)
        for cat, v in r.groups.items():
            if v is not None:
                assert abs(v - r.true_values[cat]) < 1e-9

    def test_suppressed_groups_are_none(self, df_train):
        rng = np.random.default_rng(SEED)
        r = q1_alert_count(df_train, "laplace", 0.1, 0, rng, min_group_size=99999)
        assert all(v is None for v in r.groups.values())

    def test_gaussian_runs(self, df_train):
        rng = np.random.default_rng(SEED)
        r = q1_alert_count(df_train, "gaussian", 1.0, 1e-5, rng)
        assert r.mechanism == "gaussian"

    def test_unknown_mechanism_raises(self, df_train):
        rng = np.random.default_rng(SEED)
        with pytest.raises(ValueError):
            q1_alert_count(df_train, "unknown_mech", 1.0, 0, rng)


class TestQ4:
    def test_ratio_in_range(self, df_train):
        rng = np.random.default_rng(SEED)
        r = q4_attack_ratio(df_train, "laplace", 1.0, 0, rng)
        assert 0.0 <= r.groups["attack_ratio"] <= 1.0

    def test_all_normal_gives_zero(self, df_train):
        df_n = df_train.copy(); df_n["Label"] = 0
        rng = np.random.default_rng(SEED)
        r = q4_attack_ratio(df_n, "none", 1.0, 0, rng)
        assert r.groups["attack_ratio"] == pytest.approx(0.0)

    def test_all_attack_gives_one(self, df_train):
        df_a = df_train.copy(); df_a["Label"] = 1
        rng = np.random.default_rng(SEED)
        r = q4_attack_ratio(df_a, "none", 1.0, 0, rng)
        assert r.groups["attack_ratio"] == pytest.approx(1.0)


class TestRunAllQueries:
    def test_all_four_present(self, df_train):
        rng = np.random.default_rng(SEED)
        res = run_all_queries(df_train, "laplace", 1.0, 1e-5, rng)
        for k in ["q1_count", "q2_severity", "q3_bytes", "q4_ratio"]:
            assert k in res

    def test_reproducible_with_same_seed(self, df_train):
        r1 = run_all_queries(df_train, "laplace", 1.0, 0,
                             np.random.default_rng(SEED))
        r2 = run_all_queries(df_train, "laplace", 1.0, 0,
                             np.random.default_rng(SEED))
        v1 = r1["q4_ratio"].groups["attack_ratio"]
        v2 = r2["q4_ratio"].groups["attack_ratio"]
        assert v1 == pytest.approx(v2, abs=1e-10)


class TestDataset:
    def test_temporal_no_leakage(self, df_small):
        train, test = temporal_split(df_small, 0.7)
        assert train["Stime"].max() <= test["Stime"].min()

    def test_deterministic(self):
        df1 = generate(n=500, seed=42)
        df2 = generate(n=500, seed=42)
        pd.testing.assert_frame_equal(df1, df2)

    def test_label_column_binary(self, df_small):
        assert set(df_small["Label"].unique()).issubset({0, 1})


class TestBudgetLedger:
    def test_reserve_commit(self):
        ledger = PrivacyBudgetLedger({"ds": 5.0})
        ledger.reserve("ds", "q1", 1.0)
        ledger.commit("q1")
        snap = ledger.snapshot("ds")
        assert snap["consumed"] == pytest.approx(1.0)

    def test_exhausted(self):
        ledger = PrivacyBudgetLedger({"ds": 0.5})
        with pytest.raises(BudgetExhaustedError):
            ledger.reserve("ds", "q1", 1.0)

    def test_rollback_releases(self):
        ledger = PrivacyBudgetLedger({"ds": 2.0})
        ledger.reserve("ds", "q1", 1.0)
        ledger.rollback("q1")
        snap = ledger.snapshot("ds")
        assert snap["consumed"] == pytest.approx(0.0)
        assert snap["remaining"] == pytest.approx(2.0)

    def test_idempotent_reserve(self):
        ledger = PrivacyBudgetLedger({"ds": 5.0})
        ledger.reserve("ds", "q1", 1.0)
        ledger.reserve("ds", "q1", 1.0)   # second call – no-op
        snap = ledger.snapshot("ds")
        assert snap["reserved"] == pytest.approx(1.0)


class TestV2Fixes:
    """[SỬA v2] Hồi quy cho các lỗi của bản giữa kỳ."""

    def test_small_epsilons_give_different_errors(self, df_train):
        # Lỗi 1: ε ≤ 0.5 từng bị ép thành 1e-6 nên cho kết quả giống hệt nhau
        errs = []
        for eps in [0.01, 0.1, 0.5]:
            r = q1_alert_count(df_train, "laplace", eps, 1e-5, np.random.default_rng(7))
            errs.append(sum(abs(r.groups[c] - r.true_values[c]) for c in r.groups if r.groups[c] is not None))
        assert errs[0] > errs[1] > errs[2]

    def test_ledger_matches_four_queries(self, df_train):
        eps = 0.5
        ledger = PrivacyBudgetLedger({"alerts": 4 * eps})
        run_all_queries(df_train, "laplace", eps, 1e-5, np.random.default_rng(0), ledger=ledger)
        snap = ledger.snapshot("alerts")
        assert math.isclose(snap["consumed"], 4 * eps)

    def test_ratio_noise_scale_independent_of_n(self, df_train):
        # Lỗi 4: thang nhiễu không được phụ thuộc số bản ghi thật
        r1 = q4_attack_ratio(df_train, "laplace", 1.0, 1e-5, np.random.default_rng(0))
        r2 = q4_attack_ratio(df_train.iloc[: len(df_train) // 2], "laplace", 1.0, 1e-5, np.random.default_rng(0))
        assert r1.noise_meta["attack_ratio"].noise_scale == r2.noise_meta["attack_ratio"].noise_scale

    def test_avg_severity_in_range(self, df_train):
        for mech in ["laplace", "gaussian", "adaptive_laplace"]:
            r = q2_avg_severity(df_train, mech, 0.1, 1e-5, np.random.default_rng(3))
            assert all(0.0 <= v <= 1.0 for v in r.groups.values() if v is not None)

    def test_adaptive_q3_runs(self, df_train):
        r = q3_total_bytes(df_train, "adaptive_laplace", 1.0, 1e-5, np.random.default_rng(3))
        assert all(v >= 0 for v in r.groups.values())


class TestRealLoader:
    """[THÊM v2] Kiểm tra bộ nạp UNSW-NB15 thật trên file giả cùng định dạng."""

    def test_load_real_unsw_schema(self, tmp_path):
        from dataset import load_real_unsw, UNSW_COLUMNS
        rows = []
        for i in range(30):
            r = {c: 0 for c in UNSW_COLUMNS}
            r.update({"srcip": "1.1.1.1", "proto": "tcp", "service": "-", "dur": 0.5,
                      "sbytes": 1000 * i, "dbytes": 10, "Stime": 1421927400 + i,
                      "attack_cat": "" if i % 2 else " Backdoor ", "Label": i % 2 == 0})
            rows.append(r)
        df = pd.DataFrame(rows, columns=UNSW_COLUMNS)
        df["Label"] = df["Label"].astype(int)
        pd.concat([df, df.head(5)]).to_csv(tmp_path / "UNSW-NB15_1.csv", header=False, index=False)
        out, info = load_real_unsw(str(tmp_path))
        assert info["rows_raw"] == 35 and info["rows_after_dedup"] == 30
        assert set(out["attack_cat"]) == {"Normal", "Backdoors"}
        assert out["Stime"].is_monotonic_increasing
        assert {"sbytes_clipped", "severity_score", "hour_of_day"} <= set(out.columns)
