"""The data behind the tiles, independent of any panel's size or layout.

Panels (see app/panels/) call these methods and draw the result. When a tile can't be drawn the
method raises: TileUnavailable (no data yet, HTTP 503), TileNotFound (404), or ValueError for a
badly formed request (400). The images blueprint turns those into responses.
"""
import logging
import os
from datetime import datetime
from zoneinfo import ZoneInfo

from PIL import Image

from . import calendar_themes
from .flat_heatmap import ZONES
from .heatmap import INDOOR, graph_history, zone_readings
from .sensor_store import PROBE_METRICS
from .stub_sensors import STUB_GROUP

# Which readings a node needs at least one of to appear on each kind of sensor tile.
SENSOR_KINDS = {
    "env": ("temperature", "humidity"),
    "net": ("mbps", "rssi"),
    "ping": PROBE_METRICS,
}


class TileNotFound(Exception):
    """No such tile, or it names something that doesn't exist."""


class TileUnavailable(Exception):
    """The tile exists but its data hasn't arrived yet."""


class TileData:
    def __init__(self, scheduler, config, sensor_store, static_dir, sensor_config, get_presence_tracker=lambda: None):
        self._scheduler = scheduler
        self._config = config
        self._sensor_store = sensor_store
        self._static_dir = static_dir
        self._sensor_config = sensor_config
        self._get_presence_tracker = get_presence_tracker

    def _cached(self, name, message):
        value, _, error = self._scheduler.get(name)
        if value is None:
            raise TileUnavailable(error or message)
        return value

    def weather(self):
        return self._cached("weather", "Weather cache warming up")

    def forecast(self):
        """Today's forecast, including the sun and moon events used by the solar tile."""
        return self._cached("forecast", "Forecast cache warming up")

    def wan(self):
        return self._cached("wan", "External network data not available")

    def presence(self):
        # The tracker's own snapshot is updated before an arrival announcement is published, so a
        # display fetching the tile in response sees the new state (the scheduler cache lags).
        tracker = self._get_presence_tracker()
        if tracker is not None and tracker.latest is not None:
            return tracker.latest
        return self._cached("presence", "Presence data not available")

    def calendar(self, day=None):
        """(date, CalendarTheme) for `day` ("yyyy-mm-dd"), or for today in the display's timezone."""
        if day is None:
            day = datetime.now(ZoneInfo(self._config.DISPLAY_TIMEZONE)).date()
        else:
            day = datetime.strptime(day, "%Y-%m-%d").date()
        theme = calendar_themes.resolve_theme(
            calendar_themes.load_collections(self._config.CALENDAR_THEMES_DIR),
            day,
            self._config.CALENDAR_IMAGE_DIR,
            self._config.DISPLAY_TIMEZONE,
        )
        logging.debug("Calendar %s: theme '%s' (%s)", day, theme.name, theme.rule)
        return day, theme

    def _snapshot(self):
        """Sensor nodes, each with the "name" given to it in the debug app (or its ID)."""
        snapshot = self._sensor_store.snapshot()
        for node in snapshot["nodes"]:
            node["name"] = self._sensor_config.name(node["id"])
        return snapshot

    def sensors(self, kind, group=None):
        """Sensor snapshot for an overview tile, optionally only one group's nodes (the topic
        segment after "sensor", e.g. "cosmic")."""
        snapshot = self._snapshot()
        # Stub sensors only show when their group is asked for, never among the real ones.
        snapshot["nodes"] = [n for n in snapshot["nodes"]
                             if (n["group"] == group if group is not None else n["group"] != STUB_GROUP)]
        if not any(m in n["latest"] for n in snapshot["nodes"] for m in SENSOR_KINDS[kind]):
            raise TileUnavailable("No sensor data yet")
        return snapshot

    def sensor_node(self, node_id):
        """Sensor snapshot for one node's tile, checked to contain that node."""
        snapshot = self._snapshot()
        if not any(n["id"] == node_id for n in snapshot["nodes"]):
            raise TileNotFound("Unknown sensor node %s" % node_id)
        return snapshot

    def heatmap(self, metric, zone=None):
        """(values by zone name, 24h history) for a heat map. The history is the given zone's, or the
        indoor average."""
        if zone is not None and zone not in ZONES:
            raise TileNotFound("No room called %s on the plan" % zone)
        values, histories = zone_readings(self._sensor_store.snapshot(), self._sensor_config.sensors(), metric)
        if not any(z in INDOOR for z in values):
            raise TileUnavailable("No live sensor with a %s reading has been placed in an indoor room" % metric)
        return values, graph_history(histories, zone)

    def home_image(self):
        path = os.path.join(self._static_dir, "img", "home.png")
        if not os.path.exists(path):
            raise TileNotFound("File not found")
        with Image.open(path) as img:
            return img.convert("RGB")
