"""Made-up temperature, humidity, network speed and ping sensors, for developing the heat map without hardware.

They feed the sensor store as if their messages had come over MQTT, on drjonea/sensor/stub/stub-<zone>,
with a day of history so graphs are full straight away. Nothing is published to the broker. Bedroom 3,
bathroom 1 and the entry have none, so "no data" can be seen too.

Switch them on and off on the debug app's Sensors page, or start with STUB_SENSORS=1.
"""
import json
import math
import threading
import time

STUB_GROUP = "stub"
TOPIC = "drjonea/sensor/" + STUB_GROUP
REPORT_SECONDS = 30
BACKFILL_SECONDS = 24 * 60 * 60
BACKFILL_STEP = 5 * 60

# zone: (mean C, daily swing C, hour it's warmest, mean % humidity, daily swing %)
ZONES = {
    "living": (21.3, 1.6, 20, 45, 4),
    "kitchen": (22.5, 2.2, 18, 52, 9),
    "bed1": (18.5, 1.2, 15, 50, 5),
    "bed2": (19.2, 1.4, 16, 48, 5),
    "hall": (19.8, 0.8, 19, 46, 3),
    "bath2": (20.9, 1.5, 8, 62, 12),
    "balcony": (8.4, 4.0, 14, 74, 10),
}

NETWORK = {     # zone: (Mbps, ping ms), worse further from the router in the hall
    "living": (8.5, 14), "kitchen": (6.2, 31), "bed1": (4.8, 52), "bed2": (7.1, 22),
    "hall": (11.5, 6), "bath2": (3.4, 88), "balcony": (1.6, 140),
}


def reading(zone, t):
    """The zone's made-up reading at time `t`: a daily cycle plus slow wobble, the same every time."""
    temp, temp_swing, peak, humidity, humidity_swing = ZONES[zone]
    hours = t / 3600
    day = math.cos((hours - peak) / 24 * 2 * math.pi)
    wobble = math.sin(hours * 2.3 + peak) + 0.5 * math.sin(hours * 7.1 + temp)
    return {
        "temperature": round(temp + temp_swing * day + 0.15 * wobble, 1),
        "humidity": round(min(99, max(1, humidity - humidity_swing * day + 0.8 * wobble)), 1),
        "mbps": round(NETWORK[zone][0] * (1 + 0.1 * wobble), 2),
    }


def ping(zone, t):
    return round(NETWORK[zone][1] * (1 + 0.15 * math.sin(t / 3600 * 3.1 + ZONES[zone][0])), 1)


class StubSensors:
    def __init__(self, sensor_store):
        self._store = sensor_store
        self._lock = threading.Lock()
        self._stop = None       # set while running

    @property
    def running(self):
        return self._stop is not None

    def _report(self, t):
        for zone in ZONES:
            node_id = "%s-%s" % (STUB_GROUP, zone)
            payload = json.dumps({"id": node_id, **reading(zone, t)}).encode()
            self._store.ingest("%s/%s" % (TOPIC, node_id), payload, now=t)
            self._store.record_probe(node_id, {"icmp_ms": ping(zone, t), "icmp_loss": 0}, now=t)

    def start(self):
        with self._lock:
            if self.running:
                return
            now = time.time()
            for ago in range(BACKFILL_SECONDS, 0, -BACKFILL_STEP):
                self._report(now - ago)
            self._report(now)
            self._stop = threading.Event()
            threading.Thread(target=self._run, args=(self._stop,), name="stub-sensors", daemon=True).start()

    def _run(self, stop):
        while not stop.wait(REPORT_SECONDS):
            with self._lock:
                if stop.is_set():
                    return      # stopped while waiting for the lock: don't bring the nodes back
                self._report(time.time())

    def stop(self):
        with self._lock:
            if self.running:
                self._stop.set()
                self._stop = None
            self._store.remove_group(STUB_GROUP)
