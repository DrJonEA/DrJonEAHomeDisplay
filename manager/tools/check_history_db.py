"""Check the history database: connect, create the tables, and write, read back and remove a reading in each.

Run from the manager folder, with the same DB_* variables set as the manager:
  python tools/check_history_db.py
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.config import Config
from app.history import COLUMNS, RANGES, SLOT_SECONDS, HistoryDatabase, HistoryError


def main():
    database = HistoryDatabase(Config())
    if not database.configured:
        raise SystemExit("Set DB_HOST, DB_USER and DB_PASSWD")
    try:
        rows, size, first = database.size()
        # Every kind of statement the manager uses, on a sensor that's then removed.
        slot = int(time.time() // SLOT_SECONDS) * SLOT_SECONDS
        test = "history-check"
        for value in (20.0, 21.5):      # the second replaces the first
            database.save([(test, None, {slot: dict(dict.fromkeys(COLUMNS), temperature=value, temperature_min=value,
                                                    temperature_max=value)})])
        back = [database.read("temperature", slot, slot + 1, step).get(test) for step in RANGES.values()]
        long_ago = 946684800        # the year 2000, so it can't meet a real row
        database.save_internet([{"time": long_ago, "down_mbps": 100.0, "up_mbps": 20.0, "ping_ms": 5.0}],
                               {long_ago: (600, 75000000, 7500000, 2.0, 0.5)})
        speed = database.read_internet("speedtest", long_ago, long_ago + 1, 60)
        traffic = database.read_internet("traffic", long_ago, long_ago + 1, 600)
        totals = database.traffic_totals(long_ago, long_ago + 1)

        def remove(cursor):
            cursor.execute("DELETE FROM internet_speedtest WHERE tested_at = '2000-01-01'")
            cursor.execute("DELETE FROM internet_traffic WHERE slot_start = '2000-01-01'")
            cursor.execute("DELETE FROM sensor_history WHERE sensor_id IN (SELECT id FROM sensor WHERE node_id = %s)",
                           (test,))
            cursor.execute("DELETE FROM sensor WHERE node_id = %s", (test,))
        database._run(remove)
    except HistoryError as exc:
        raise SystemExit(str(exc))
    if not all(points and points[0][1:] == (21.5, 21.5, 21.5) for points in back):
        raise SystemExit("Connected, but a test reading came back wrong: %s" % back)
    if (speed.get("down") != [(long_ago, 100.0, 100.0, 100.0)] or traffic.get("down") != [(long_ago, 1.0, 1.0, 2.0)]
            or totals != {"down": 75000000, "up": 7500000}):
        raise SystemExit("Connected, but a test internet reading came back wrong: %s %s %s" % (speed, traffic, totals))
    print("Database OK. About %d rows using %.1f MB, from %s" % (
        rows, size / 1e6, time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(first)) if first else "nothing saved yet"))


if __name__ == "__main__":
    main()
