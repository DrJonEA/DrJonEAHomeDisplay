"""flat_heatmap.py - flat No. 5 as a 32x32 LED heatmap (Cosmic Display server side).

Layout (rows):
  0-16  floor plan, one colour per room; dark grey where there's no sensor
  18-19 colour scale, from the lowest reading to the highest
  20    marker for the highlighted room's value
  21-25 lowest reading (left) and highest reading (right), coloured to match
  26-31 last 24 hours as a line graph (auto-scaled, coloured by value)

No dependencies. render() returns raw RGB bytes (32*32*3); to_png() wraps a
frame as a PNG so the server can share it over HTTP for the displays to fetch.
"""
import math

W, H = 32, 32
MAP_H = 17

OUTSIDE, WALL = 0, 1
BALCONY, BED3, BATH1, BED1, BED2, KITCHEN, LIVING, HALL, ENTRY, BATH2 = range(2, 12)

ZONES = {
    "balcony": BALCONY, "bed3": BED3, "bath1": BATH1, "bed1": BED1,
    "bed2": BED2, "kitchen": KITCHEN, "living": LIVING, "hall": HALL,
    "entry": ENTRY, "bath2": BATH2,
}
ZONE_LABEL = {BALCONY: "Balc", BED3: "Bed3", BATH1: "Bath", BED1: "Bed1",
              BED2: "Bed2", KITCHEN: "Kitch", LIVING: "Lounge", HALL: "Hall",
              ENTRY: "Entry", BATH2: "Bath2"}

MAP = (
    ( 1,  1,  1,  1,  1,  1,  1,  1,  1,  1,  1,  1,  1,  1,  1,  1,  1,  1,  1,  1,  1,  1,  1,  1,  1,  1,  1,  1,  1,  1,  1,  1),
    ( 1,  2,  2,  2,  2,  2,  1,  5,  5,  5,  5,  5,  5,  1,  6,  6,  6,  6,  6,  1,  7,  7,  7,  7,  1,  8,  8,  8,  8,  8,  8,  1),
    ( 1,  2,  2,  2,  2,  2,  1,  5,  5,  5,  5,  5,  5,  1,  6,  6,  6,  6,  6,  1,  7,  7,  7,  7,  1,  8,  8,  8,  8,  8,  8,  1),
    ( 1,  1,  1,  2,  1,  1,  1,  5,  5,  5,  5,  5,  5,  1,  6,  6,  6,  6,  6,  1,  7,  7,  7,  7,  1,  8,  8,  8,  8,  8,  8,  1),
    ( 1,  3,  3,  3,  3,  3,  1,  5,  5,  5,  5,  5,  5,  1,  6,  6,  6,  6,  6,  1,  7,  7,  7,  7,  1,  8,  8,  8,  8,  8,  8,  1),
    ( 1,  3,  3,  3,  3,  3,  1,  5,  5,  5,  5,  5,  5,  1,  6,  6,  6,  6,  6,  1,  7,  7,  7,  7,  1,  8,  8,  8,  8,  8,  8,  1),
    ( 1,  3,  3,  3,  3,  3,  1,  5,  5,  5,  5,  5,  5,  1,  6,  6,  6,  6,  6,  1,  7,  7,  7,  7,  1,  8,  8,  8,  8,  8,  8,  1),
    ( 1,  3,  3,  3,  3,  3,  1,  5,  5,  5,  5,  5,  5,  1,  6,  6,  6,  6,  6,  1,  7,  7,  7,  7,  1,  8,  8,  8,  8,  8,  8,  1),
    ( 1,  1,  1,  1,  1,  9,  1,  5,  5,  5,  5,  5,  5,  1,  6,  6,  6,  6,  6,  1,  7,  7,  7,  7,  1,  8,  8,  8,  8,  8,  8,  1),
    ( 1,  4,  4,  4,  1,  9,  1,  1,  1,  5,  1,  1,  1,  1,  1,  1,  6,  1,  1,  1,  1,  7,  1,  1,  1,  8,  8,  8,  8,  8,  8,  1),
    ( 1,  4,  4,  4,  4,  9,  9,  9,  9,  9,  9,  9,  9,  9,  9,  9,  9,  9,  9,  9,  9,  9,  9,  9,  8,  8,  8,  8,  8,  8,  8,  1),
    ( 1,  4,  4,  4,  1,  9,  9,  9,  9,  9,  9,  9,  9,  9,  9,  9,  9,  9,  9,  9,  9,  9,  9,  9,  9,  8,  8,  8,  8,  8,  8,  1),
    ( 1,  1,  1,  1,  1,  9,  9,  1,  1,  1, 11,  1,  1,  1,  1,  1,  1,  1,  1,  1,  1,  1,  1,  1,  1,  1,  1,  1,  1,  1,  1,  1),
    ( 0,  0,  0,  0,  1, 10, 10,  1, 11, 11, 11, 11, 11, 11,  1,  0,  0,  0,  0,  0,  0,  0,  0,  0,  0,  0,  0,  0,  0,  0,  0,  0),
    ( 0,  0,  0,  0, 10, 10, 10,  1, 11, 11, 11, 11, 11, 11,  1,  0,  0,  0,  0,  0,  0,  0,  0,  0,  0,  0,  0,  0,  0,  0,  0,  0),
    ( 0,  0,  0,  0,  1, 10, 10,  1, 11, 11, 11, 11, 11, 11,  1,  0,  0,  0,  0,  0,  0,  0,  0,  0,  0,  0,  0,  0,  0,  0,  0,  0),
    ( 0,  0,  0,  0,  1,  1,  1,  1,  1,  1,  1,  1,  1,  1,  1,  0,  0,  0,  0,  0,  0,  0,  0,  0,  0,  0,  0,  0,  0,  0,  0,  0),
)

