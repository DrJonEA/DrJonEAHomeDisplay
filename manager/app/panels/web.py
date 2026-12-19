"""Pictures for web browsers: 640x400, with smooth text, for the home app's tiles.

Not a physical display. Drawn at twice the size and scaled down, so curves and text are clean, and
shown by the pages at half size or less, so they stay sharp on phones with dense screens. Labels are
no smaller than 30px, to be readable when two tiles share the width of a phone.
"""
import math
import time
import unicodedata
from datetime import datetime

from PIL import Image, ImageDraw, ImageFont, ImageOps

from ..flat_heatmap import MAP, MAP_H, OUTSIDE, WALL, ZONES, ramp_colour
from ..flat_heatmap import W as MAP_W
from ..heatmap import INDOOR, ZONE_CENTRES, ZONE_NAMES, indoor_span
from ..images import (
    CALENDAR_HEIGHT, MOON_DARK_COLOR, MOON_LIT_COLOR, MOON_PHASE_ILLUMINATION, SUN_COLOR, TILE_SIZE,
    _rise_set_fraction,
)
from ..sensor_tiles import (
    LOST_COLOR, NODE_COLORS, STALE_DIM, TREND_SECONDS, _dim, _find_node, _fmt_mbps, latency_color, signal_level,
)
from ..tile_data import SENSOR_KINDS
from .base import Panel, encode_png

WIDTH, HEIGHT = 640, 400
SCALE = 2                   # drawn this much larger, then reduced
MARGIN = 32
BACKGROUND = (13, 16, 26)
INK = (219, 233, 255)
DIM = (147, 166, 202)
LINE = (37, 52, 83)
DOWN, UP = NODE_COLORS[0], NODE_COLORS[1]   # validated as a pair on BACKGROUND
GOOD = (93, 255, 176)
MAX_ROWS = 7
TREND_BUCKETS = 96          # 15 minutes each
TREND_GAP = 8               # lines bridge gaps of up to this many buckets (2 hours)

_fonts = {}


def _font(size):
    if size not in _fonts:
        _fonts[size] = ImageFont.load_default(size)
    return _fonts[size]


def _plain(text):
    """Pillow's built-in font has no accented letters: "Zoë" is drawn as "Zoe"."""
    text = unicodedata.normalize("NFKD", str(text).replace("°", "\0"))
    return "".join(c for c in text if not unicodedata.combining(c)).replace("\0", "°")


class Tile:
    """Drawing helpers in 640x400 coordinates."""

    def __init__(self):
        self.img = Image.new("RGB", (WIDTH * SCALE, HEIGHT * SCALE), BACKGROUND)
        self.draw = ImageDraw.Draw(self.img)

    def done(self):
        return self.img.resize((WIDTH, HEIGHT), Image.Resampling.LANCZOS)

    def text(self, x, y, text, size, color=INK, align="left", max_width=None):
        """Text centred vertically on `y`. Shrunk a little, then cut short, to fit `max_width`.
        Returns its width."""
        text = _plain(text)
        if max_width:
            smallest = max(size * 0.7, 28)
            while size > smallest and self.width(text, size) > max_width:
                size -= 2
            if self.width(text, size) > max_width:
                while text and self.width(text + "...", size) > max_width:
                    text = text[:-1]
                text = text.rstrip() + "..."
        anchor = {"left": "lm", "right": "rm", "center": "mm"}[align]
        self.draw.text((x * SCALE, y * SCALE), text, font=_font(int(size * SCALE)), fill=color, anchor=anchor)
        return self.width(text, size)

    @staticmethod
    def width(text, size):
        return _font(int(size * SCALE)).getlength(text) / SCALE

    def rect(self, x, y, width, height, color, radius=0):
        box = (x * SCALE, y * SCALE, (x + width) * SCALE - 1, (y + height) * SCALE - 1)
        self.draw.rounded_rectangle(box, radius * SCALE, fill=color)

    def circle(self, x, y, radius, fill=None, outline=None, width=3):
        box = [v * SCALE for v in (x - radius, y - radius, x + radius, y + radius)]
        self.draw.ellipse(box, fill=fill, outline=outline, width=width * SCALE)

    def line(self, points, color, width=4):
        if len(points) == 1:
            self.circle(*points[0], width, fill=color)
        self.draw.line([(x * SCALE, y * SCALE) for x, y in points], fill=color, width=width * SCALE, joint="curve")

    def paste(self, img, x, y, width, height, resample=Image.Resampling.LANCZOS):
        img = img.resize((int(width * SCALE), int(height * SCALE)), resample)
        self.img.paste(img, (int(x * SCALE), int(y * SCALE)), img if img.mode == "RGBA" else None)


