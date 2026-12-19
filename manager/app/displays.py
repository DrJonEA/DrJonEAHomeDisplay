"""The physical displays: which exist, the topics that reach them, and what each was last told to show.

A display is a sensor node reporting in its panel's topic group: a Cosmic Unicorn publishing on
drjonea/sensor/cosmic/<id> takes commands on drjonea/display/cosmic/<id> (just it),
drjonea/display/cosmic (every Cosmic Unicorn) and drjonea/display (everything).

Displays don't report what they show, so `showing` is the last tile command sent to them.
"""
import json
import threading
import time
from collections import deque

from .display_presets import DISPLAY_TOPIC

LOG_LENGTH = 60
ECHO_SECONDS = 5    # the broker sends our own messages back to us


class Displays:
    def __init__(self, sensor_store):
        self._sensor_store = sensor_store
        self._lock = threading.Lock()
        self._shown = {}                        # topic -> {"tile", "at"}: its last tile command
        self._log = deque(maxlen=LOG_LENGTH)    # newest first

    def devices(self, panel):
        """The panel's displays seen since start-up: [{"id", "stale", "last_seen"}]."""
        if not panel.group:
            return []
        nodes = self._sensor_store.snapshot(since=time.time())["nodes"]
        return [{"id": n["id"], "stale": n["stale"], "last_seen": n["last_seen"]}
                for n in nodes if n["group"] == panel.group]

    def topic(self, panel, display_id=None):
        """Command topic for one display, or for all the panel's displays. ValueError if unknown."""
        if not panel.group:
            raise ValueError("No display topic is set up for the %s panel" % panel.name)
        topic = "%s/%s" % (DISPLAY_TOPIC, panel.group)
        if not display_id:
            return topic
        if display_id not in [d["id"] for d in self.devices(panel)]:
            raise ValueError("Unknown display %s" % display_id)
        return "%s/%s" % (topic, display_id)

    def record(self, topic, payload, received=False, now=None):
        """Note a message sent to, or received on, a display topic."""
        if topic != DISPLAY_TOPIC and not topic.startswith(DISPLAY_TOPIC + "/"):
            return
        now = time.time() if now is None else now
        with self._lock:
            if received and any(e["topic"] == topic and e["payload"] == payload and now - e["at"] < ECHO_SECONDS
                                for e in self._log):
                return
            self._log.appendleft({"at": now, "topic": topic, "payload": payload})
            tile = _tile_shown(payload)
            if tile is not None:
                self._shown[topic] = {"tile": tile, "at": now}

    def log(self):
        with self._lock:
            return [dict(e) for e in self._log]

    def showing(self, panel, display_id=None):
        """{"tile", "at"} of the latest command reaching a display (or all of the panel's), or None.
        `tile` is "" for the display's own clock and status page."""
        topics = [DISPLAY_TOPIC, "%s/%s" % (DISPLAY_TOPIC, panel.group)]
        if display_id:
            topics.append("%s/%s" % (topics[-1], display_id))
        with self._lock:
            return max((self._shown[t] for t in topics if t in self._shown), key=lambda s: s["at"], default=None)


def _tile_shown(payload):
    """Tile path a display command shows ("" for the display's own page), or None if it doesn't change it."""
    try:
        command = json.loads(payload)
        if command.get("layout") == "layout1":
            return ""
        if command.get("layout") != "layout2":
            return None
        data = next(w["data"] for w in command["widgets"] if w.get("type") == "img")
        return data.rsplit(".", 1)[0] if "." in data.rsplit("/", 1)[-1] else data
    except (ValueError, KeyError, TypeError, AttributeError, StopIteration):
        return None
