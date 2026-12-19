"""Flask application factory for the display manager."""
import json
import logging
import os
import time
from zoneinfo import ZoneInfo

from flask import Flask

from .config import Config
from .display_presets import DISPLAY_TOPIC, get_preset, preset_payload_json
from .displays import Displays
from .heatmap import zone_maps
from .history import HistoryDatabase, HistoryRecorder
from .mqtt_service import MqttService
from .routes.api import create_api_blueprint
from .routes.debug import create_debug_blueprint
from .routes.history import create_history_blueprint
from .routes.home import create_home_blueprint
from .routes.images_routes import create_images_blueprint
from .routes.network import create_network_blueprint
from .routes.presence import create_presence_blueprint
from .routes.wan import create_wan_blueprint
from .scheduler import DataScheduler
from .sensor_config import SensorConfig
from .stub_presence import StubPresence
from .stub_sensors import StubSensors
from .defcon import DefconMonitor
from .network_sweep import NetworkSweep
from .presence import PresenceTracker, arrival_text, load_people
from .tile_data import TileData
from .unifi import UniFiClient, fetch_wan
from .timezone_service import publish_utc_offset
from .weather import fetch_forecast, fetch_weather

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEATHER_SCHEDULE_MINUTES = [0, 15, 30, 45]
FORECAST_SCHEDULE_MINUTES = [0, 30]
TZ_CHECK_SCHEDULE_MINUTES = list(range(60))

# Independent schedules for re-announcing (re-publishing) a preset over MQTT, regardless of
# whether the underlying cached data changed - e.g. so a display that missed/rebooted stays in sync.
WEATHER_ANNOUNCE_MINUTES = list(range(5, 60, 5))
FORECAST_ANNOUNCE_MINUTES = list(range(1, 60, 5))
SOLAR_ANNOUNCE_MINUTES = [3, 18, 33, 48]
CALENDAR_ANNOUNCE_MINUTES = [0]
# Heat maps, in the minutes left over. They avoid the network sweep's minute and the one after it, and the
# speed map follows soon after a sweep. Each is skipped while no indoor room has a live reading for it.
HEATMAP_ANNOUNCE_MINUTES = {
    "temperature": [2, 22, 32, 52],
    "humidity": [13, 23, 43, 53],
    "speed": [12, 42],
}
# Network sweep (MQTT ping, ICMP ping, speed tests) every 10 minutes, on minutes no announce uses:
# announces make every display download a tile over HTTP, which would skew the measurements.
NETWORK_SWEEP_MINUTES = list(range(7, 60, 10))
# External network (UniFi gateway + cloud pings) every 5 minutes, matching the gateway's 5-minute
# traffic reports, on minutes no other job uses.
WAN_MINUTES = list(range(4, 60, 5))

# How long "<name> is home" stays on the displays, with scheduled tiles waiting until it ends. Keep it well under a minute.
ARRIVAL_HOLD_SECONDS = 30