def _buckets(points, now):
    """24h of (time, value) points averaged into [(bucket, value)]."""
    start, buckets = now - TREND_SECONDS, {}
    for t, v in points:
        if t >= start:
            buckets.setdefault(min(TREND_BUCKETS - 1, int((t - start) / TREND_SECONDS * TREND_BUCKETS)), []).append(v)
    return [(b, sum(vs) / len(vs)) for b, vs in sorted(buckets.items())]


def _trend(tile, series, lo, hi, top, bottom, right):
    """Lines for [(buckets, colour)] on one scale, broken where data is missing."""
    for buckets, color in series:
        run, last = [], None
        for b, v in buckets:
            if last is not None and b - last > TREND_GAP:
                tile.line(run, color)
                run = []
            x = MARGIN + b / (TREND_BUCKETS - 1) * (right - MARGIN)
            run.append((x, bottom - (v - lo) / (hi - lo) * (bottom - top) if hi > lo else (top + bottom) / 2))
            last = b
        if run:
            tile.line(run, color)


# --- Weather ---

def _weather(weather, is_forecast):
    tile = Tile()
    tile.paste(weather["img"].convert("RGBA"), MARGIN - 8, 24, 176, 176)
    main = "%.0f°" % weather["temperature"] if is_forecast else "%.1f°" % weather["temperature"]
    width = tile.text(224, 92, main, 128, max_width=390)
    if is_forecast:
        tile.text(224 + width + 20, 110, "%.0f°" % weather["tempMin"], 64, DIM)
    tile.text(224, 188, weather["text"], 40, DIM, max_width=WIDTH - 224 - MARGIN)
    tile.rect(MARGIN, 236, WIDTH - 2 * MARGIN, 2, LINE)
    kind = weather["precType"]
    label = "Rain" if kind in (None, "NONE", "RAIN") else str(kind).replace("_", " ").capitalize()
    for x, name, value in ((MARGIN, label, "%d%%" % weather["precProb"]),
                           (230, "Wind km/h", "%.0f" % weather["windSpeed"]),
                           (440, "Humidity", "%.0f%%" % weather["humidity"])):
        tile.text(x, 276, name, 32, DIM, max_width=184)
        tile.text(x, 336, value, 64)
    return tile.done()


def _disk(tile, x, y, horizon, above, color, illuminated=1.0, waxing=True):
    """Sun or moon, with only its risen part shown when it's on the horizon."""
    radius, size = 28 * SCALE, 60 * SCALE
    disk = Image.new("L", (size, size), 0)
    ImageDraw.Draw(disk).ellipse((size / 2 - radius, size / 2 - radius, size / 2 + radius, size / 2 + radius), fill=255)
    left, top = int(x * SCALE - size / 2), int(y * SCALE - size / 2)
    edge = int(horizon * SCALE - top)
    disk.paste(0, (0, edge, size, size) if above else (0, 0, size, max(0, edge)))
    face = Image.new("RGB", (size, size), color)
    if illuminated < 1:
        # The shadow's edge is half an ellipse: full width at new moon, straight at the quarters.
        shade = ImageDraw.Draw(face)
        for row in range(-radius, radius + 1):
            half = math.sqrt(radius * radius - row * row)
            edge_x = half * (1 - 2 * illuminated)
            dark = (size / 2 - half, size / 2 + edge_x) if waxing else (size / 2 - edge_x, size / 2 + half)
            shade.line((dark[0], size / 2 + row, dark[1], size / 2 + row), fill=MOON_DARK_COLOR)
    tile.img.paste(face, (left, top), disk)


