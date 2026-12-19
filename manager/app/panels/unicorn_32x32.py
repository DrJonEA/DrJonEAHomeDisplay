"""Pimoroni Cosmic Unicorn, 32x32. The drawing is in app/images.py and the app/*_tiles.py modules."""
from PIL import Image

from .. import flat_heatmap, images, presence_tiles, sensor_tiles, wan_tiles
from ..heatmap import INDOOR
from .base import Panel, encode_brg565, encode_png


def _heatmap(data, metric, zone=None):
    values, history = data.heatmap(metric, zone)
    frame = flat_heatmap.render(values, metric, highlight=zone, history=history, minmax_zones=INDOOR)
    return Image.frombytes("RGB", (flat_heatmap.W, flat_heatmap.H), frame)


class CosmicUnicornPanel(Panel):
    name = "32x32"
    title = "Cosmic Unicorn"
    width = height = 32
    encoders = {"png": encode_png, "brg565": encode_brg565}
    group = "cosmic"
    display_format = "brg565"
    overlays = {
        "cal": [{"type": "clock"}],
        "pride": [{"type": "txt", "data": "Pride"}, {"type": "clock"}],
    }
    tiles = {
        "home": lambda data: data.home_image(),
        "weather": lambda data: images.generate_weather_image(data.weather(), isForecast=False),
        "forecast": lambda data: images.generate_weather_image(data.forecast(), isForecast=True),
        "solar": lambda data: images.generate_solar_image(data.forecast()),
        "cal": lambda data: images.generate_calendar_image(*data.calendar()),
        "cal/<day>": lambda data, day: images.generate_calendar_image(*data.calendar(day)),
        "env": lambda data: sensor_tiles.generate_env_overview(data.sensors("env")),
        "env/group/<group>": lambda data, group: sensor_tiles.generate_env_overview(data.sensors("env", group)),
        "env/<node>": lambda data, node: sensor_tiles.generate_env_detail(data.sensor_node(node), node),
        "net": lambda data: sensor_tiles.generate_net_overview(data.sensors("net")),
        "net/group/<group>": lambda data, group: sensor_tiles.generate_net_overview(data.sensors("net", group)),
        "net/<node>": lambda data, node: sensor_tiles.generate_net_detail(data.sensor_node(node), node),
        "ping": lambda data: sensor_tiles.generate_ping_overview(data.sensors("ping")),
        "ping/group/<group>": lambda data, group: sensor_tiles.generate_ping_overview(data.sensors("ping", group)),
        "ping/<node>": lambda data, node: sensor_tiles.generate_ping_detail(data.sensor_node(node), node),
        "heatmap/temperature": lambda data: _heatmap(data, "temperature"),
        "heatmap/humidity": lambda data: _heatmap(data, "humidity"),
        "heatmap/temperature/<zone>": lambda data, zone: _heatmap(data, "temperature", zone),
        "heatmap/humidity/<zone>": lambda data, zone: _heatmap(data, "humidity", zone),
        "wan": lambda data: wan_tiles.generate_wan_tile(data.wan()),
        "presence": lambda data: presence_tiles.generate_presence_tile(data.presence()),
        "pride": lambda data: images.generate_pride_image(),
        "test": lambda data: images.generate_test_image(),
    }