# metric -> (min, max, unit, 5 colour stops). render() stretches the colours over the current
# lowest to highest reading instead of min to max.
RAMPS = {
    "temperature": (14.0, 28.0, "C",
                    [(0, 40, 255), (0, 200, 220), (0, 220, 60), (255, 200, 0), (255, 30, 0)]),
    "humidity":    (30.0, 75.0, "%",
                    [(255, 120, 0), (200, 200, 0), (0, 220, 60), (0, 160, 200), (0, 40, 255)]),
    "network":     (0.0, 100.0, "Mb",
                    [(255, 0, 0), (255, 90, 0), (255, 200, 0), (120, 230, 0), (0, 230, 40)]),
    # Green is good: the fastest speed, and the shortest ping.
    "speed":       (0.0, 20.0, "Mb",
                    [(255, 0, 0), (255, 90, 0), (255, 200, 0), (120, 230, 0), (0, 230, 40)]),
    "ping":        (0.0, 200.0, "ms",
                    [(0, 230, 40), (120, 230, 0), (255, 200, 0), (255, 90, 0), (255, 0, 0)]),
}

WALL_COLOUR = (50, 50, 60)
NO_DATA_COLOUR = (24, 24, 24)


def ramp_position(value, lo, hi):
    """Where value is between lo and hi, 0 to 1. The middle if they're the same."""
    return min(1.0, max(0.0, (value - lo) / (hi - lo))) if hi > lo else 0.5


def ramp_colour(metric, value, span=None):
    """span: (low, high) to spread the colours over; None = the metric's fixed range.
    Readings outside it get the end colours."""
    stops = RAMPS[metric][3]
    t = ramp_position(value, *(span or RAMPS[metric][:2]))
    f = t * 4
    i = min(3, int(f))
    u = f - i
    a, b = stops[i], stops[i + 1]
    return tuple(int(a[k] + (b[k] - a[k]) * u) for k in range(3))


def _scale(c, k):
    return tuple(int(v * k) for v in c)


def rssi_to_score(dbm):
    """Map Wi-Fi RSSI (-90..-40 dBm) onto the 0-100 network scale."""
    return (dbm + 90.0) * 2.0


# 3x5 pixel font; each glyph is 5 rows of bit strings. '.' is 1px wide.
_FONT = {
    "0": ["111", "101", "101", "101", "111"], "1": ["010", "110", "010", "010", "111"],
    "2": ["111", "001", "111", "100", "111"], "3": ["111", "001", "111", "001", "111"],
    "4": ["101", "101", "111", "001", "001"], "5": ["111", "100", "111", "001", "111"],
    "6": ["111", "100", "111", "101", "111"], "7": ["111", "001", "010", "010", "010"],
    "8": ["111", "101", "111", "101", "111"], "9": ["111", "101", "111", "001", "111"],
    "-": ["000", "000", "111", "000", "000"], ".": ["0", "0", "0", "0", "1"],
    " ": ["0", "0", "0", "0", "0"],
}


def _text_width(s):
    return sum(len(_FONT[ch][0]) + 1 for ch in s) - 1 if s else 0


def _text(px, s, x, y, colour):
    for ch in s:
        g = _FONT[ch]
        for r, bits in enumerate(g):
            for c, b in enumerate(bits):
                if b == "1" and 0 <= x + c < W:
                    px(x + c, y + r, colour)
        x += len(g[0]) + 1


def fmt(metric, value):
    """Number text that fits in about 15px (half the display width)."""
    if metric == "temperature":
        s = f"{value:.1f}"
        return s if _text_width(s) <= 14 else f"{value:.0f}"
    if metric in ("speed", "ping") and value < 9.95:
        return f"{value:.1f}"
    return f"{value:.0f}"


def _graph(px, history, metric, top, height, brightness, colours=None):
    n = len(history)
    cols = []
    for x in range(W):                      # resample to 32 columns
        a = int(x * n / W)
        b = max(a + 1, int((x + 1) * n / W))
        seg = [h for h in history[a:b]
               if h is not None and not (isinstance(h, float) and math.isnan(h))]
        cols.append(sum(seg) / len(seg) if seg else None)
    vals = [c for c in cols if c is not None]
    if not vals:
        return
    lo, hi = min(vals), max(vals)
    span = (hi - lo) or 1.0

    def yof(val):
        return top + height - 1 - round((val - lo) / span * (height - 1))

    prev = None
    for x, val in enumerate(cols):
        if val is None:
            prev = None
            continue
        y = yof(val)
        c = _scale(ramp_colour(metric, val, colours), brightness)
        y0, y1 = (y, y) if prev is None else (min(y, prev), max(y, prev))
        for yy in range(y0, y1 + 1):        # join steps so the line is continuous
            px(x, yy, c)
        prev = y


