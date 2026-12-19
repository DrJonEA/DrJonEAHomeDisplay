"""Helpers shared by the web pages: times, sensor nodes, displays, calendar and action replies."""
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from flask import current_app, jsonify, redirect, request, url_for

from .. import calendar_themes
from ..heatmap import ZONE_NAMES, node_zone
from ..stub_sensors import STUB_GROUP

CALENDAR_AHEAD_DAYS = 6


def done(message, endpoint, status=200, **values):
    """Reply to an action: JSON for the pages' script, or back to a page for a plain form post."""
    if request.accept_mimetypes.best == "application/json":
        return jsonify({"message": message}), status
    return redirect(url_for(endpoint, **values))


def _zone():
    return ZoneInfo(current_app.mqtt_service.config.DISPLAY_TIMEZONE)


def clock_time(epoch, pattern="%H:%M"):
    return datetime.fromtimestamp(epoch, _zone()).strftime(pattern) if epoch else "-"


def age(epoch):
    seconds = int(time.time() - epoch)
    if seconds < 120:
        return "%ds" % seconds
    return "%dm" % (seconds // 60) if seconds < 7200 else "%dh" % (seconds // 3600)


def next_run(now, minutes):
    """Epoch of the next scheduled slot (minutes past the hour, UTC, as the scheduler uses)."""
    start = int(now // 60) * 60 + 60
    for offset in range(0, 120 * 60, 60):
        t = start + offset
        if time.gmtime(t).tm_min in minutes:
            return t
    return None


def display_changes():
    """{minute past the hour: tile} for the display schedule. Where two share a minute, the later one
    in the list is sent last, so it's the one that stays."""
    return {minute: tile for tile, minutes in current_app.announcements.items() for minute in minutes}


def tile_ready(tile):
    """False if the schedule would skip the tile now: a heat map with no readings."""
    return not tile.startswith("heatmap/") or current_app.heatmap_ready(tile.partition("/")[2])


def next_announcement():
    """(tile, epoch) of the next scheduled change to what the displays show."""
    now, changes = time.time(), display_changes()
    at, tile = min((next_run(now, [minute]), tile) for minute, tile in changes.items() if tile_ready(tile))
    return tile, at


def sensor_nodes(history=False):
    """Sensor snapshot for the pages; history is left out unless asked for, as it's large.
    Each node also gets its "name", "place", "zone" and "room" from the sensor settings."""
    snapshot = current_app.mqtt_service.sensor_store.snapshot(since=0.0 if history else time.time())
    places = current_app.sensor_config.sensors()
    for node in snapshot["nodes"]:
        node["place"] = places.get(node["id"], {})
        node["name"] = node["place"].get("name") or node["id"]
        node["zone"] = node_zone(node, places)
        node["room"] = ZONE_NAMES.get(node["zone"])
        node["stub"] = node["group"] == STUB_GROUP
    return snapshot


def today():
    return datetime.now(_zone()).date()


def days_ahead():
    return [today() + timedelta(days=n) for n in range(1, CALENDAR_AHEAD_DAYS + 1)]


def calendar_day(day):
    """The calendar theme a date gets, why, and what it takes precedence over."""
    config = current_app.mqtt_service.config
    try:
        theme, others = calendar_themes.describe_day(
            calendar_themes.load_collections(config.CALENDAR_THEMES_DIR), day,
            config.CALENDAR_IMAGE_DIR, config.DISPLAY_TIMEZONE)
    except Exception as exc:  # never let a theme problem take a page down
        return {"date": day, "error": str(exc)}
    return {
        "date": day,
        "title": theme.title or theme.name,
        "collection": theme.collection,
        "collection_description": theme.collection_description,
        # "tolkien: annual 23/11" -> "annual 23/11"
        "rule": theme.rule.split(": ", 1)[-1] if theme.collection else "no rule matched",
        "image": theme.image_path and theme.image_path.rsplit("/", 1)[-1],
        "others": others,
    }
