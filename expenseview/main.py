import sqlite3
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, model_validator

from . import db, ledger
from .schedule import Frequency, Schedule

STATIC_DIR = Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.conn = db.connect()
    yield
    app.state.conn.close()


app = FastAPI(title="ExpenseView", lifespan=lifespan)


def get_conn() -> sqlite3.Connection:
    return app.state.conn


def get_today() -> date:
    return date.today()


class ItemIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    kind: Literal["bill", "income"]
    amount_cents: int = Field(ge=0)
    frequency: Frequency
    due_day: int | None = Field(default=None, ge=1, le=31)
    anchor_date: date | None = None
    notes: str = Field(default="", max_length=500)

    @model_validator(mode="after")
    def require_schedule_fields(self):
        if self.frequency == "monthly":
            if self.due_day is None:
                raise ValueError("Monthly items need a due day (1-31).")
            self.anchor_date = None
        else:
            if self.anchor_date is None:
                raise ValueError(f"{self.frequency.capitalize()} items need a date.")
            self.due_day = None
        return self


class ItemOut(ItemIn):
    id: int


class BalanceIn(BaseModel):
    balance_cents: int


class OccurrenceUpdate(BaseModel):
    cleared: bool | None = None
    amount_cents: int | None = Field(default=None, ge=0)
    reset_amount: bool = False


def row_to_item_out(row: sqlite3.Row) -> ItemOut:
    return ItemOut(
        id=row["id"],
        name=row["name"],
        kind=row["kind"],
        amount_cents=row["amount_cents"],
        frequency=row["frequency"],
        due_day=row["due_day"],
        anchor_date=row["anchor_date"],
        notes=row["notes"],
    )


def load_items(conn: sqlite3.Connection) -> list[ledger.Item]:
    rows = conn.execute("SELECT * FROM items").fetchall()
    return [
        ledger.Item(
            id=row["id"],
            name=row["name"],
            kind=row["kind"],
            amount_cents=row["amount_cents"],
            schedule=Schedule(
                frequency=row["frequency"],
                due_day=row["due_day"],
                anchor_date=date.fromisoformat(row["anchor_date"]) if row["anchor_date"] else None,
            ),
        )
        for row in rows
    ]


def load_statuses(conn: sqlite3.Connection) -> dict[tuple[int, date], ledger.OccurrenceStatus]:
    rows = conn.execute("SELECT * FROM occurrence_status").fetchall()
    return {
        (row["item_id"], date.fromisoformat(row["due_date"])): ledger.OccurrenceStatus(
            cleared=bool(row["cleared"]), amount_cents=row["amount_cents"]
        )
        for row in rows
    }


def load_balance(conn: sqlite3.Connection) -> tuple[int, str | None]:
    cents = int(db.get_setting(conn, "balance_cents", "0"))
    updated_at = db.get_setting(conn, "balance_updated_at")
    return cents, updated_at


# --- Items -----------------------------------------------------------------


@app.get("/api/items", response_model=list[ItemOut])
def list_items(conn=Depends(get_conn)):
    rows = conn.execute(
        "SELECT * FROM items ORDER BY kind DESC, COALESCE(due_day, CAST(strftime('%d', anchor_date) AS INTEGER)), name"
    ).fetchall()
    return [row_to_item_out(row) for row in rows]


@app.post("/api/items", response_model=ItemOut, status_code=201)
def create_item(item: ItemIn, conn=Depends(get_conn)):
    with conn:
        cursor = conn.execute(
            "INSERT INTO items (name, kind, amount_cents, frequency, due_day, anchor_date, notes) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                item.name.strip(),
                item.kind,
                item.amount_cents,
                item.frequency,
                item.due_day,
                item.anchor_date.isoformat() if item.anchor_date else None,
                item.notes,
            ),
        )
    row = conn.execute("SELECT * FROM items WHERE id = ?", (cursor.lastrowid,)).fetchone()
    return row_to_item_out(row)


@app.put("/api/items/{item_id}", response_model=ItemOut)
def update_item(item_id: int, item: ItemIn, conn=Depends(get_conn)):
    with conn:
        cursor = conn.execute(
            "UPDATE items SET name = ?, kind = ?, amount_cents = ?, frequency = ?, "
            "due_day = ?, anchor_date = ?, notes = ? WHERE id = ?",
            (
                item.name.strip(),
                item.kind,
                item.amount_cents,
                item.frequency,
                item.due_day,
                item.anchor_date.isoformat() if item.anchor_date else None,
                item.notes,
                item_id,
            ),
        )
    if cursor.rowcount == 0:
        raise HTTPException(404, "Item not found")
    row = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
    return row_to_item_out(row)


