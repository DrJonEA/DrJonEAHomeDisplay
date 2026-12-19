"""The Schedule page: when displays change, and when data is collected."""
import time

from flask import current_app

from ..history import SETTLE_SECONDS, SLOT_SECONDS
from ..network_sweep import STAGE_LABELS
from .context import display_changes, next_run, sensor_nodes, tile_ready

UPCOMING_MINUTES = 30


def describe(minutes):
    """Minutes past the hour in words: [1, 6, ... 56] -> "Every 5 minutes, from :01"."""
    minutes = sorted(set(minutes))
    gap = 60 // len(minutes)
    if len(minutes) == 60:
        return "Every minute"
    if len(minutes) == 1:
        return "Hourly, at :%02d" % minutes[0]
    if len(minutes) > 4 and minutes == list(range(minutes[0], 60, gap)):
        return "Every %d minutes, from :%02d" % (gap, minutes[0])
    return ", ".join(":%02d" % m for m in minutes)


def _collections(now):
    """[{name, what, when, last, next, status, bad}] for each kind of data the manager gathers."""
    app, rows = current_app, []

    def add(name, what, when, last=None, due=None, status="OK", bad=False):
        rows.append({"name": name, "what": what, "when": when, "last": last, "next": due, "status": status, "bad": bad})

    def scheduled(source, name, what, off=None):
        minutes = app.scheduler.minutes(source)
        if minutes is None:
            return add(name, what, "-", status=off or "Not set up")
        _, updated, error = app.scheduler.get(source)
        add(name, what, describe(minutes), updated, next_run(now, minutes),
            "Failed: %s" % error if error else "OK" if updated else "Waiting for the first read", bool(error))

    nodes = [n for n in sensor_nodes()["nodes"] if not n["stub"]]
    live = sum(not n["stale"] for n in nodes)
    add("Sensors", "Temperature, humidity and signal, sent by each sensor", "As they report",
        max((n["last_seen"] for n in nodes), default=None),
        status="%d of %d reporting" % (live, len(nodes)) if nodes else "None have reported yet", bad=live < len(nodes))

    sweep = app.network_sweep
    runs = sweep.runs()
    latest = runs[0] if runs else None
    add("Network tests", ", ".join(STAGE_LABELS.values()) + " for each sensor", describe(sweep.schedule_minutes),
        latest and latest["started"], next_run(now, sweep.schedule_minutes),
        "Waiting for the first run" if not latest else
        {"running": "Running now", "done": "OK", "no nodes": "No sensors to test"}.get(latest["status"], "Failed"),
        bool(latest) and latest["status"] == "failed")

    scheduled("weather", "Weather", "Current conditions")
    scheduled("forecast", "Forecast", "Today's forecast, sun and moon")
    scheduled("wan", "Internet", "Speed tests, traffic and latency from the UniFi gateway")
    scheduled("presence", "Family", "Who is home, from the UniFi gateway")

    history = app.history
    if history.database.configured:
        due = (int((now - SETTLE_SECONDS) // SLOT_SECONDS) + 1) * SLOT_SECONDS
        add("History", "Saves sensor and internet readings to the database", describe(range(0, 60, SLOT_SECONDS // 60)),
            history.saved_until, due, "Failed: %s" % history.error if history.error else
            "OK" if history.saved_until else "Waiting for the first save", bool(history.error))
    else:
        add("History", "Saves sensor and internet readings to the database", "-", status="Not set up")
    return rows


def schedule_context():
    """Template variables for the Schedule page."""
    now = time.time()
    shown = {}      # tile -> the minutes it ends up showing, as one tile can replace another
    for minute, tile in display_changes().items():
        shown.setdefault(tile, []).append(minute)
    panels = [{"tile": tile, "when": describe(minutes), "count": len(minutes), "next": next_run(now, minutes),
               "ready": tile_ready(tile)} for tile, minutes in shown.items()]
    start, ready, upcoming = int(now // 60) * 60 + 60, {p["tile"]: p["ready"] for p in panels}, []
    changes = display_changes()
    for at in range(start, start + UPCOMING_MINUTES * 60, 60):
        tile = changes.get(time.gmtime(at).tm_min)
        if tile and ready[tile]:
            upcoming.append((at, tile))
    return {"panels": sorted(panels, key=lambda p: p["next"]), "upcoming": upcoming,
            "upcoming_minutes": UPCOMING_MINUTES, "collections": _collections(now),
            "defcon_seconds": current_app.mqtt_service.config.DEFCON_INTERVAL_SECONDS,
            "arrival_seconds": current_app.arrival_hold_seconds, "presence_enabled": current_app.presence_enabled}
