"""What a display panel has to provide: its size, its image formats and its tiles."""
import re
from io import BytesIO

from ..heatmap import METRICS
from ..images import convert_to_brg565
from ..tile_data import TileNotFound


def encode_png(img):
    """Encoders take a PIL image and return (body, mimetype, extra headers)."""
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue(), "image/png", {}


def encode_brg565(img):
    raw, width, height = convert_to_brg565(img)
    return raw, "application/octet-stream", {"X-Image-Width": str(width), "X-Image-Height": str(height)}


# What a display can be told to fetch: it adds the path to a URL as it stands.
_SAFE_PATH = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*(/[A-Za-z0-9_-][A-Za-z0-9_.-]*)*")


def heatmap_tiles(draw):
    """The heat map entries for a panel's tiles, given its draw(data, metric, zone=None)."""
    tiles = {"heatmap/" + m: lambda data, m=m: draw(data, m) for m in METRICS}
    tiles.update({"heatmap/%s/<zone>" % m: lambda data, zone, m=m: draw(data, m, zone) for m in METRICS})
    return tiles


class Panel:
    """Subclass this per display type and list it in panels/__init__.py.

    `tiles` maps a tile path to a function drawing it. A path segment in <angle brackets> matches
    anything and is passed on, e.g. "env/<node>" calls fn(data, node). `data` is a TileData; the
    function returns a PIL image of exactly width x height.

    `encoders` maps a file extension to an encoder. To give a panel a new wire format, write an
    encoder and add it here: every tile is then served in it.

    Once displays of this type exist, set `group` (their MQTT topic group, as in
    drjonea/display/<group>) and `display_format` (the encoder they download). Until then the
    panel's tiles can be viewed but not sent anywhere.
    """
    name = None         # URL prefix, e.g. "32x32"
    title = None        # shown on the test page
    width = height = None
    physical = True     # False for the pictures made for web pages
    zoom = 3            # how much the debug app enlarges its tiles
    encoders = {"png": encode_png}
    tiles = {}
    group = None
    display_format = None
    overlays = {}       # tile path's first segment -> extra widgets drawn over it by the display

    @property
    def switchable(self):
        return bool(self.group and self.display_format)

    def _match(self, path):
        parts = path.split("/")
        for pattern, draw in self.tiles.items():
            wanted = pattern.split("/")
            if len(wanted) == len(parts) and all(w.startswith("<") or w == p for w, p in zip(wanted, parts)):
                return draw, [p for w, p in zip(wanted, parts) if w.startswith("<")]
        raise TileNotFound("The %s panel has no tile %s" % (self.name, path))

    def render(self, path, data):
        """Draw the tile at `path`, e.g. "weather" or "env/group/cosmic"."""
        draw, args = self._match(path)
        img = draw(data, *args)
        if img.size != (self.width, self.height):
            raise RuntimeError("Tile %s is %dx%d, not %s" % (path, *img.size, self.name))
        return img

    def encoder(self, fmt):
        if fmt not in self.encoders:
            raise TileNotFound("The %s panel has no %s format" % (self.name, fmt))
        return self.encoders[fmt]

    def command(self, path):
        """The MQTT command that makes a display show the tile at `path`."""
        if not self.switchable:
            raise ValueError("%s displays can't be switched yet" % self.name)
        self._match(path)
        if not _SAFE_PATH.fullmatch(path):
            raise ValueError("The displays can't fetch a tile called %s" % path)
        widgets = [{"type": "img", "data": "%s.%s" % (path, self.display_format)}]
        return {"layout": "layout2", "widgets": widgets + self.overlays.get(path.split("/")[0], [])}
