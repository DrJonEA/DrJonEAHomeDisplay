"""What each sensor is called and which zone of the flat it's in. Edited in the debug app.

Kept in a JSON file (Config.SENSOR_CONFIG_FILE):
  {"sensors": {"hallsensor": {"name": "Hall", "zone": "hall"}}}

Zones are the rooms on the heat map's plan (see flat_heatmap.py). Both settings are optional.
"""
import json
import logging
import os
import tempfile
import threading

from .flat_heatmap import ZONES

MAX_NAME = 40


class SensorConfig:
    def __init__(self, path):
        self.path = path
        self._lock = threading.Lock()
        self._data = {"sensors": {}}
        self.error = None       # set if the file can't be read; saving is then refused
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            self._data = {"sensors": {i: dict(place) for i, place in data.get("sensors", {}).items()}}
        except FileNotFoundError:
            pass
        except (OSError, ValueError, AttributeError, TypeError) as exc:
            self.error = "Can't read %s: %s" % (path, exc)
            logging.error(self.error)

    def sensors(self):
        with self._lock:
            return {sensor_id: dict(place) for sensor_id, place in self._data["sensors"].items()}

    def name(self, sensor_id):
        with self._lock:
            return self._data["sensors"].get(sensor_id, {}).get("name") or sensor_id

    def names(self):
        """{sensor id: name} for the sensors that have been given one."""
        return {sensor_id: place["name"] for sensor_id, place in self.sensors().items() if place.get("name")}

    def set_sensor(self, sensor_id, name="", zone=""):
        name = " ".join(name.split())
        if len(name) > MAX_NAME:
            raise ValueError("The name is too long (%d characters at most)" % MAX_NAME)
        if zone and zone not in ZONES:
            raise ValueError("No such room")
        place = {k: v for k, v in (("name", name), ("zone", zone)) if v}
        with self._lock:
            sensors = {k: v for k, v in self._data["sensors"].items() if k != sensor_id}
            if place:
                sensors[sensor_id] = place
            self._save({"sensors": sensors})

    def _save(self, data):
        """Write the file, then use the new settings. A failed write changes nothing."""
        if self.error:
            raise ValueError("Not saved, to avoid overwriting a damaged file. " + self.error)
        folder = os.path.dirname(os.path.abspath(self.path))
        temp = None
        try:
            with tempfile.NamedTemporaryFile("w", dir=folder, suffix=".tmp", delete=False, encoding="utf-8") as f:
                temp = f.name
                json.dump(data, f, indent=2, ensure_ascii=False)
            os.replace(temp, self.path)
        except OSError as exc:
            if temp and os.path.exists(temp):
                os.unlink(temp)
            raise ValueError("Couldn't save: %s" % exc) from None
        self._data = data