def draw_solar(data):
    solar = data.forecast()
    tile = Tile()
    horizon, height = HEIGHT / 2, 140
    now = datetime.now().astimezone()
    tile.rect(0, horizon - 1, WIDTH, 2, LINE)
    illuminated, waxing = MOON_PHASE_ILLUMINATION.get(solar.get("moonPhase"), (1.0, True))
    for body, direction, color, text_y in (("sun", -1, SUN_COLOR, 44), ("moon", 1, MOON_LIT_COLOR, HEIGHT - 44)):
        def point(fraction):
            return (MARGIN + fraction * (WIDTH - 2 * MARGIN),
                    horizon + direction * height * math.sin(math.pi * fraction))
        for i in range(1, 40):
            tile.circle(*point(i / 40), 2.5, fill=_dim(color, 0.45))
        fraction = _rise_set_fraction(solar.get(body + "rise"), solar.get(body + "set"), now)
        if fraction is not None:
            lit = (illuminated, waxing) if body == "moon" else ()
            _disk(tile, *point(fraction), horizon, direction < 0, color, *lit)
        tile.text(MARGIN, text_y, solar.get(body + "rise_hhmm") or "--:--", 52)
        tile.text(WIDTH - MARGIN, text_y, solar.get(body + "set_hhmm") or "--:--", 52, align="right")
    tile.text(WIDTH / 2, horizon - 28, "Sun", 32, DIM, "center")
    tile.text(WIDTH / 2, horizon + 28, "Moon", 32, DIM, "center")
    return tile.done()


# --- Calendar ---

def draw_calendar(data, day=None):
    """The theme's picture, the date beside it, and the theme's title underneath."""
    day, theme = data.calendar(day)
    tile = Tile()
    zoom = 12       # whole-number zoom keeps the pixel art even
    if theme.image_path:
        try:
            with Image.open(theme.image_path) as src:
                picture = ImageOps.fit(src.convert("RGB"), (TILE_SIZE, CALENDAR_HEIGHT), method=Image.NEAREST)
            tile.paste(picture, 0, 0, TILE_SIZE * zoom, CALENDAR_HEIGHT * zoom, Image.Resampling.NEAREST)
        except OSError:
            pass    # the date still shows
    centre = (TILE_SIZE * zoom + WIDTH) / 2
    tile.text(centre, 46, day.strftime("%A"), 46, DIM, "center", max_width=236)
    tile.text(centre, 134, str(day.day), 140, align="center")
    tile.text(centre, 224, day.strftime("%B"), 46, DIM, "center", max_width=236)
    tile.text(MARGIN, 332, theme.title or "", 46, max_width=WIDTH - 2 * MARGIN)
    return tile.done()


# --- Sensors ---

def _overview(kind, snapshot, headings, draw_values):
    """One row per node: a dot in its colour, its name, then draw_values(tile, node, y, size, ink)."""
    tile = Tile()
    nodes = [n for n in snapshot["nodes"] if any(m in n["latest"] for m in SENSOR_KINDS[kind])]
    nodes = sorted(nodes, key=lambda n: (n["stale"], n["slot"]))[:MAX_ROWS]
    for x, heading in headings:
        tile.text(x, 34, heading, 30, DIM, "right")
    row = min(72, (HEIGHT - 70) / len(nodes))
    size = min(44, row * 0.68)
    for i, node in enumerate(nodes):
        y = 58 + row * (i + 0.5)
        tile.circle(MARGIN + 10, y, 10, fill=_dim(NODE_COLORS[node["slot"] % len(NODE_COLORS)], STALE_DIM if node["stale"] else 1))
        ink = _dim(INK, STALE_DIM) if node["stale"] else INK
        tile.text(MARGIN + 34, y, node["name"], size, ink, max_width=headings[0][0] - 130 - MARGIN - 34)
        draw_values(tile, node, y, size, ink)
    return tile.done()


def _number(value, pattern="%.0f"):
    return "-" if value is None else pattern % value


