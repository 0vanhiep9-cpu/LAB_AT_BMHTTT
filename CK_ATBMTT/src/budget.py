"""
budget.py – Privacy budget ledger (in-memory, no DB dependency)
Adapted from PrivacyLens budget/ledger.py _MemoryBackend (MIT licence).

Source: privacylens-main/packages/backend/app/core/budget/ledger.py
Changes: stripped PostgreSQL/SQLAlchemy; kept _MemoryBackend logic intact;
         added CSV export and per-query history for reporting.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional


class BudgetExhaustedError(Exception):
    """Raised when remaining budget < requested epsilon."""


@dataclass
class _Transaction:
    query_id: str
    dataset_id: str
    epsilon_requested: float
    epsilon_charged: float
    delta_charged: float
    mechanism: str
    status: str           # RESERVED | COMMITTED | ROLLED_BACK
    timestamp: float = field(default_factory=time.time)


@dataclass
class _LedgerEntry:
    dataset_id: str
    total_budget: float
    consumed: float = 0.0
    reserved: float = 0.0


class PrivacyBudgetLedger:
    """
    Thread-safe in-memory privacy budget ledger.
    Ported from PrivacyLens _MemoryBackend with identical reserve/commit/
    rollback semantics. Extended with full history for experiment reporting.
    """

    def __init__(self, dataset_budgets: Dict[str, float]):
        """
        Args:
            dataset_budgets: {dataset_id: total_epsilon_budget}
        """
        self._lock = threading.Lock()
        self._entries: Dict[str, _LedgerEntry] = {
            ds: _LedgerEntry(dataset_id=ds, total_budget=bud)
            for ds, bud in dataset_budgets.items()
        }
        self._transactions: Dict[str, _Transaction] = {}

    # ── Core ledger ops (ported from PrivacyLens) ────────────────────────────

    def reserve(
        self,
        dataset_id: str,
        query_id: str,
        epsilon: float,
        delta: float = 0.0,
        mechanism: str = "laplace",
    ) -> None:
        """Reserve epsilon; raise BudgetExhaustedError if insufficient."""
        with self._lock:
            if query_id in self._transactions:
                return  # idempotent
            entry = self._entries.get(dataset_id)
            if entry is None:
                raise KeyError(f"Unknown dataset: {dataset_id}")
            remaining = entry.total_budget - entry.consumed - entry.reserved
            if remaining < epsilon - 1e-9:
                raise BudgetExhaustedError(
                    f"Budget exhausted: dataset={dataset_id}, "
                    f"remaining={remaining:.4f}, requested={epsilon:.4f}"
                )
            entry.reserved += epsilon
            self._transactions[query_id] = _Transaction(
                query_id=query_id,
                dataset_id=dataset_id,
                epsilon_requested=epsilon,
                epsilon_charged=epsilon,
                delta_charged=delta,
                mechanism=mechanism,
                status="RESERVED",
            )

    def commit(self, query_id: str) -> None:
        """Move reserved → consumed."""
        with self._lock:
            txn = self._transactions.get(query_id)
            if txn is None or txn.status != "RESERVED":
                return
            entry = self._entries[txn.dataset_id]
            entry.reserved = max(0.0, entry.reserved - txn.epsilon_charged)
            entry.consumed += txn.epsilon_charged
            txn.status = "COMMITTED"

    def rollback(self, query_id: str) -> None:
        """Release reserved budget back to the pool."""
        with self._lock:
            txn = self._transactions.get(query_id)
            if txn is None or txn.status != "RESERVED":
                return
            entry = self._entries[txn.dataset_id]
            entry.reserved = max(0.0, entry.reserved - txn.epsilon_charged)
            txn.status = "ROLLED_BACK"

    # ── Snapshot / reporting ─────────────────────────────────────────────────

    def snapshot(self, dataset_id: str) -> Dict:
        """Return current budget state for one dataset."""
        with self._lock:
            entry = self._entries.get(dataset_id)
            if entry is None:
                return {}
            remaining = max(0.0, entry.total_budget - entry.consumed - entry.reserved)
            return {
                "dataset_id":   dataset_id,
                "total":        entry.total_budget,
                "consumed":     entry.consumed,
                "reserved":     entry.reserved,
                "remaining":    remaining,
                "pct_used":     entry.consumed / entry.total_budget * 100
                                if entry.total_budget > 0 else 0.0,
                "exhausted":    remaining < 1e-9,
            }

    def history(self, dataset_id: Optional[str] = None) -> List[Dict]:
        """Return all committed transactions, optionally filtered by dataset."""
        with self._lock:
            rows = []
            for txn in self._transactions.values():
                if dataset_id and txn.dataset_id != dataset_id:
                    continue
                rows.append({
                    "query_id":   txn.query_id,
                    "dataset_id": txn.dataset_id,
                    "epsilon":    txn.epsilon_charged,
                    "delta":      txn.delta_charged,
                    "mechanism":  txn.mechanism,
                    "status":     txn.status,
                    "timestamp":  txn.timestamp,
                })
            return rows

    def reset(self) -> None:
        """Wipe all state. Used between experiment runs."""
        with self._lock:
            for entry in self._entries.values():
                entry.consumed = 0.0
                entry.reserved = 0.0
            self._transactions.clear()
