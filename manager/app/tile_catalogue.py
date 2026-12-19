"""Lists the tiles a panel can show right now, with readable names, for the web pages."""
from .heatmap import INDOOR, ZONE_NAMES, zone_nodes
from .tile_data import SENSOR_KINDS

LABELS = {
    "home": "Home", "weather": "Weather now", "forecast": "Forecast", "solar": "Sun and moon",
    "cal": "Calendar", "env": "Climate", "net": "Wi-Fi speed", "ping": "Ping", "wan": "Internet",
    "presence": "Who's home", "pride": "Pride",
    "heatmap/temperature": "Temperature map", "heatmap/humidity": "Humidity map",
    "heatmap/speed": "Wi-Fi speed map", "heatmap/ping": "Ping map", "test": "Test pattern",
}
SECTIONS = {"<group>": "Sensor groups", "<node>": "Sensor nodes", "<zone>": "Heat map by room", "<day>": "Calendar ahead"}


def tile_label(path, names=None):
    """"env/hallsensor" -> "Hall: Climate", given the sensors' `names` by ID."""
    if path in LABELS:
        return LABELS[path]
    if path.startswith("heatmap/"):
        base, _, zone = path.rpartition("/")
        return "%s: %s" % (ZONE_NAMES.get(zone, zone), LABELS.get(base, base))
    kind, _, rest = path.partition("/")
    label = LABELS.get(kind, kind)
    if not rest:
        return label
    last = rest.split("/")[-1]
    is_node = kind in SENSOR_KINDS and "/" not in rest
    return "%s: %s" % ((names or {}).get(last, last) if is_node else last, label)


def tile_sections(panel, nodes, days):
    """[(section title, [tile path])], with placeholders like env/<node> filled in from the sensor
    `nodes` and ISO `days` given."""
    places = {n["id"]: n["place"] for n in nodes}

    def having_data(kind):
        return [n for n in nodes if any(m in n["latest"] for m in SENSOR_KINDS[kind])]

    fill = {
        "<day>": lambda kind: days,
        "<group>": lambda kind: sorted({n["group"] for n in having_data(kind) if n.get("group")}),
        "<zone>": lambda kind: [z for z in ZONE_NAMES if z in INDOOR and z in zone_nodes(nodes, places, kind)],
        "<node>": lambda kind: [n["id"] for n in having_data(kind)],
    }
    sections = {"Tiles": []}
    sections.update({title: [] for title in SECTIONS.values()})
    for pattern in panel.tiles:
        base, _, last = pattern.rpartition("/")
        if last in fill:
            sections[SECTIONS[last]] += ["%s/%s" % (base, v) for v in fill[last](base.split("/")[1 if last == "<zone>" else 0])]
        else:
            sections["Tiles"].append(pattern)
    return [(title, paths) for title, paths in sections.items() if paths]