@app.delete("/api/items/{item_id}", status_code=204)
def delete_item(item_id: int, conn=Depends(get_conn)):
    with conn:
        cursor = conn.execute("DELETE FROM items WHERE id = ?", (item_id,))
    if cursor.rowcount == 0:
        raise HTTPException(404, "Item not found")


# --- Balance ---------------------------------------------------------------


@app.get("/api/balance")
def get_balance(conn=Depends(get_conn)):
    cents, updated_at = load_balance(conn)
    return {"balance_cents": cents, "updated_at": updated_at}


@app.put("/api/balance")
def set_balance(body: BalanceIn, conn=Depends(get_conn), today: date = Depends(get_today)):
    with conn:
        db.set_setting(conn, "balance_cents", str(body.balance_cents))
        db.set_setting(conn, "balance_updated_at", today.isoformat())
    return {"balance_cents": body.balance_cents, "updated_at": today.isoformat()}


# --- Occurrences -----------------------------------------------------------


@app.put("/api/occurrences/{item_id}/{due_date}")
def update_occurrence(item_id: int, due_date: date, body: OccurrenceUpdate, conn=Depends(get_conn)):
    if conn.execute("SELECT 1 FROM items WHERE id = ?", (item_id,)).fetchone() is None:
        raise HTTPException(404, "Item not found")

    existing = conn.execute(
        "SELECT cleared, amount_cents FROM occurrence_status WHERE item_id = ? AND due_date = ?",
        (item_id, due_date.isoformat()),
    ).fetchone()
    cleared = bool(existing["cleared"]) if existing else False
    amount_cents = existing["amount_cents"] if existing else None

    if body.cleared is not None:
        cleared = body.cleared
    if body.reset_amount:
        amount_cents = None
    elif body.amount_cents is not None:
        amount_cents = body.amount_cents

    with conn:
        conn.execute(
            "INSERT INTO occurrence_status (item_id, due_date, cleared, amount_cents) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(item_id, due_date) DO UPDATE SET cleared = excluded.cleared, amount_cents = excluded.amount_cents",
            (item_id, due_date.isoformat(), int(cleared), amount_cents),
        )
    return {"item_id": item_id, "due_date": due_date, "cleared": cleared, "amount_cents": amount_cents}


# --- Views -----------------------------------------------------------------


def entry_to_dict(entry: ledger.Entry) -> dict:
    return {
        "item_id": entry.item_id,
        "name": entry.name,
        "kind": entry.kind,
        "due_date": entry.due_date.isoformat(),
        "amount_cents": entry.amount_cents,
        "cleared": entry.cleared,
        "overdue": entry.overdue,
        "counted": entry.counted,
        "running_balance_cents": entry.running_balance_cents,
    }


@app.get("/api/timeline")
def get_timeline(start: date, end: date, conn=Depends(get_conn), today: date = Depends(get_today)):
    if end < start:
        raise HTTPException(400, "end must be on or after start")
    if (end - start).days > 400:
        raise HTTPException(400, "Range too large (max 400 days)")
    balance_cents, _ = load_balance(conn)
    entries = ledger.timeline(load_items(conn), load_statuses(conn), balance_cents, today, start, end)
    return {
        "today": today.isoformat(),
        "counting_from": ledger.counting_start(today).isoformat(),
        "entries": [entry_to_dict(e) for e in entries],
    }


@app.get("/api/summary")
def get_summary(conn=Depends(get_conn), today: date = Depends(get_today)):
    items = load_items(conn)
    balance_cents, balance_updated_at = load_balance(conn)
    summary = ledger.summarize(items, load_statuses(conn), balance_cents, today)
    funds = ledger.sinking_funds(items, today)
    return {
        "today": today.isoformat(),
        "balance_cents": summary.balance_cents,
        "balance_updated_at": balance_updated_at,
        "next_payday": summary.next_payday.isoformat() if summary.next_payday else None,
        "next_payday_name": summary.next_payday_name,
        "available_until_payday_cents": summary.available_until_payday_cents,
        "low_point_cents": summary.low_point_cents,
        "low_point_date": summary.low_point_date.isoformat() if summary.low_point_date else None,
        "horizon_days": summary.horizon_days,
        "monthly_bills_cents": ledger.monthly_equivalent_cents(items, "bill"),
        "monthly_income_cents": ledger.monthly_equivalent_cents(items, "income"),
        "sinking_funds": [
            {
                "item_id": f.item_id,
                "name": f.name,
                "amount_cents": f.amount_cents,
                "next_due": f.next_due.isoformat(),
                "months_until_due": f.months_until_due,
                "monthly_set_aside_cents": f.monthly_set_aside_cents,
            }
            for f in funds
        ],
        "sinking_fund_monthly_total_cents": sum(f.monthly_set_aside_cents for f in funds),
    }


# Mounted last so it doesn't shadow the /api routes.
app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
