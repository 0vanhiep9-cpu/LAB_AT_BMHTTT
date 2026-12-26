"""Unit + integration tests cho queries và budget ledger."""
import sys, pytest
import numpy as np
import pandas as pd
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))
from dataset import generate, temporal_split
from queries import q1_alert_count, q4_attack_ratio, run_all_queries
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
