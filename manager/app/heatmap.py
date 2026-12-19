"""Connects the sensors to the flat's heat map (flat_heatmap.py, which has the plan and colours).

Each sensor is placed in a zone, a room on the plan, in the debug app. A zone's reading is the mean
of its live sensors. Stub sensors only fill zones with no live real sensor.
"""
import time

from .flat_heatmap import MAP, MAP_H, OUTSIDE, W, WALL, ZONES
from .stub_sensors import STUB_GROUP

METRICS = {     # heat map -> the sensor store's reading
    "temperature": "temperature",
    "humidity": "humidity",
    "speed": "mbps",        # the sensor's own speed test
    "ping": "icmp_ms",      # measured by the manager's network sweep
}
UNITS = {"temperature": "°", "humidity": "%", "speed": "Mbps", "ping": "ms"}
ZONE_NAMES = {
    "living": "Lounge", "kitchen": "Kitchen", "hall": "Hall", "entry": "Entry", "bed1": "Bedroom 1",
    "bed2": "Bedroom 2", "bed3": "Bedroom 3", "bath1": "Bathroom 1", "bath2": "Bathroom 2", "balcony": "Balcony",
}
# The balcony is outdoors: always dark grey, and left out of the colour scale and the average.
INDOOR = [zone for zone in ZONES if zone != "balcony"]
HISTORY_SECONDS = 24 * 60 * 60
HISTORY_SLOTS = 96      # 15 minutes each


def reading_text(metric, value):
    """The reading without its unit, e.g. "21.3"."""
    decimal = metric == "temperature" or (metric != "humidity" and value < 9.95)
    return "%.1f" % value if decimal else "%.0f" % value


def _usable(metric, value):
    # Displays report 0 Mbps until their first speed test.
    return value is not None and not (metric == "speed" and value <= 0)


def node_zone(node, places):
    """The zone a sensor is in: as set in the debug app, or built in for a stub sensor. None if not placed."""
    zone = places.get(node["id"], {}).get("zone")
    if zone is None and node.get("group") == STUB_GROUP:
        zone = node["id"].rpartition("-")[2]
    return zone if zone in ZONES else None


def zone_nodes(nodes, places, metric):
    """{zone: [nodes]} with a live reading of `metric`."""
    zones = {}
    for node in nodes:
        zone = node_zone(node, places)
        if zone and not node["stale"] and _usable(metric, node["latest"].get(METRICS[metric])):
            zones.setdefault(zone, []).append(node)
    for zone, found in zones.items():
        zones[zone] = [n for n in found if n["group"] != STUB_GROUP] or found
    return zones


def zone_maps(nodes, places):
    """The METRICS that have a live reading in at least one indoor room."""
    return [metric for metric in METRICS if any(zone in INDOOR for zone in zone_nodes(nodes, places, metric))]


def _mean(values):
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else None


def _history(nodes, metric, now):
    slots = [[] for _ in range(HISTORY_SLOTS)]
    for node in nodes:
        for t, value in node["history"][METRICS[metric]]:
            if not _usable(metric, value):
                continue
            slot = int((t - now + HISTORY_SECONDS) / HISTORY_SECONDS * HISTORY_SLOTS)
            if 0 <= slot <= HISTORY_SLOTS:
                slots[min(slot, HISTORY_SLOTS - 1)].append(value)
    return [_mean(slot) for slot in slots]


def zone_readings(snapshot, places, metric, now=None):
    """(values, histories) by zone name: the current reading, and 96 15-minute means, oldest first."""
    now = time.time() if now is None else now
    zones = zone_nodes(snapshot["nodes"], places, metric)
    return ({zone: _mean([n["latest"][METRICS[metric]] for n in nodes]) for zone, nodes in zones.items()},
            {zone: _history(nodes, metric, now) for zone, nodes in zones.items()})


def indoor_span(values):
    """(lowest, highest) indoor reading, which the colours are spread over."""
    indoor = [v for zone, v in values.items() if zone in INDOOR]
    return min(indoor), max(indoor)


def graph_history(histories, zone=None):
    """One zone's history, or the mean of the indoor zones."""
    if zone:
        return histories.get(zone)
    indoor = [h for z, h in histories.items() if z in INDOOR]
    return [_mean(slot) for slot in zip(*indoor)]


def plan_runs():
    """The plan as horizontal strips, [(zone name or "wall", column, row, length)], for drawing it."""
    names = {number: name for name, number in ZONES.items()}
    names[WALL] = "wall"
    runs = []
    for y in range(MAP_H):
        x = 0
        while x < W:
            end = x
            while end < W and MAP[y][end] == MAP[y][x]:
                end += 1
            if MAP[y][x] != OUTSIDE:
                runs.append((names[MAP[y][x]], x, y, end - x))
            x = end
    return runs


def zone_centres():
    """{zone: (x, y)}: the middle of the largest whole rectangle in each zone, where a label fits best."""
    centres = {}
    for zone, number in ZONES.items():
        best = (0, None)
        for top in range(MAP_H):
            for left in range(W):
                width = W
                for bottom in range(top, MAP_H):
                    run = 0
                    while left + run < W and run < width and MAP[bottom][left + run] == number:
                        run += 1
                    width = run
                    if not width:
                        break
                    area = width * (bottom - top + 1)
                    if area > best[0]:
                        best = (area, (left + width / 2, (top + bottom + 1) / 2, width))
        centres[zone] = best[1]
    return centres


PLAN_RUNS = plan_runs()
ZONE_CENTRES = zone_centres()       # zone -> (x, y, width available)
