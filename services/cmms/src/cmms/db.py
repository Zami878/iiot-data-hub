"""SQLite storage for the mock CMMS: parts (with stock) and tickets.

One small file on a volume. Creating a ticket reserves its parts (stock goes down if available);
cancelling it returns them. All writes run in one transaction each.
"""

import json
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

SCHEMA = """
CREATE TABLE IF NOT EXISTS parts (
    sku TEXT PRIMARY KEY, name TEXT NOT NULL, stock INTEGER NOT NULL CHECK (stock >= 0),
    lead_time_days INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS tickets (
    id INTEGER PRIMARY KEY AUTOINCREMENT, motor_id TEXT NOT NULL, title TEXT NOT NULL,
    description TEXT NOT NULL, priority TEXT NOT NULL, status TEXT NOT NULL,
    created_at TEXT NOT NULL, created_by TEXT NOT NULL, scheduled_start TEXT,
    downtime_hours REAL, parts_json TEXT NOT NULL, reserved_json TEXT NOT NULL
);
"""

TRANSITIONS = {
    "open": {"scheduled", "cancelled"},
    "scheduled": {"in_progress", "cancelled", "open"},
    "in_progress": {"done"},
    "done": set(),
    "cancelled": set(),
}


class TicketError(ValueError):
    pass


def ticket_ref(ticket_id: int) -> str:
    return f"T-{ticket_id:04d}"


def parse_ref(ref: str) -> int:
    if not ref.startswith("T-") or not ref[2:].isdigit():
        raise TicketError(f"ticket id must look like T-0001, got {ref!r}")
    return int(ref[2:])


class Store:
    def __init__(self, path: Path) -> None:
        self._conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.executescript(SCHEMA)
        self._lock = threading.Lock()

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                yield self._conn
                self._conn.execute("COMMIT")
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise

    def seed_parts(self, path: Path) -> int:
        """Insert catalogue parts that don't exist yet (existing stock is never overwritten)."""
        parts = yaml.safe_load(path.read_text())["parts"]
        with self._tx() as db:
            for p in parts:
                db.execute(
                    "INSERT OR IGNORE INTO parts (sku, name, stock, lead_time_days) "
                    "VALUES (?, ?, ?, ?)",
                    (p["sku"], p["name"], int(p["stock"]), int(p["lead_time_days"])),
                )
        return len(parts)

    def parts(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM parts ORDER BY sku").fetchall()
        return {r["sku"]: dict(r) for r in rows}

    def _ticket(self, row: sqlite3.Row) -> dict[str, Any]:
        t = dict(row)
        t["id"] = ticket_ref(t["id"])
        t["parts"] = json.loads(t.pop("parts_json"))
        t["reserved"] = json.loads(t.pop("reserved_json"))
        return t

    def create_ticket(
        self,
        motor_id: str,
        title: str,
        description: str,
        priority: str,
        created_by: str,
        parts: list[dict[str, Any]],
        downtime_hours: float | None,
    ) -> dict[str, Any]:
        now = datetime.now(UTC).isoformat(timespec="seconds")
        with self._tx() as db:
            reserved = []
            for p in parts:
                row = db.execute("SELECT stock FROM parts WHERE sku = ?", (p["sku"],)).fetchone()
                if row is None:
                    raise TicketError(f"unknown part {p['sku']}")
                if row["stock"] >= p["qty"]:  # reserve what we have; the rest must be ordered
                    db.execute(
                        "UPDATE parts SET stock = stock - ? WHERE sku = ?", (p["qty"], p["sku"])
                    )
                    reserved.append(p)
            cur = db.execute(
                "INSERT INTO tickets (motor_id, title, description, priority, status, created_at, "
                "created_by, downtime_hours, parts_json, reserved_json) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    motor_id,
                    title,
                    description,
                    priority,
                    "open",
                    now,
                    created_by,
                    downtime_hours,
                    json.dumps(parts),
                    json.dumps(reserved),
                ),
            )
            row = db.execute("SELECT * FROM tickets WHERE id = ?", (cur.lastrowid,)).fetchone()
        return self._ticket(row)

    def tickets(
        self, motor_id: str | None = None, status: str | None = None
    ) -> list[dict[str, Any]]:
        query = "SELECT * FROM tickets WHERE 1=1"
        args: list[str] = []
        if motor_id:
            query, args = query + " AND motor_id = ?", [*args, motor_id]
        if status:
            query, args = query + " AND status = ?", [*args, status]
        with self._lock:
            rows = self._conn.execute(query + " ORDER BY id DESC LIMIT 200", args).fetchall()
        return [self._ticket(r) for r in rows]

    def get(self, ref: str) -> dict[str, Any]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM tickets WHERE id = ?", (parse_ref(ref),)
            ).fetchone()
        if row is None:
            raise TicketError(f"no ticket {ref}")
        return self._ticket(row)

    def set_status(self, ref: str, status: str) -> dict[str, Any]:
        ticket = self.get(ref)
        if status not in TRANSITIONS.get(ticket["status"], set()):
            raise TicketError(f"cannot move {ref} from {ticket['status']} to {status}")
        with self._tx() as db:
            db.execute("UPDATE tickets SET status = ? WHERE id = ?", (status, parse_ref(ref)))
            if status == "cancelled":  # give reserved parts back
                for p in ticket["reserved"]:
                    db.execute(
                        "UPDATE parts SET stock = stock + ? WHERE sku = ?", (p["qty"], p["sku"])
                    )
                db.execute(
                    "UPDATE tickets SET reserved_json = '[]' WHERE id = ?", (parse_ref(ref),)
                )
        return self.get(ref)

    def schedule(self, ref: str, start: datetime) -> dict[str, Any]:
        ticket = self.get(ref)
        if ticket["status"] not in {"open", "scheduled"}:
            raise TicketError(f"{ref} is {ticket['status']} and can't be scheduled")
        with self._tx() as db:
            db.execute(
                "UPDATE tickets SET status = 'scheduled', scheduled_start = ? WHERE id = ?",
                (start.isoformat(timespec="minutes"), parse_ref(ref)),
            )
        return self.get(ref)
