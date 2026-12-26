"""
sensitivity.py – Sensitivity definitions for security-alert queries
Adapted from PrivacyLens sensitivity.py (MIT licence).

Source: privacylens-main/packages/backend/app/core/dp_engine/sensitivity.py
Changes: added security-domain queries (alert_count, attack_ratio, severity).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class ColumnBounds:
    """Min/max bounds for a numeric column used to compute L1 sensitivity."""
    configured_min: float
    configured_max: float

    @property
    def span(self) -> float:
        return self.configured_max - self.configured_min


# ── Sensitivity functions (ported from PrivacyLens) ──────────────────────────

def count_sensitivity() -> float:
    """L1 sensitivity of COUNT(*) = 1.
    Ported verbatim from PrivacyLens sensitivity.py."""
    return 1.0


def sum_sensitivity(bounds: ColumnBounds) -> float:
    """L1 sensitivity of SUM(col) = max - min (after clamping).
    Ported verbatim from PrivacyLens sensitivity.py."""
    return bounds.span


def avg_sensitivity(bounds: ColumnBounds, group_size: int) -> float:
    # [SỬA v2] KHÔNG còn dùng trong queries.py: group_size là dữ liệu riêng tư.
    # Giữ lại để so sánh/giải thích trong báo cáo.
    """L1 sensitivity of AVG(col) per group = (max-min) / n.
    Ported verbatim from PrivacyLens sensitivity.py."""
    n = max(1, group_size)
    return bounds.span / n


# ── Additional sensitivity functions for security domain (OUR CONTRIBUTION) ──

def proportion_sensitivity(n: int) -> float:
    # [SỬA v2] KHÔNG còn dùng trong queries.py: n là dữ liệu riêng tư.
    """L1 sensitivity of PROPORTION = 1/n.
    Adding/removing 1 record changes the proportion by at most 1/n."""
    return 1.0 / max(1, n)


def histogram_sensitivity() -> float:
    """L1 sensitivity of a histogram bin count = 1 (same as COUNT)."""
    return 1.0


# ── Pre-defined bounds for UNSW-NB15 / synthetic security dataset ────────────

SECURITY_BOUNDS = {
    "sbytes":         ColumnBounds(0.0, 100_000.0),   # source bytes clipped
    "dbytes":         ColumnBounds(0.0, 100_000.0),   # dest bytes clipped
    "dur":            ColumnBounds(0.0, 100.0),         # duration seconds
    "severity_score": ColumnBounds(0.0, 1.0),           # normalised [0,1]
    "sport":          ColumnBounds(0.0, 65535.0),
    "dsport":         ColumnBounds(0.0, 65535.0),
}