def _env_row(tile, node, y, size, ink):
    tile.text(470, y, _number(node["latest"].get("temperature"), "%.1f°"), size, ink, "right")
    tile.text(WIDTH - MARGIN, y, _number(node["latest"].get("humidity"), "%.0f%%"), size, ink, "right")


def _signal(tile, node, x, y, size):
    rssi = node["latest"].get("rssi")
    level = signal_level(rssi) if rssi is not None and not node["stale"] else 0
    for i in range(4):
        height = size * (i + 1) / 4
        tile.rect(x + i * 16, y + size / 2 - height, 11, height, INK if i < level else LINE, 3)


def _net_row(tile, node, y, size, ink):
    mbps = node["latest"].get("mbps")
    tile.text(470, y, "-" if mbps is None else _fmt_mbps(mbps), size, ink, "right")
    _signal(tile, node, WIDTH - MARGIN - 59, y, size * 0.85)


def _ping_row(tile, node, y, size, ink):
    for probe, right in (("icmp", 440), ("mqtt", WIDTH - MARGIN)):
        ms, lost = node["latest"].get(probe + "_ms"), probe + "_loss" in node["latest"]
        width = tile.text(right, y, "lost" if ms is None and lost else _number(ms), size, ink, "right")
        if ms is not None or lost:
            color = LOST_COLOR if ms is None else latency_color(ms, probe)
            tile.circle(right - width - 20, y, 8, fill=_dim(color, STALE_DIM if node["stale"] else 1))


def _draw_env(data, group=None):
    return _overview("env", data.sensors("env", group), ((470, "Temp"), (WIDTH - MARGIN, "Humidity")), _env_row)


def _draw_net(data, group=None):
    return _overview("net", data.sensors("net", group), ((470, "Mbps"), (WIDTH - MARGIN, "Signal")), _net_row)


def _draw_ping(data, group=None):
    return _overview("ping", data.sensors("ping", group), ((440, "Ping ms"), (WIDTH - MARGIN, "MQTT ms")), _ping_row)


def _node_detail(data, node_id, metric, main, second_label, second, pattern):
    """One node: its main reading large, a second reading, and the main one's last 24 hours."""
    node = _find_node(data.sensor_node(node_id), node_id)
    ink = _dim(INK, STALE_DIM) if node["stale"] else INK
    tile = Tile()
    color = NODE_COLORS[node["slot"] % len(NODE_COLORS)]
    tile.circle(MARGIN + 10, 44, 10, fill=color)
    tile.text(MARGIN + 34, 44, node["name"], 42, DIM, max_width=400)
    if node["stale"]:
        tile.text(WIDTH - MARGIN, 44, "Offline", 32, LOST_COLOR, "right")
    tile.text(MARGIN, 134, main(node["latest"].get(metric)), 108, ink, max_width=380)
    tile.text(WIDTH - MARGIN, 104, second_label, 32, DIM, "right")
    tile.text(WIDTH - MARGIN, 154, second(node["latest"]), 56, ink, "right")

    buckets = _buckets(node["history"][metric], time.time())
    if buckets:
        lo, hi = min(v for _, v in buckets), max(v for _, v in buckets)
        top, bottom, right = 230, HEIGHT - 36, WIDTH - MARGIN - 110
        for y, value in ((top, hi), (bottom, lo)) if hi > lo else (((top + bottom) / 2, hi),):
            tile.rect(MARGIN, y, right - MARGIN, 2, LINE)
            tile.text(WIDTH - MARGIN, y, pattern % value, 32, DIM, "right")
        _trend(tile, [(buckets, color)], lo, hi, top, bottom, right)
    return tile.done()


def draw_env_node(data, node_id):
    return _node_detail(data, node_id, "temperature", lambda v: _number(v, "%.1f°"), "Humidity",
                        lambda latest: _number(latest.get("humidity"), "%.0f%%"), "%.1f°")


def draw_net_node(data, node_id):
    return _node_detail(data, node_id, "mbps", lambda v: "-" if v is None else _fmt_mbps(v) + " Mbps", "Signal dBm",
                        lambda latest: _number(latest.get("rssi")), "%.1f")


