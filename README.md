# ExpenseView

A small self-hosted bill tracker. Enter your bills and paychecks once. Each
time you sit down to pay bills, it shows how much money you'll have left after
paying everything due before your next paycheck.

## How it works

- **Bank balance**: what your bank account shows right now. Update it whenever you check.
- **Bills & income**: recurring items (monthly on the Nth, every 2 weeks, weekly,
  yearly, or one-time).
- **Month view**: every bill and paycheck in date order with a running total. Tick
  the box once an item has actually hit your bank account. Ticked items are treated
  as already reflected in your balance, so they stop affecting the running total.
  Unticked items are subtracted (bills) or added (paychecks) in date order.
- **Left until payday**: your balance minus every unpaid bill due before the next
  paycheck you haven't received yet.
- **Lowest point**: the lowest the running total gets over the next 60 days, which
  warns you about a tight week ahead of time.
- **Yearly bills**: each yearly bill (insurance, registration, ...) divided by 12,
  which is how much to move into savings each month to cover it.

Unpaid items from earlier in the current month still count (shown as *past due*).
Items from previous months are ignored, so an old box you forgot to tick won't
throw off today's numbers.

Click an amount in the month view to change it for that one date. This is useful
for bills that vary, like utilities. Clear the field to go back to the usual amount.

## Install on the server

```bash
git clone <this repo> expenseview
cd expenseview
./setup.sh
```

The script:

1. Creates a Python virtualenv in `.venv` and installs the dependencies (installs
   `python3-venv` with apt if it's missing).
2. Picks a port. It starts at **8642** and moves up until it finds one nothing is
   listening on. The choice is saved in `.env` and reused on later runs.
   Use `./setup.sh --port 9000` to choose a port yourself.
3. Installs and starts a systemd service called `expenseview` that runs as your
   user and starts on boot.
4. If `ufw` is active, opens the port so other devices on your network can connect.
5. Prints the URL to open, e.g. `http://192.168.1.50:8642`.

To update later, run `git pull && ./setup.sh`.

Useful commands:

```bash
sudo systemctl status expenseview
sudo journalctl -u expenseview -f
sudo systemctl restart expenseview
```

### Data & backups

Everything is stored in one SQLite file, `data/expenseview.db`, which is not
tracked by git. To back up, copy that file somewhere safe. A nightly cron entry
works:

```
0 3 * * * sqlite3 ~/expenseview/data/expenseview.db ".backup '/path/to/backups/expenseview-$(date +\%F).db'"
```

### Security note

There is no login. Anyone on your local network who can reach the port can see and
edit the data. Don't expose the port to the internet. For access away from home,
use a VPN such as Tailscale or WireGuard.

## Development

```bash
./setup.sh --no-service
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/uvicorn expenseview.main:app --reload --port 8642
.venv/bin/python -m pytest
```

Layout:

| Path | What's there |
| --- | --- |
| `expenseview/schedule.py` | Recurrence rules: which dates an item is due |
| `expenseview/ledger.py` | Running total, payday math, yearly-bill set-asides |
| `expenseview/main.py` | FastAPI routes and the SQLite persistence glue |
| `expenseview/db.py` | Schema and connection setup |
| `expenseview/static/` | Frontend: plain HTML/CSS/JS, no build step |
| `setup.sh` | Server install / update script |

Amounts are stored as integer cents to avoid floating-point rounding errors.