def to_png(frame, scale=1):
    """Wrap a raw RGB frame as PNG bytes (scale>1 for a bigger preview)."""
    import struct, zlib
    w, h = W * scale, H * scale
    raw = bytearray()
    for y in range(h):
        raw.append(0)
        row = frame[(y // scale) * W * 3:(y // scale + 1) * W * 3]
        for x in range(W):
            raw += row[x * 3:x * 3 + 3] * scale
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b""))


def render(values, metric="temperature", highlight=None, history=None,
           minmax_zones=None, brightness=0.6, text_brightness=0.8):
    """values: dict of zone name (or zone id) -> reading; missing/None/NaN = no sensor.
    highlight: zone name/id drawn at full brightness and marked on the scale.
    history: readings over the last 24h, oldest first (any count, any spacing
             assumed even); resampled to 32 columns. None/NaN entries = gaps.
    minmax_zones: zones to include in the low/high readout, e.g. leave out
             the balcony with [z for z in ZONES if z != "balcony"]. None = all.
             The colours are spread from that low to that high, and other zones are dark grey.
    Returns bytes of length 32*32*3."""
    v = {}
    for k, x in values.items():
        z = ZONES[k] if isinstance(k, str) else k
        if x is not None and not (isinstance(x, float) and math.isnan(x)):
            v[z] = x
    hz = ZONES.get(highlight, highlight) if highlight is not None else None

    if minmax_zones is None:
        coloured = v
    else:
        coloured = {z: v[z] for z in v if z in {ZONES.get(n, n) for n in minmax_zones}}
    pool = list(coloured.values())
    span = (min(pool), max(pool)) if pool else RAMPS[metric][:2]

    frame = bytearray(W * H * 3)

    def px(x, y, c):
        i = (y * W + x) * 3
        frame[i:i + 3] = bytes(c)

    for y in range(MAP_H):
        for x in range(W):
            z = MAP[y][x]
            if z == WALL:
                px(x, y, WALL_COLOUR)
            elif z != OUTSIDE:
                if z in coloured:
                    k = 1.0 if z == hz else brightness
                    px(x, y, _scale(ramp_colour(metric, v[z], span), k))
                else:
                    px(x, y, NO_DATA_COLOUR)

    for x in range(W):                      # colour scale, rows 18-19
        c = _scale(ramp_colour(metric, x, (0, W - 1)), brightness)
        px(x, 18, c)
        px(x, 19, c)

    if hz in coloured:                             # marker, row 20
        px(round(ramp_position(v[hz], *span) * (W - 1)), 20, (200, 200, 200))

    if pool:                                # min left, max right, rows 21-25
        vmin, vmax = span
        _text(px, fmt(metric, vmin), 0, 21, _scale(ramp_colour(metric, 0, (0, 1)), text_brightness))
        s = fmt(metric, vmax)
        _text(px, s, W - _text_width(s), 21, _scale(ramp_colour(metric, 1, (0, 1)), text_brightness))

    if history:                             # 24h graph, rows 26-31
        _graph(px, history, metric, top=26, height=6, brightness=brightness, colours=span)

    return bytes(frame)


def label(values, metric, zone):
    """Short text for the readout rows, e.g. ('Lounge', '21.3C')."""
    z = ZONES.get(zone, zone)
    unit = RAMPS[metric][2]
    val = values.get(zone, values.get(z))
    return ZONE_LABEL[z], ("--" if val is None else f"{val:.1f}{unit}" if metric == "temperature" else f"{val:.0f}{unit}")


if __name__ == "__main__":
    import math as _m
    demo = {"living": 21.3, "kitchen": 22.5, "bed1": 18.5, "bed2": 19.2,
            "hall": 19.8, "bath2": 20.9, "balcony": 8.4}
    day = [19.5 + 2.5 * _m.sin((i / 96) * 2 * _m.pi - 1.8) for i in range(96)]  # 15-min samples
    indoor = [z for z in ZONES if z != "balcony"]
    f = render(demo, "temperature", highlight="living", history=day, minmax_zones=indoor)
    open("flat_heatmap_demo.png", "wb").write(to_png(f, scale=10))
    print("wrote flat_heatmap_demo.png")

    # Sharing over HTTP, e.g. with the standard library:
    #   from http.server import BaseHTTPRequestHandler, HTTPServer
    #   class H(BaseHTTPRequestHandler):
    #       def do_GET(self):
    #           body = to_png(render(...)) if self.path == "/flat.png" else render(...)
    #           self.send_response(200)
    #           self.send_header("Content-Type", "image/png" if self.path == "/flat.png"
    #                            else "application/octet-stream")
    #           self.end_headers(); self.wfile.write(body)
    #   HTTPServer(("", 8080), H).serve_forever()