def draw_ping_node(data, node_id):
    return _node_detail(data, node_id, "icmp_ms", lambda v: _number(v, "%.0f ms"), "MQTT ms",
                        lambda latest: _number(latest.get("mqtt_ms")), "%.0f")


def draw_heatmap(data, metric, zone=None):
    """The flat's plan coloured by room, with each reading written in its room and a colour scale."""
    values, _ = data.heatmap(metric, zone)
    tile, cell, left, top = Tile(), 19, 16, 12
    low, high = span = indoor_span(values)
    names = {number: name for name, number in ZONES.items()}
    grey = (50, 50, 54)     # no sensor, or outdoors

    def color(name):
        if name not in values or name not in INDOOR:
            return grey
        return _dim(ramp_colour(metric, values[name], span), 0.85 if zone in (None, name) else 0.4)

    # Rooms first grow into the walls, leaving thin ones; then their own squares go on top.
    for grow in (0.4, 0):
        for y in range(MAP_H):
            for x in range(MAP_W):
                if MAP[y][x] not in (OUTSIDE, WALL):
                    size = cell * (1 + 2 * grow)
                    tile.rect(left + (x - grow) * cell, top + (y - grow) * cell, size, size, color(names[MAP[y][x]]))

    for name, (x, y, width) in ZONE_CENTRES.items():
        fill = color(name)
        ink = (0, 0, 0) if 0.3 * fill[0] + 0.59 * fill[1] + 0.11 * fill[2] > 110 else (255, 255, 255)
        if name not in values:
            tile.text(left + x * cell, top + y * cell, "-", 30, DIM, "center")
            continue
        # A decimal where it fits; the narrow rooms get whole degrees.
        text = "%.1f°" % values[name] if metric == "temperature" else "%.0f%%" % values[name]
        if tile.width(text, 32) > (width + 0.6) * cell:
            text = "%.0f°" % values[name] if metric == "temperature" else "%.0f" % values[name]
        tile.text(left + x * cell, top + y * cell, text, 32, ink, "center")

    pattern = "%.1f°" if metric == "temperature" else "%.0f%%"
    y = HEIGHT - 30
    text = ZONE_NAMES[zone] if zone else "Indoors, low to high"
    tile.text(left, y, text, 30, INK, max_width=320)
    start, length = 420, 130
    tile.text(start - 10, y, pattern % low, 28, DIM, "right")
    for i in range(length):
        tile.rect(start + i, y - 9, 1, 18, _dim(ramp_colour(metric, i, (0, length - 1)), 0.85))
    tile.text(start + length + 10, y, pattern % high, 28, DIM)
    return tile.done()


# --- Internet and family ---

def draw_wan(data):
    """Last speed test and latency, then 24 hours of traffic on one scale."""
    wan = data.wan()
    last = wan.get("last_speedtest") or {}
    tile = Tile()
    # The coloured keys beside "Down" and "Up" are also the chart's legend.
    for x, label, value, key in ((MARGIN, "Down Mbps", last.get("down_mbps"), DOWN),
                                 (256, "Up Mbps", last.get("up_mbps"), UP),
                                 (470, "Latency", wan.get("latency_ms"), None)):
        if key:
            tile.rect(x, 41, 22, 6, key, 3)
        tile.text(x + (32 if key else 0), 44, label, 30, DIM)
        tile.text(x, 108, _number(value) + (" ms" if label == "Latency" and value is not None else ""), 68,
                  max_width=WIDTH - MARGIN - x if label == "Latency" else 196)
    points, now = wan.get("throughput_5min", []), time.time()
    series = [(_buckets([(p["time"], p[key]) for p in points], now), color)
              for key, color in (("up_mbps", UP), ("down_mbps", DOWN))]
    values = [v for buckets, _ in series for _, v in buckets]
    if values:
        top, bottom, right, peak = 212, HEIGHT - 36, WIDTH - MARGIN - 90, max(max(values), 0.1)
        tile.text(MARGIN, 178, "Traffic, last 24 hours", 30, DIM)
        for y, value in ((top, peak), (bottom, 0)):
            tile.rect(MARGIN, y, right - MARGIN, 2, LINE)
            tile.text(WIDTH - MARGIN, y, "%.0f" % value if value >= 10 or not value else "%.1f" % value, 32, DIM, "right")
        _trend(tile, series, 0, peak, top, bottom, right)
    return tile.done()


