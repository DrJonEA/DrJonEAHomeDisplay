"""A year of sensor and internet history in MariaDB, as 10-minute summaries, for the web pages.

Readings collect in the sensor store, which holds 24 hours in memory. Just after every 10-minute
slot ends, HistoryRecorder writes one row per sensor that reported in it:
  - temperature and humidity: average, lowest and highest
  - mbps: the last value. Sensors repeat their latest speed test result in every report, so an
    average would mix in the test before.
A value the sensor didn't report is NULL, and no row is written if it reported none of them.

If the database can't be reached, the slots are written once it's back, as long as that's within the
24 hours kept in memory. A slot in progress is lost if the manager restarts. Rows older than
HISTORY_DAYS are deleted once a day. Stub sensors aren't saved.

The internet figures come from the last read of the UniFi gateway (see unifi.fetch_wan), which looks
back 7 days for speed tests and 24 hours for traffic, so short gaps and restarts fill themselves in:
  - each speed test is a row
  - traffic is a row per 10-minute slot: bytes each way, and the highest 5-minute rate

Times in the database are the start of the slot, in UTC. The tables are created on first use; the
database and its user must exist (see the README). Needs PyMySQL.

Check the connection from the command line with: python tools/check_history_db.py
"""
import logging
import threading
import time
from datetime import datetime, timezone

from .stub_sensors import STUB_GROUP

SLOT_SECONDS = 10 * 60
SETTLE_SECONDS = 5          # after a slot ends, before summarising it
MEMORY_SECONDS = 24 * 60 * 60
RETRY_SECONDS = 60
PRUNE_SECONDS = 24 * 60 * 60

