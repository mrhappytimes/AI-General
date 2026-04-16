"""In-process hard budget cap.

Call `assert_budget(estimated_cost)` before every LLM/API call. If the day's
ledger plus the estimate would exceed the configured cap, the call raises
BudgetExceeded — the action_logger writes a status='blocked' row so the
breach is visible in metrics but no spend occurs.

Defense in depth:
 1. This in-process check (fast, local).
 2. Per-minute rate cap (prevents runaway loops even under cap).
 3. Anthropic org-level daily limit (backstop if this code has a bug).
 4. Auditor agent cross-checks the daily ledger sum vs. provider invoices.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import os
import threading
from typing import Optional

import psycopg

from .action_logger import BudgetExceeded


@dataclasses.dataclass(frozen=True)
class BudgetConfig:
    daily_cap_usd: float
    per_minute_cap_usd: float
    category: str = "api"

    @classmethod
    def from_env(cls) -> "BudgetConfig":
        return cls(
            daily_cap_usd=float(os.environ.get("BUDGET_DAILY_CAP_USD", "10")),
            per_minute_cap_usd=float(os.environ.get("BUDGET_PER_MINUTE_CAP_USD", "1")),
            category=os.environ.get("BUDGET_CATEGORY", "api"),
        )


class BudgetGuard:
    def __init__(self, dsn: str, config: BudgetConfig | None = None):
        self.dsn = dsn
        self.config = config or BudgetConfig.from_env()
        self._conn: Optional[psycopg.Connection] = None
        self._lock = threading.Lock()

    def _connect(self) -> psycopg.Connection:
        if self._conn is None or self._conn.closed:
            self._conn = psycopg.connect(self.dsn, autocommit=True)
        return self._conn

    def _sum_since(self, since: dt.datetime) -> float:
        row = self._connect().execute(
            """
            SELECT COALESCE(SUM(amount_usd), 0)
            FROM budget_ledger
            WHERE category = %s AND created_at >= %s
            """,
            (self.config.category, since),
        ).fetchone()
        return float(row[0]) if row else 0.0

    def spent_today(self) -> float:
        start = dt.datetime.now(dt.timezone.utc).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        return self._sum_since(start)

    def spent_last_minute(self) -> float:
        return self._sum_since(
            dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=1)
        )

    def assert_budget(self, estimated_cost_usd: float) -> None:
        """Raise BudgetExceeded if this spend would breach any cap.

        Holds a lock so concurrent threads on the same node can't both slip
        under the cap. Cross-node coordination is handled by the DB check,
        which sees *all* nodes' ledger rows.
        """
        with self._lock:
            if self._killswitch_active():
                raise BudgetExceeded("killswitch active")
            today = self.spent_today() + estimated_cost_usd
            if today > self.config.daily_cap_usd:
                raise BudgetExceeded(
                    f"daily cap {self.config.daily_cap_usd:.2f} would be exceeded "
                    f"(current={today - estimated_cost_usd:.4f}, "
                    f"requested={estimated_cost_usd:.4f})"
                )
            minute = self.spent_last_minute() + estimated_cost_usd
            if minute > self.config.per_minute_cap_usd:
                raise BudgetExceeded(
                    f"per-minute cap {self.config.per_minute_cap_usd:.2f} would be exceeded"
                )

    def record(self, amount_usd: float, action_id: str | None = None,
               provider: str = "anthropic", note: str = "") -> None:
        self._connect().execute(
            """
            INSERT INTO budget_ledger (category, provider, amount_usd, action_id, note)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (self.config.category, provider, amount_usd, action_id, note),
        )

    def _killswitch_active(self) -> bool:
        row = self._connect().execute(
            "SELECT active FROM killswitch WHERE id = 1"
        ).fetchone()
        return bool(row and row[0])
