from datetime import date

import pytest
from fastapi.testclient import TestClient

from expenseview import main

TODAY = date(2026, 11, 10)


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("EXPENSEVIEW_DATA_DIR", str(tmp_path))
    main.app.dependency_overrides[main.get_today] = lambda: TODAY
    with TestClient(main.app) as test_client:
        yield test_client
    main.app.dependency_overrides.clear()


def add(client, **fields):
    response = client.post("/api/items", json=fields)
    assert response.status_code == 201, response.text
    return response.json()


def test_running_total_and_available_until_payday(client):
    client.put("/api/balance", json={"balance_cents": 200_000})
    rent = add(client, name="Rent", kind="bill", amount_cents=120_000, frequency="monthly", due_day=1)
    add(client, name="Spectrum", kind="bill", amount_cents=8_999, frequency="monthly", due_day=12)
    add(client, name="Paycheck", kind="income", amount_cents=150_000, frequency="biweekly",
        anchor_date="2026-11-14")
    add(client, name="Power", kind="bill", amount_cents=10_000, frequency="monthly", due_day=20)

    client.put(f"/api/occurrences/{rent['id']}/2026-11-01", json={"cleared": True})

    timeline = client.get("/api/timeline", params={"start": "2026-11-01", "end": "2026-11-30"}).json()
    rows = [(e["name"], e["due_date"], e["running_balance_cents"]) for e in timeline["entries"]]
    assert rows == [
        ("Rent", "2026-11-01", 200_000),
        ("Spectrum", "2026-11-12", 191_001),
        ("Paycheck", "2026-11-14", 341_001),
        ("Power", "2026-11-20", 331_001),
        ("Paycheck", "2026-11-28", 481_001),
    ]

    summary = client.get("/api/summary").json()
    assert summary["next_payday"] == "2026-11-14"
    assert summary["available_until_payday_cents"] == 191_001


def test_unpaid_bill_from_earlier_this_month_still_counts(client):
    client.put("/api/balance", json={"balance_cents": 50_000})
    add(client, name="Phone", kind="bill", amount_cents=6_000, frequency="monthly", due_day=3)

    summary = client.get("/api/summary").json()
    assert summary["available_until_payday_cents"] == 44_000

    entries = client.get("/api/timeline", params={"start": "2026-11-01", "end": "2026-11-30"}).json()["entries"]
    assert entries[0]["overdue"] is True


def test_future_month_carries_forward_this_months_unpaid_items(client):
    client.put("/api/balance", json={"balance_cents": 100_000})
    add(client, name="Car", kind="bill", amount_cents=30_000, frequency="monthly", due_day=15)

    december = client.get("/api/timeline", params={"start": "2026-12-01", "end": "2026-12-31"}).json()
    assert december["entries"][0]["running_balance_cents"] == 40_000


def test_amount_override_applies_to_one_occurrence(client):
    client.put("/api/balance", json={"balance_cents": 100_000})
    power = add(client, name="Power", kind="bill", amount_cents=10_000, frequency="monthly", due_day=20)
    client.put(f"/api/occurrences/{power['id']}/2026-11-20", json={"amount_cents": 14_250})

    entries = client.get("/api/timeline", params={"start": "2026-11-01", "end": "2026-12-31"}).json()["entries"]
    assert [e["amount_cents"] for e in entries] == [14_250, 10_000]

    client.put(f"/api/occurrences/{power['id']}/2026-11-20", json={"reset_amount": True})
    entries = client.get("/api/timeline", params={"start": "2026-11-01", "end": "2026-11-30"}).json()["entries"]
    assert entries[0]["amount_cents"] == 10_000


def test_sinking_funds_for_yearly_bills(client):
    add(client, name="Car registration", kind="bill", amount_cents=24_000, frequency="yearly",
        anchor_date="2025-03-15")
    add(client, name="Insurance", kind="bill", amount_cents=120_000, frequency="yearly",
        anchor_date="2026-12-01")

    summary = client.get("/api/summary").json()
    funds = {f["name"]: f for f in summary["sinking_funds"]}
    assert funds["Car registration"]["next_due"] == "2027-03-15"
    assert funds["Car registration"]["monthly_set_aside_cents"] == 2_000
    assert funds["Insurance"]["months_until_due"] == 1
    assert summary["sinking_fund_monthly_total_cents"] == 12_000


def test_validation_requires_schedule_fields(client):
    response = client.post("/api/items", json={
        "name": "Spectrum", "kind": "bill", "amount_cents": 8_999, "frequency": "monthly",
    })
    assert response.status_code == 422


def test_deleting_item_removes_its_history(client):
    item = add(client, name="Gym", kind="bill", amount_cents=3_000, frequency="monthly", due_day=5)
    client.put(f"/api/occurrences/{item['id']}/2026-11-05", json={"cleared": True})
    assert client.delete(f"/api/items/{item['id']}").status_code == 204
    assert client.get("/api/items").json() == []


def test_frontend_is_served(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "ExpenseView" in response.text