def create_app(config=None):
    config = config or Config()
    app = Flask(
        __name__,
        template_folder=os.path.join(BASE_DIR, "templates"),
        static_folder=os.path.join(BASE_DIR, "static"),
    )

    mqtt_service = MqttService(config)
    app.mqtt_service = mqtt_service
    app.displays = Displays(mqtt_service.sensor_store)
    app.stub_sensors = StubSensors(mqtt_service.sensor_store)    # switched on from main.py or the debug app
    # Saves sensor and internet history to MariaDB, if it's set up (started from main.py).
    app.history = HistoryRecorder(mqtt_service.sensor_store, HistoryDatabase(config), config.HISTORY_DAYS,
                                  get_wan=lambda: app.scheduler.get("wan")[0] if app.wan_enabled else None)
    app.sensor_config = SensorConfig(config.SENSOR_CONFIG_FILE)
    mqtt_service.on_display_message = app.displays.record

    weather_preset = get_preset("weather")

    def fetch_and_announce_weather():
        weather = fetch_weather(config.WEATHER_API_KEY, config.WEATHER_LAT, config.WEATHER_LNG)
        # Push the weather preset so displays switch to/refresh the weather tile whenever the cache updates.
        mqtt_service.publish(DISPLAY_TOPIC, preset_payload_json(weather_preset))
        return weather

    scheduler = DataScheduler()
    scheduler.register("weather", fetch_and_announce_weather, WEATHER_SCHEDULE_MINUTES, changes_display=True)
    scheduler.register(
        "forecast",
        lambda: fetch_forecast(config.WEATHER_API_KEY, config.WEATHER_LAT, config.WEATHER_LNG, config.DISPLAY_TIMEZONE),
        FORECAST_SCHEDULE_MINUTES,
    )
    scheduler.register(
        "tz_offset",
        lambda: publish_utc_offset(mqtt_service, DISPLAY_TOPIC, config.DISPLAY_TIMEZONE),
        TZ_CHECK_SCHEDULE_MINUTES,
    )

    def announce(preset_key):
        mqtt_service.publish(DISPLAY_TOPIC, preset_payload_json(get_preset(preset_key)))
        return preset_key

    scheduler.register("announce_weather", lambda: announce("weather"), WEATHER_ANNOUNCE_MINUTES, changes_display=True)
    scheduler.register("announce_forecast", lambda: announce("forecast"), FORECAST_ANNOUNCE_MINUTES, changes_display=True)
    scheduler.register("announce_solar", lambda: announce("solar"), SOLAR_ANNOUNCE_MINUTES, changes_display=True)
    scheduler.register("announce_calendar", lambda: announce("calendar"), CALENDAR_ANNOUNCE_MINUTES, changes_display=True)

    def heatmap_ready(metric):
        nodes = mqtt_service.sensor_store.snapshot(since=time.time())["nodes"]
        return metric in zone_maps(nodes, app.sensor_config.sensors())

    def announce_heatmap(metric):
        return announce("heatmap_" + metric) if heatmap_ready(metric) else None

    for metric, minutes in HEATMAP_ANNOUNCE_MINUTES.items():
        scheduler.register("announce_heatmap_" + metric, lambda m=metric: announce_heatmap(m), minutes,
                           changes_display=True)
    app.heatmap_ready = heatmap_ready
    app.arrival_hold_seconds = ARRIVAL_HOLD_SECONDS
    # When the schedule next changes what the displays show (for the web pages).
    app.announcements = {
        "weather": WEATHER_ANNOUNCE_MINUTES + WEATHER_SCHEDULE_MINUTES,
        "forecast": FORECAST_ANNOUNCE_MINUTES,
        "solar": SOLAR_ANNOUNCE_MINUTES,
        "cal": CALENDAR_ANNOUNCE_MINUTES,
        **{"heatmap/" + metric: minutes for metric, minutes in HEATMAP_ANNOUNCE_MINUTES.items()},
    }
    network_sweep = NetworkSweep(mqtt_service, mqtt_service.sensor_store)
    network_sweep.schedule_minutes = NETWORK_SWEEP_MINUTES
    scheduler.register("network_sweep", lambda: network_sweep.start(trigger="schedule"), NETWORK_SWEEP_MINUTES)
    app.network_sweep = network_sweep
    app.wan_enabled = UniFiClient.configured(config)
    app.wan_minutes = WAN_MINUTES
    if app.wan_enabled:
        unifi_client = UniFiClient(config)
        scheduler.register("wan", lambda: fetch_wan(
            unifi_client, config.WAN_PING_TARGETS, tz=ZoneInfo(config.DISPLAY_TIMEZONE)), WAN_MINUTES)

    def announce_arrival(names):
        # Presence tile plus a scrolling "<name> is home". This is the only time the tile is sent
        # automatically: it isn't on the announce schedule.
        payload = {"layout": "layout2", "duration": ARRIVAL_HOLD_SECONDS, "widgets": [
            {"type": "img", "data": "presence.brg565"},
            {"type": "txt", "data": arrival_text(names)},
        ]}
        if mqtt_service.publish(DISPLAY_TOPIC, json.dumps(payload)):
            scheduler.hold_display(ARRIVAL_HOLD_SECONDS)
        logging.info("Presence: announced %s", arrival_text(names))

    # Made-up people, switched on from main.py or the debug app.
    app.stub_presence = StubPresence(on_arrival=announce_arrival)

    # Family presence: every minute, with its own UniFi session (the scheduler can be refreshed
    # from request threads, and requests sessions aren't thread-safe).
    app.presence_error = None
    app.presence_enabled = False
    app.presence_tracker = None
    if app.wan_enabled:
        if os.path.exists(config.PRESENCE_FILE):
            try:
                people, grace = load_people(config.PRESENCE_FILE)

                def real_arrival(names):
                    if not app.stub_presence.running:   # the tile is showing made-up people
                        announce_arrival(names)

                tracker = PresenceTracker(UniFiClient(config), people, grace, on_arrival=real_arrival)
                scheduler.register("presence", tracker.update, list(range(60)))
                app.presence_tracker = tracker
                app.presence_enabled = True
            except (ValueError, KeyError, OSError) as exc:
                app.presence_error = "Can't read %s: %s" % (config.PRESENCE_FILE, exc)
                logging.error(app.presence_error)
        else:
            app.presence_error = "No people file at %s" % config.PRESENCE_FILE
    else:
        app.presence_error = "Needs the UniFi settings (UNIFI_API_KEY, or UNIFI_USER and UNIFI_PASSWD)"
        if os.path.exists(config.PRESENCE_FILE):
            logging.warning("Family presence: %s exists but the UniFi settings aren't in this process's "
                            "environment, so presence and the external network view are off", config.PRESENCE_FILE)
    # Future sources (sunrise/sunset, moonrise/moonset) register here the same way.
    app.scheduler = scheduler

    # Central DEFCON status, sent every 30s (started from main.py with the other background threads).
    app.defcon = DefconMonitor(
        config, mqtt_service, DISPLAY_TOPIC,
        get_presence=lambda: app.presence_tracker.latest if app.presence_tracker else None,
        get_wan=lambda: scheduler.get("wan")[:2] if app.wan_enabled else (None, None),
        is_paused=lambda: network_sweep.running,
    )

    app.register_blueprint(create_home_blueprint(mqtt_service))
    app.register_blueprint(create_history_blueprint())
    app.register_blueprint(create_debug_blueprint(mqtt_service))
    app.register_blueprint(create_api_blueprint(mqtt_service))
    tile_data = TileData(scheduler, config, mqtt_service.sensor_store, app.static_folder, app.sensor_config,
                         get_presence_tracker=lambda: (
                             app.stub_presence if app.stub_presence.running else app.presence_tracker))
    app.register_blueprint(create_images_blueprint(tile_data))
    app.register_blueprint(create_network_blueprint())
    app.register_blueprint(create_wan_blueprint())
    app.register_blueprint(create_presence_blueprint())

    return app