def draw_presence(data):
    tile = Tile()
    half = WIDTH / 2
    tile.rect(half - 1, 32, 2, HEIGHT - 64, LINE)
    presence = data.presence()
    people = presence.get("people", [])
    guests = [p for p in presence.get("guests", []) if p.get("home")]
    for x, title, group in ((MARGIN, "Home", [p for p in people if p.get("home")] + guests),
                            (half + MARGIN, "Away", [p for p in people if not p.get("home")])):
        tile.text(x, 48, title, 42, DIM)
        # Guests get 60% of the height, below the family.
        sizes = [0.6 if person.get("guest") else 1 for person in group]
        unit = min(80, 290 / max(sum(sizes), 1))
        bottom = 88
        for person, size in zip(group, sizes):
            step = unit * size
            radius = step * 0.4
            y = bottom + step / 2
            bottom += step
            home = person.get("home")
            tile.circle(x + radius, y, radius, fill=None, outline=GOOD if home else DIM, width=3)
            tile.text(x + radius, y, person["letter"], radius, GOOD if home else DIM, "center")
            name = person["name"] + (" ?" if home is None else "")     # not read from the gateway yet
            tile.text(x + radius * 2 + 16, y, name, min(44, step * 0.6), INK if home else DIM,
                      max_width=half - MARGIN - radius * 2 - 32)
    return tile.done()


# --- Static tiles ---

def draw_home(data):
    tile = Tile()
    house = data.home_image()
    sky = house.convert("L").point(lambda level: 0 if level else 255)
    house.paste(BACKGROUND, (0, 0), sky)
    tile.paste(house, MARGIN, 72, 256, 256, Image.Resampling.NEAREST)
    tile.text(328, 170, "Dr Jon EA", 56)
    tile.text(328, 234, "Home Display", 44, DIM, max_width=WIDTH - 328 - 16)
    return tile.done()


def draw_pride(data):
    tile = Tile()
    colors = [(228, 3, 3), (255, 140, 0), (255, 237, 0), (0, 128, 38), (36, 64, 142), (115, 41, 130)]
    for i, color in enumerate(colors):
        top, bottom = round(HEIGHT * i / 6), round(HEIGHT * (i + 1) / 6)
        tile.rect(0, top, WIDTH, bottom - top, color)
    return tile.done()


class WebPanel(Panel):
    name = "web"
    title = "Web"
    width, height = WIDTH, HEIGHT
    physical = False
    zoom = 0.5
    encoders = {"png": encode_png}
    tiles = {
        "home": draw_home,
        "weather": lambda data: _weather(data.weather(), is_forecast=False),
        "forecast": lambda data: _weather(data.forecast(), is_forecast=True),
        "solar": draw_solar,
        "cal": draw_calendar,
        "cal/<day>": draw_calendar,
        "env": _draw_env,
        "env/group/<group>": _draw_env,
        "env/<node>": draw_env_node,
        "net": _draw_net,
        "net/group/<group>": _draw_net,
        "net/<node>": draw_net_node,
        "ping": _draw_ping,
        "ping/group/<group>": _draw_ping,
        "ping/<node>": draw_ping_node,
        "heatmap/temperature": lambda data: draw_heatmap(data, "temperature"),
        "heatmap/humidity": lambda data: draw_heatmap(data, "humidity"),
        "heatmap/temperature/<zone>": lambda data, zone: draw_heatmap(data, "temperature", zone),
        "heatmap/humidity/<zone>": lambda data, zone: draw_heatmap(data, "humidity", zone),
        "wan": draw_wan,
        "presence": draw_presence,
        "pride": draw_pride,
    }