METRICS = {     # name -> (label, unit)
    "temperature": ("Temperature", "°C"),
    "humidity": ("Humidity", "%"),
    "mbps": ("Wi-Fi speed", "Mbps"),
}
INTERNET_METRICS = {    # name -> (label, {series: (label, unit)})
    "speedtest": ("Internet speed", {"down": ("Download", "Mbps"), "up": ("Upload", "Mbps"), "ping": ("Ping", "ms")}),
    "traffic": ("Internet traffic", {"down": ("Download", "Mbps"), "up": ("Upload", "Mbps")}),
}
# Days shown -> seconds averaged into each point, so a chart never has more than a few hundred.
RANGES = {1: SLOT_SECONDS, 7: 3600, 30: 4 * 3600, 365: 24 * 3600}
SPEEDTEST_RANGES = {1: 60, 7: 60, 30: 60, 365: 24 * 3600}   # each test on its own, except over a year
TRAFFIC_OVERLAP_SECONDS = 3600      # saved again each time, in case the gateway was late with some

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS sensor (
        id SMALLINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
        node_id VARCHAR(64) NOT NULL UNIQUE,
        node_group VARCHAR(64) NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
    # Keyed by sensor then time, so charts and the yearly clear-out each read one run of rows.
    """CREATE TABLE IF NOT EXISTS sensor_history (
        sensor_id SMALLINT UNSIGNED NOT NULL,
        slot_start DATETIME NOT NULL,
        temperature FLOAT NULL,
        temperature_min FLOAT NULL,
        temperature_max FLOAT NULL,
        humidity FLOAT NULL,
        humidity_min FLOAT NULL,
        humidity_max FLOAT NULL,
        mbps FLOAT NULL,
        PRIMARY KEY (sensor_id, slot_start)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
    """CREATE TABLE IF NOT EXISTS internet_speedtest (
        tested_at DATETIME NOT NULL PRIMARY KEY,
        down_mbps FLOAT NULL,
        up_mbps FLOAT NULL,
        ping_ms FLOAT NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
    # seconds: how much of the slot the gateway reported on, normally 600.
    """CREATE TABLE IF NOT EXISTS internet_traffic (
        slot_start DATETIME NOT NULL PRIMARY KEY,
        seconds SMALLINT UNSIGNED NOT NULL,
        down_bytes BIGINT UNSIGNED NOT NULL,
        up_bytes BIGINT UNSIGNED NOT NULL,
        down_mbps_max FLOAT NOT NULL,
        up_mbps_max FLOAT NOT NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
)
COLUMNS = ("temperature", "temperature_min", "temperature_max", "humidity", "humidity_min", "humidity_max", "mbps")
SPEEDTEST_COLUMNS = ("tested_at", "down_mbps", "up_mbps", "ping_ms")
TRAFFIC_COLUMNS = ("slot_start", "seconds", "down_bytes", "up_bytes", "down_mbps_max", "up_mbps_max")


class HistoryError(RuntimeError):
    """The database can't be used; the message is fit to show on a page."""


def summarise(points, start, end):
    """{slot start: {column: value}} from {metric: [(time, value)]}, for slots in start..end."""
    slots = {}
    for metric in METRICS:
        values = {}
        for t, value in points.get(metric, ()):
            # Displays report 0 Mbps until their first speed test.
            if start <= t < end and not (metric == "mbps" and value <= 0):
                values.setdefault(int(t // SLOT_SECONDS) * SLOT_SECONDS, []).append(value)
        for slot, found in values.items():
            row = slots.setdefault(slot, dict.fromkeys(COLUMNS))
            if metric == "mbps":
                row["mbps"] = round(found[-1], 2)
            else:
                row[metric] = round(sum(found) / len(found), 2)
                row[metric + "_min"], row[metric + "_max"] = round(min(found), 2), round(max(found), 2)
    return slots


def summarise_traffic(rows, start, end):
    """{slot start: (seconds, bytes down, bytes up, highest Mbps down, highest up)} from the gateway's
    5-minute rows, for whole slots in start..end."""
    if not rows:
        return {}
    start = max(start, min(r["time"] for r in rows))    # the rows may begin part way through a slot
    slots = {}
    for r in rows:
        slot = int(r["time"] // SLOT_SECONDS) * SLOT_SECONDS
        if slot >= start and slot + SLOT_SECONDS <= end:
            seconds, down, up, down_max, up_max = slots.get(slot, (0, 0, 0, 0, 0))
            slots[slot] = (seconds + int(r["seconds"]), down + int(r["down_bytes"]), up + int(r["up_bytes"]),
                           max(down_max, round(r["down_mbps"], 3)), max(up_max, round(r["up_mbps"], 3)))
    return slots


def _utc(epoch):
    return datetime.fromtimestamp(int(epoch), timezone.utc).replace(tzinfo=None)


def _upsert(cursor, table, columns, keys, rows):
    """Insert rows, replacing any with the same key (the first `keys` columns)."""
    if rows:
        cursor.executemany("INSERT INTO %s (%s) VALUES (%s) ON DUPLICATE KEY UPDATE %s" % (
            table, ", ".join(columns), ", ".join(["%s"] * len(columns)),
            ", ".join("%s = VALUES(%s)" % (c, c) for c in columns[keys:])), rows)


class HistoryDatabase:
    def __init__(self, config):
        self._config = config
        self._ready = False     # tables created

    @property
    def configured(self):
        return bool(self._config.DB_HOST and self._config.DB_USER)

    def _run(self, work):
        """Call work(cursor) in a transaction on its own connection, so any thread can use this."""
        try:
            import pymysql
        except ImportError:
            raise HistoryError("PyMySQL isn't installed: run pip install -r requirements.txt")
        config = self._config
        try:
            connection = pymysql.connect(
                host=config.DB_HOST, port=config.DB_PORT, user=config.DB_USER, password=config.DB_PASSWD or "",
                database=config.DB_NAME, charset="utf8mb4", init_command="SET time_zone = '+00:00'",
                connect_timeout=10, read_timeout=30, write_timeout=30)
            try:
                with connection.cursor() as cursor:
                    if not self._ready:
                        for statement in SCHEMA:
                            cursor.execute(statement)
                        self._ready = True
                    result = work(cursor)
                connection.commit()
                return result
            finally:
                connection.close()
        except (pymysql.MySQLError, OSError) as exc:
            detail = exc.args[-1] if exc.args else exc
            raise HistoryError("Database %s:%s: %s" % (config.DB_HOST, config.DB_PORT, detail))

    def save(self, rows):
        """Write [(node id, group, {slot start: {column: value}})]. Saving a slot again replaces it."""
        def work(cursor):
            for node_id, group, slots in rows:
                cursor.execute("SELECT id, node_group FROM sensor WHERE node_id = %s", (node_id[:64],))
                found = cursor.fetchone()
                if found is None:
                    cursor.execute("INSERT INTO sensor (node_id, node_group) VALUES (%s, %s)", (node_id[:64], group))
                    sensor_id = cursor.lastrowid
                else:
                    sensor_id = found[0]
                    if found[1] != group:
                        cursor.execute("UPDATE sensor SET node_group = %s WHERE id = %s", (group, sensor_id))
                _upsert(cursor, "sensor_history", ("sensor_id", "slot_start") + COLUMNS, 2, [
                    (sensor_id, _utc(slot)) + tuple(row[c] for c in COLUMNS) for slot, row in sorted(slots.items())])
        self._run(work)

    def save_internet(self, tests, traffic):
        """Write speed tests as fetch_wan gives them, and traffic as summarise_traffic does."""
        def work(cursor):
            _upsert(cursor, "internet_speedtest", SPEEDTEST_COLUMNS, 1, [
                (_utc(t["time"]), t["down_mbps"], t["up_mbps"], t["ping_ms"]) for t in tests])
            _upsert(cursor, "internet_traffic", TRAFFIC_COLUMNS, 1, [
                (_utc(slot),) + row for slot, row in sorted(traffic.items())])
        self._run(work)

    def prune(self, before):
        """Delete rows for slots before `before`. Returns how many."""
        def work(cursor):
            cursor.execute("SELECT id FROM sensor")
            deleted = 0
            for (sensor_id,) in cursor.fetchall():
                deleted += cursor.execute("DELETE FROM sensor_history WHERE sensor_id = %s AND slot_start < %s",
                                          (sensor_id, _utc(before))) or 0
            deleted += cursor.execute("DELETE FROM internet_speedtest WHERE tested_at < %s", (_utc(before),)) or 0
            deleted += cursor.execute("DELETE FROM internet_traffic WHERE slot_start < %s", (_utc(before),)) or 0
            return deleted
        return self._run(work)

    def read(self, metric, start, end, step, utc_offset=0):
        """{node id: [(time, average, lowest, highest)]}, one point per `step` seconds that has data.
        `utc_offset` lines long steps up with local midnight. `metric` must be one of METRICS."""
        if metric not in METRICS:
            raise ValueError("Unknown metric %s" % metric)
        low, high = (metric, metric) if metric == "mbps" else (metric + "_min", metric + "_max")
        offset, step = int(utc_offset), int(step)

        def work(cursor):
            cursor.execute("SELECT id, node_id FROM sensor ORDER BY node_id")
            nodes, result = cursor.fetchall(), {}
            for sensor_id, node_id in nodes:
                cursor.execute(
                    "SELECT (UNIX_TIMESTAMP(slot_start) + %d) DIV %d AS step, AVG(%s), MIN(%s), MAX(%s)"
                    " FROM sensor_history WHERE sensor_id = %%s AND slot_start >= %%s AND slot_start < %%s"
                    " AND %s IS NOT NULL GROUP BY step ORDER BY step" % (offset, step, metric, low, high, metric),
                    (sensor_id, _utc(start), _utc(end)))
                points = [(int(n) * step - offset, round(float(a), 2), round(float(lo), 2), round(float(hi), 2))
                          for n, a, lo, hi in cursor.fetchall()]
                if points:
                    result[node_id] = points
            return result
        return self._run(work)

    def read_internet(self, metric, start, end, step, utc_offset=0):
        """{series: [(time, average, lowest, highest)]} for one of INTERNET_METRICS, as read() does."""
        offset, step = int(utc_offset), int(step)

        def work(cursor):
            result = {}
            for series in INTERNET_METRICS[metric][1]:
                if metric == "speedtest":
                    table, when = "internet_speedtest", "tested_at"
                    column = "ping_ms" if series == "ping" else series + "_mbps"
                    figures = "AVG(%s), MIN(%s), MAX(%s)" % (column, column, column)
                else:
                    table, when, column = "internet_traffic", "slot_start", series + "_bytes"
                    figures = ("SUM(%s) * 8 / SUM(seconds) / 1e6, MIN(%s * 8 / seconds / 1e6), MAX(%s_mbps_max)"
                               % (column, column, series))
                cursor.execute(
                    "SELECT (UNIX_TIMESTAMP(%s) + %d) DIV %d AS step, %s FROM %s WHERE %s >= %%s AND %s < %%s"
                    " AND %s IS NOT NULL GROUP BY step ORDER BY step" % (
                        when, offset, step, figures, table, when, when, column), (_utc(start), _utc(end)))
                points = [(int(n) * step - offset, round(float(a), 2), round(float(lo), 2), round(float(hi), 2))
                          for n, a, lo, hi in cursor.fetchall()]
                if points:
                    result[series] = points
            return result
        return self._run(work)

    def traffic_totals(self, start, end):
        """{"down": bytes, "up": bytes} over start..end."""
        def work(cursor):
            cursor.execute("SELECT SUM(down_bytes), SUM(up_bytes) FROM internet_traffic"
                           " WHERE slot_start >= %s AND slot_start < %s", (_utc(start), _utc(end)))
            down, up = cursor.fetchone()
            return {"down": int(down or 0), "up": int(up or 0)}
        return self._run(work)

    def size(self):
        """(rows, bytes on disk, first sensor slot's epoch or None). The first two are the server's estimates."""
        def work(cursor):
            cursor.execute("SELECT SUM(TABLE_ROWS), SUM(DATA_LENGTH + INDEX_LENGTH) FROM information_schema.TABLES"
                           " WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME IN"
                           " ('sensor_history', 'internet_speedtest', 'internet_traffic')")
            rows, size = cursor.fetchone()
            cursor.execute("SELECT id FROM sensor")
            first = []
            for (sensor_id,) in cursor.fetchall():
                cursor.execute("SELECT UNIX_TIMESTAMP(MIN(slot_start)) FROM sensor_history WHERE sensor_id = %s",
                               (sensor_id,))
                first.append(cursor.fetchone()[0])
            first = [int(t) for t in first if t is not None]
            return int(rows or 0), int(size or 0), min(first) if first else None
        return self._run(work)


class HistoryRecorder:
    """Writes finished slots to the database on its own thread, so a slow NAS holds nothing else up."""

    def __init__(self, sensor_store, database, keep_days, get_wan=lambda: None):
        """get_wan() returns the latest fetch_wan result, or None."""
        self._store = sensor_store
        self._get_wan = get_wan
        self._wan_saved = None      # when the last result written was fetched
        self._tested = 0            # time of the last speed test written
        self._traffic_until = 0     # end of the last traffic slot written
        self.database = database
        self.keep_days = keep_days
        self.saved_until = None     # end of the last slot written
        self.error = None
        self._pruned = None
        self._thread = None

    def record(self, now=None):
        """Write everything finished and not yet written. Returns the number of rows."""
        now = time.time() if now is None else now
        written = self._record_sensors(now) + self._record_internet()
        if self._pruned is None or now - self._pruned >= PRUNE_SECONDS:
            deleted = self.database.prune(now - self.keep_days * 86400)
            self._pruned = now
            if deleted:
                logging.info("History: deleted %d rows over %d days old", deleted, self.keep_days)
        return written

    def _record_internet(self):
        wan = self._get_wan()
        if not wan or wan["fetched"] == self._wan_saved:
            return 0
        tests = [t for t in wan["speedtests"] if t["time"] > self._tested and (t["down_mbps"] or t["up_mbps"])]
        traffic = summarise_traffic(wan["throughput_5min"], self._traffic_until - TRAFFIC_OVERLAP_SECONDS,
                                    wan["fetched"])
        if tests or traffic:
            self.database.save_internet(tests, traffic)
        self._wan_saved = wan["fetched"]
        if tests:
            self._tested = max(t["time"] for t in tests)
        if traffic:
            self._traffic_until = max(traffic) + SLOT_SECONDS
        return len(tests) + len(traffic)

    def _record_sensors(self, now):
        end = int((now - SETTLE_SECONDS) // SLOT_SECONDS) * SLOT_SECONDS
        start = max(self.saved_until or 0, end - MEMORY_SECONDS)
        if start >= end:
            return 0
        rows = []
        for node in self._store.snapshot(now=now)["nodes"]:
            if node["group"] != STUB_GROUP:
                slots = summarise(node["history"], start, end)
                if slots:
                    rows.append((node["id"], node["group"], slots))
        if rows:
            self.database.save(rows)
        self.saved_until = end
        return sum(len(slots) for _, _, slots in rows)

    def start(self):
        if self.database.configured and self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="sensor-history", daemon=True)
            self._thread.start()

    def _loop(self):
        while True:
            try:
                self.record()
                if self.error:
                    logging.info("Sensor history: saving again")
                self.error = None
            except Exception as exc:    # keep going: the readings are still in memory
                if str(exc) != self.error:
                    logging.warning("Sensor history not saved, will keep trying: %s", exc)
                self.error = str(exc)
            now = time.time()
            due = (int((now - SETTLE_SECONDS) // SLOT_SECONDS) + 1) * SLOT_SECONDS + SETTLE_SECONDS
            time.sleep(RETRY_SECONDS if self.error else max(1, due - now))
