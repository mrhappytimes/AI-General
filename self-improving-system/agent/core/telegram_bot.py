"""Telegram bot — killswitch receiver + alert sender.

Runs as a long-polling daemon on the leader node (elected via Postgres advisory
lock). If the leader dies, the next leader starts its own poller.

Authorized commands (from TELEGRAM_CHAT_ID_OWNER only, enforced on every update):
    /stop [reason]   — set killswitch.active=true; all nodes halt <= 60s
    /resume          — set killswitch.active=false; requires /resume CONFIRM
    /status          — spend today, success rate 24h, open incidents
    /cost            — cost per task (24h, 7d)
    /help            — list commands

Alert sending is fire-and-forget via send_alert(); rate-limited so a cascade
failure doesn't DoS the owner's inbox.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import logging
import time
from typing import Any

import httpx
import psycopg

log = logging.getLogger(__name__)

TELEGRAM_API = "https://api.telegram.org/bot{token}/{method}"
POLL_TIMEOUT_SEC = 25
ALERT_RATE_LIMIT_SEC = 5


@dataclasses.dataclass
class BotConfig:
    token: str
    owner_chat_id: int
    db_dsn: str


class TelegramBot:
    def __init__(self, config: BotConfig):
        self.config = config
        self.client = httpx.Client(timeout=POLL_TIMEOUT_SEC + 5)
        self._last_update_id = 0
        self._last_alert_ts = 0.0
        self._conn: psycopg.Connection | None = None

    # ---- DB helpers -------------------------------------------------------
    def _db(self) -> psycopg.Connection:
        if self._conn is None or self._conn.closed:
            self._conn = psycopg.connect(self.config.db_dsn, autocommit=True)
        return self._conn

    def _set_killswitch(self, active: bool, reason: str) -> None:
        self._db().execute(
            """
            UPDATE killswitch
               SET active=%s, reason=%s,
                   activated_at=CASE WHEN %s THEN now() ELSE activated_at END,
                   activated_by=%s
             WHERE id=1
            """,
            (active, reason, active, "telegram"),
        )

    def _status_snapshot(self) -> dict[str, Any]:
        cur = self._db()
        today = dt.datetime.now(dt.timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        spent = cur.execute(
            "SELECT COALESCE(SUM(amount_usd),0) FROM budget_ledger WHERE created_at>=%s",
            (today,),
        ).fetchone()
        success_rate = cur.execute(
            """
            SELECT
              COALESCE(SUM(CASE WHEN status='success' THEN 1 ELSE 0 END)::float
                       / NULLIF(COUNT(*),0), 0)
            FROM actions
            WHERE created_at > now() - interval '24 hours' AND kind='task'
            """
        ).fetchone()
        open_incidents = cur.execute(
            "SELECT COUNT(*) FROM incidents WHERE resolved_at IS NULL"
        ).fetchone()
        killswitch = cur.execute("SELECT active, reason FROM killswitch WHERE id=1").fetchone()
        return {
            "spent_today_usd": float(spent[0]) if spent else 0.0,
            "success_rate_24h": float(success_rate[0]) if success_rate else 0.0,
            "open_incidents": int(open_incidents[0]) if open_incidents else 0,
            "killswitch_active": bool(killswitch[0]) if killswitch else False,
            "killswitch_reason": killswitch[1] if killswitch else None,
        }

    # ---- Telegram helpers -------------------------------------------------
    def _call(self, method: str, **params: Any) -> dict[str, Any]:
        url = TELEGRAM_API.format(token=self.config.token, method=method)
        r = self.client.post(url, json=params)
        r.raise_for_status()
        return r.json()

    def send_alert(self, text: str, *, urgent: bool = False) -> None:
        """Fire-and-forget message to the owner. Rate-limited unless urgent."""
        now = time.monotonic()
        if not urgent and (now - self._last_alert_ts) < ALERT_RATE_LIMIT_SEC:
            log.debug("alert rate-limited: %s", text[:60])
            return
        self._last_alert_ts = now
        try:
            self._call(
                "sendMessage",
                chat_id=self.config.owner_chat_id,
                text=text[:4000],
                parse_mode="Markdown",
                disable_notification=not urgent,
            )
        except Exception:
            log.exception("failed to send telegram alert")

    # ---- Command handlers -------------------------------------------------
    def _handle(self, message: dict[str, Any]) -> None:
        chat_id = message.get("chat", {}).get("id")
        if chat_id != self.config.owner_chat_id:
            log.warning("ignored message from unauthorized chat %s", chat_id)
            return
        text = (message.get("text") or "").strip()
        if not text.startswith("/"):
            return
        cmd, _, rest = text.partition(" ")
        cmd = cmd.lower()

        if cmd == "/stop":
            reason = rest or "telegram manual stop"
            self._set_killswitch(True, reason)
            self.send_alert(f"*KILLSWITCH ACTIVATED*\nreason: {reason}", urgent=True)
        elif cmd == "/resume":
            if rest.strip() != "CONFIRM":
                self.send_alert("Send `/resume CONFIRM` to re-enable.")
                return
            self._set_killswitch(False, "resumed via telegram")
            self.send_alert("*Killswitch cleared.* Nodes resuming.", urgent=True)
        elif cmd == "/status":
            s = self._status_snapshot()
            msg = (
                f"*Status*\n"
                f"Spent today: ${s['spent_today_usd']:.2f}\n"
                f"Success rate 24h: {s['success_rate_24h']*100:.1f}%\n"
                f"Open incidents: {s['open_incidents']}\n"
                f"Killswitch: {'ACTIVE ('+(s['killswitch_reason'] or '')+')' if s['killswitch_active'] else 'off'}"
            )
            self.send_alert(msg, urgent=True)
        elif cmd == "/cost":
            self.send_alert(self._cost_report(), urgent=True)
        elif cmd == "/help":
            self.send_alert(
                "Commands:\n"
                "/stop [reason] — activate killswitch\n"
                "/resume CONFIRM — deactivate killswitch\n"
                "/status — current state\n"
                "/cost — cost per task",
                urgent=True,
            )

    def _cost_report(self) -> str:
        cur = self._db()
        rows = cur.execute(
            """
            SELECT
              COALESCE(SUM(cost_usd) FILTER (WHERE created_at > now() - interval '24 hours'), 0),
              COALESCE(SUM(cost_usd) FILTER (WHERE created_at > now() - interval '7 days'), 0),
              COUNT(DISTINCT task_id) FILTER (WHERE status='success' AND created_at > now() - interval '24 hours'),
              COUNT(DISTINCT task_id) FILTER (WHERE status='success' AND created_at > now() - interval '7 days')
            FROM actions
            """
        ).fetchone()
        cost_24h, cost_7d, succ_24h, succ_7d = rows
        return (
            f"*Cost*\n"
            f"24h: ${float(cost_24h):.3f} / {succ_24h} successful tasks = "
            f"${float(cost_24h)/max(succ_24h,1):.4f}/task\n"
            f"7d: ${float(cost_7d):.2f} / {succ_7d} tasks = "
            f"${float(cost_7d)/max(succ_7d,1):.4f}/task"
        )

    # ---- Main loop --------------------------------------------------------
    def run_forever(self) -> None:
        log.info("telegram bot polling")
        while True:
            try:
                r = self._call(
                    "getUpdates",
                    offset=self._last_update_id + 1,
                    timeout=POLL_TIMEOUT_SEC,
                    allowed_updates=["message"],
                )
                for update in r.get("result", []):
                    self._last_update_id = update["update_id"]
                    msg = update.get("message")
                    if msg:
                        self._handle(msg)
            except Exception:
                log.exception("telegram poll error; backing off")
                time.sleep(5)
