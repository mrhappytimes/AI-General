"""Immutable action logger.

Every tool call, LLM call, deploy, and heartbeat flows through here before the
effect happens. If this write fails, the action does not proceed. The agent's
DB role has no UPDATE/DELETE on `actions`, enforced at the table level.

Usage:
    with logger.action(kind="llm_call", model="claude-sonnet-4-6") as a:
        a.payload["prompt_hash"] = sha256(prompt)
        response = call_api(...)
        a.record_cost(response.usage)
        a.payload["response_preview"] = response.content[:500]
        # on exit: status='success' unless exception raised
"""
from __future__ import annotations

import contextlib
import dataclasses
import hashlib
import json
import logging
import os
import socket
import time
import uuid
from typing import Any, Iterator

import psycopg  # psycopg3

log = logging.getLogger(__name__)

NODE_ID = os.environ.get("NODE_ID", socket.gethostname())


@dataclasses.dataclass
class ActionRecord:
    id: uuid.UUID
    session_id: uuid.UUID
    task_id: uuid.UUID | None
    parent_action_id: uuid.UUID | None
    kind: str
    tool_name: str | None = None
    model: str | None = None
    prompt_hash: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    cost_usd: float = 0.0
    duration_ms: int | None = None
    status: str = "started"
    error_class: str | None = None
    error_message: str | None = None
    blocked_reason: str | None = None
    retrieved_lessons: list[uuid.UUID] = dataclasses.field(default_factory=list)
    retrieved_memory_ids: list[str] = dataclasses.field(default_factory=list)
    payload: dict[str, Any] = dataclasses.field(default_factory=dict)

    def record_cost(self, usage: dict[str, Any]) -> None:
        """Populate token counts + cost from an Anthropic response.usage dict."""
        self.prompt_tokens = usage.get("input_tokens")
        self.completion_tokens = usage.get("output_tokens")
        self.cache_read_tokens = usage.get("cache_read_input_tokens", 0) or 0
        self.cache_write_tokens = usage.get("cache_creation_input_tokens", 0) or 0
        self.cost_usd = estimate_cost(
            self.model,
            self.prompt_tokens or 0,
            self.completion_tokens or 0,
            self.cache_read_tokens,
            self.cache_write_tokens,
        )


# Pricing per 1M tokens (input, output, cache-write, cache-read).
# Update when Anthropic price changes. Kept in code so cost is reproducible
# from git history alongside the actions it priced.
MODEL_PRICING: dict[str, tuple[float, float, float, float]] = {
    "claude-opus-4-7":     (15.00, 75.00, 18.75, 1.50),
    "claude-sonnet-4-6":   ( 3.00, 15.00,  3.75, 0.30),
    "claude-haiku-4-5":    ( 1.00,  5.00,  1.25, 0.10),
}


def estimate_cost(
    model: str | None,
    input_tokens: int,
    output_tokens: int,
    cache_read_tokens: int,
    cache_write_tokens: int,
) -> float:
    if not model or model not in MODEL_PRICING:
        return 0.0
    in_price, out_price, cw_price, cr_price = MODEL_PRICING[model]
    billable_input = max(0, input_tokens - cache_read_tokens - cache_write_tokens)
    return (
        billable_input      * in_price / 1_000_000
        + output_tokens     * out_price / 1_000_000
        + cache_write_tokens * cw_price / 1_000_000
        + cache_read_tokens  * cr_price / 1_000_000
    )


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class ActionLogger:
    def __init__(self, dsn: str, session_id: uuid.UUID | None = None):
        self.dsn = dsn
        self.session_id = session_id or uuid.uuid4()
        self._conn: psycopg.Connection | None = None

    def connect(self) -> psycopg.Connection:
        if self._conn is None or self._conn.closed:
            self._conn = psycopg.connect(self.dsn, autocommit=True)
        return self._conn

    def _insert(self, rec: ActionRecord) -> None:
        conn = self.connect()
        conn.execute(
            """
            INSERT INTO actions (
                id, node_id, session_id, task_id, parent_action_id,
                kind, tool_name, model,
                prompt_hash, prompt_tokens, completion_tokens,
                cache_read_tokens, cache_write_tokens, cost_usd, duration_ms,
                status, error_class, error_message, blocked_reason,
                retrieved_lessons, retrieved_memory_ids, payload
            ) VALUES (
                %s, %s, %s, %s, %s,
                %s, %s, %s,
                %s, %s, %s,
                %s, %s, %s, %s,
                %s, %s, %s, %s,
                %s, %s, %s::jsonb
            )
            """,
            (
                rec.id, NODE_ID, rec.session_id, rec.task_id, rec.parent_action_id,
                rec.kind, rec.tool_name, rec.model,
                rec.prompt_hash, rec.prompt_tokens, rec.completion_tokens,
                rec.cache_read_tokens, rec.cache_write_tokens, rec.cost_usd, rec.duration_ms,
                rec.status, rec.error_class, rec.error_message, rec.blocked_reason,
                rec.retrieved_lessons, rec.retrieved_memory_ids, json.dumps(rec.payload),
            ),
        )

    @contextlib.contextmanager
    def action(
        self,
        kind: str,
        *,
        task_id: uuid.UUID | None = None,
        parent_action_id: uuid.UUID | None = None,
        tool_name: str | None = None,
        model: str | None = None,
    ) -> Iterator[ActionRecord]:
        """Context manager that writes a 'started' row, then a terminal row.

        Two-row pattern lets us detect crashes: any action with no terminal row
        after N minutes is an orphan and flagged by the auditor.
        """
        rec = ActionRecord(
            id=uuid.uuid4(),
            session_id=self.session_id,
            task_id=task_id,
            parent_action_id=parent_action_id,
            kind=kind,
            tool_name=tool_name,
            model=model,
        )
        # Write 'started' row (different id) for crash detection
        started_id = uuid.uuid4()
        start_ts = time.monotonic()
        self.connect().execute(
            """
            INSERT INTO actions (id, node_id, session_id, task_id, parent_action_id,
                                 kind, tool_name, model, status, payload)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'started', %s::jsonb)
            """,
            (started_id, NODE_ID, rec.session_id, rec.task_id, rec.parent_action_id,
             rec.kind, rec.tool_name, rec.model, json.dumps({"pair_id": str(rec.id)})),
        )
        try:
            yield rec
            rec.status = "success"
        except BudgetExceeded as e:
            rec.status = "blocked"
            rec.blocked_reason = str(e)
            raise
        except Exception as e:  # noqa: BLE001
            rec.status = "error"
            rec.error_class = type(e).__name__
            rec.error_message = str(e)[:2000]
            raise
        finally:
            rec.duration_ms = int((time.monotonic() - start_ts) * 1000)
            rec.payload.setdefault("started_row_id", str(started_id))
            try:
                self._insert(rec)
            except Exception:
                # Logging failure must be loud but must not mask the original exception.
                log.exception("FATAL: failed to write terminal action row %s", rec.id)
                raise

    def heartbeat(self) -> None:
        """Called every 30s by the worker main loop; detects audit-log gaps."""
        rec = ActionRecord(
            id=uuid.uuid4(),
            session_id=self.session_id,
            task_id=None,
            parent_action_id=None,
            kind="heartbeat",
            status="success",
        )
        self._insert(rec)


class BudgetExceeded(RuntimeError):
    """Raised by budget_guard; surfaced by action_logger as status='blocked'."""
