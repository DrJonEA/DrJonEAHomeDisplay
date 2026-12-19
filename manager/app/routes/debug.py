"""The debug web app: panel tile tests, display commands, raw sensor data, network tests and settings."""
import json
import time

from flask import Blueprint, abort, current_app, redirect, render_template, request, url_for

from ..display_presets import DISPLAY_TOPIC, PRESETS, preset_payload_json
from ..heatmap import PLAN_RUNS, ZONE_CENTRES, ZONE_NAMES
from ..panels import PANELS
from ..tile_catalogue import tile_sections
from .context import calendar_day, days_ahead, done, next_run, sensor_nodes, today
from .network import network_sweep_context


def _command(form):
    """(payload dict, description) for a display command form. ValueError if it's not usable."""
    kind = form.get("command")
    if kind == "brightness":
        value = form.get("value", "")
        if not value.isdecimal() or int(value) > 100:
            raise ValueError("Brightness must be 0 to 100%")
        level = int(value) / 100
        return {"brightness": level}, "Brightness %d%%" % int(value)   # must be a JSON real
    if kind == "message":
        text = form.get("value", "").strip()
        if not text:
            raise ValueError("Type a message first")
        return {"layout": "layout1", "widgets": [{"type": "txt", "data": text}]}, "Message"
    if kind == "speedtest":
        return {"speedtest": True}, "Speed test"
    raise ValueError("Unknown command")


def _settings(config):
    """[(section, [(setting, value, environment variable)])]. Credentials only as set or not set."""
    def is_set(value):
        return "set" if value else "not set"

    return [
        ("MQTT", [
            ("Broker", "%s:%s" % (config.MQTT_HOST, config.MQTT_PORT), "MQTT_HOST, MQTT_PORT"),
            ("Client ID", is_set(config.MQTT_CLIENT_ID), "MQTT_CLIENT"),
            ("User and password", is_set(config.MQTT_USER and config.MQTT_PASSWD), "MQTT_USER, MQTT_PASSWD"),
            ("Sensor topic", config.SENSOR_TOPIC, "SENSOR_TOPIC"),
            ("Sensor locations", config.SENSOR_CONFIG_FILE, "SENSOR_CONFIG_FILE"),
            ("Stub sensors at start-up", "on" if config.STUB_SENSORS else "off", "STUB_SENSORS"),
        ]),
        ("Sensor history", [
            ("Database", "%s:%s, %s" % (config.DB_HOST, config.DB_PORT, config.DB_NAME) if config.DB_HOST else "not set",
             "DB_HOST, DB_PORT, DB_NAME"),
            ("User and password", is_set(config.DB_USER and config.DB_PASSWD), "DB_USER, DB_PASSWD"),
            ("Kept for", "%d days" % config.HISTORY_DAYS, "HISTORY_DAYS"),
        ]),
        ("Weather and time", [
            ("Google API key", is_set(config.WEATHER_API_KEY), "SMARTCLOCKGOOGLE"),
            ("Location", "%s, %s" % (config.WEATHER_LAT, config.WEATHER_LNG), "WEATHER_LAT, WEATHER_LNG"),
            ("Time zone", config.DISPLAY_TIMEZONE, "DISPLAY_TIMEZONE"),
        ]),
        ("UniFi gateway and family", [
            ("Gateway", "%s, site %s" % (config.UNIFI_HOST, config.UNIFI_SITE), "UNIFI_HOST, UNIFI_SITE"),
            ("Credentials", is_set(config.UNIFI_API_KEY or (config.UNIFI_USER and config.UNIFI_PASSWD)),
             "UNIFI_API_KEY, or UNIFI_USER and UNIFI_PASSWD"),
            ("People file", config.PRESENCE_FILE, "PRESENCE_FILE"),
            ("Made-up presence at start-up", "on" if config.STUB_PRESENCE else "off", "STUB_PRESENCE"),
        ]),
        ("DEFCON", [
            ("Sent every", "%d s" % config.DEFCON_INTERVAL_SECONDS, "DEFCON_INTERVAL_SECONDS"),
            ("Lowest level", config.DEFCON_MIN_LEVEL, "DEFCON_MIN_LEVEL"),
            ("Slow latency", "%g ms" % config.DEFCON_SLOW_LATENCY_MS, "DEFCON_SLOW_LATENCY_MS"),
            ("Slow download", "%g Mbps" % config.DEFCON_SLOW_DOWN_MBPS, "DEFCON_SLOW_DOWN_MBPS"),
            ("Slow upload", "%g Mbps" % config.DEFCON_SLOW_UP_MBPS, "DEFCON_SLOW_UP_MBPS"),
        ]),
        ("Calendar", [
            ("Themes", config.CALENDAR_THEMES_DIR, "CALENDAR_THEMES_DIR"),
            ("Pictures", config.CALENDAR_IMAGE_DIR, "CALENDAR_IMAGE_DIR"),
        ]),
    ]


def create_debug_blueprint(mqtt_service):
    bp = Blueprint("debug", __name__, url_prefix="/debug")

    @bp.context_processor
    def shell():
        return {"app_area": "debug"}

    @bp.route("/")
    def index():
        return redirect(url_for("debug.panels"))

    @bp.route("/panels")
    @bp.route("/panels/<name>")
    def panels(name=None):
        """Every tile a panel can show. Without a name, the first panel."""
        panel = PANELS.get(name) if name else next(iter(PANELS.values()))
        if panel is None:
            abort(404)
        return render_template(
            "debug/panels.html", panel=panel, panels=PANELS.values(), zoom=panel.zoom,
            sections=tile_sections(panel, sensor_nodes()["nodes"], [d.isoformat() for d in days_ahead()]))

    @bp.route("/displays")
    def displays():
        groups = [(panel, current_app.displays.devices(panel)) for panel in PANELS.values() if panel.switchable]
        return render_template("debug/displays.html", groups=groups, defcon=current_app.defcon.snapshot(),
                               defcon_interval=mqtt_service.config.DEFCON_INTERVAL_SECONDS,
                               presets=PRESETS, preset_payload_json=preset_payload_json)

    @bp.route("/displays/command", methods=["POST"])
    def command():
        """Send a brightness, message or speed test command. `target` is <panel> or <panel>/<display>."""
        panel_name, _, display = request.form.get("target", "").partition("/")
        try:
            if panel_name not in PANELS:
                raise ValueError("Choose a display")
            payload, description = _command(request.form)
            topic = current_app.displays.topic(PANELS[panel_name], display or None)
        except ValueError as exc:
            return done(str(exc), "debug.displays", status=400)
        if not mqtt_service.publish(topic, json.dumps(payload)):
            return done("Not connected to the MQTT broker", "debug.displays", status=503)
        return done("%s sent to %s" % (description, display or "all displays"), "debug.displays")

    @bp.route("/displays/defcon", methods=["POST"])
    def defcon():
        """Send a DEFCON level chosen by hand; the next automatic update replaces it."""
        try:
            level = int(request.form.get("level", ""))
            if not mqtt_service.connected:
                return done("Not connected to the MQTT broker", "debug.displays", status=503)
            current_app.defcon.set_manual(level)
        except ValueError:
            return done("DEFCON level must be 1 to 5", "debug.displays", status=400)
        return done("DEFCON %d sent to all displays" % level, "debug.displays")

    @bp.route("/sensors")
    def sensors():
        snapshot = sensor_nodes()
        return render_template("debug/sensors.html", nodes=snapshot["nodes"], rejected=snapshot["rejected"],
                               stubs_running=current_app.stub_sensors.running,
                               groups=sorted({n["group"] for n in snapshot["nodes"] if n.get("group") and not n["stub"]}),
                               sensor_topic=mqtt_service.config.SENSOR_TOPIC,
                               sweep_running=current_app.network_sweep.running)

    @bp.route("/sensors/locations")
    def locations():
        """Name sensors and place them in rooms on the flat's plan."""
        places = current_app.sensor_config.sensors()
        # Include configured sensors that haven't reported since start-up. Stubs place themselves.
        ids = sorted({n["id"] for n in sensor_nodes()["nodes"] if not n["stub"]} | set(places))
        sensors = [dict(places.get(i, {}), id=i) for i in ids]
        wanted = request.args.get("sensor")
        selected = next((s for s in sensors if s["id"] == wanted), sensors[0] if sensors else None)
        return render_template("debug/locations.html", sensors=sensors, selected=selected,
                               error=current_app.sensor_config.error, zones=ZONE_NAMES,
                               runs=PLAN_RUNS, centres=ZONE_CENTRES)

    @bp.route("/sensors/locations/save", methods=["POST"])
    def location_save():
        sensor = request.form.get("sensor", "")
        known = {n["id"] for n in sensor_nodes()["nodes"]} | set(current_app.sensor_config.sensors())
        try:
            if sensor not in known:
                raise ValueError("Unknown sensor")
            current_app.sensor_config.set_sensor(sensor, request.form.get("name", ""), request.form.get("zone", ""))
        except ValueError as exc:
            return done(str(exc), "debug.locations", status=400, sensor=sensor)
        return done("Saved %s" % current_app.sensor_config.name(sensor), "debug.locations", sensor=sensor)

    @bp.route("/sensors/stubs", methods=["POST"])
    def stubs():
        """Switch the made-up sensors on or off."""
        if request.form.get("run") == "on":
            current_app.stub_sensors.start()
            return done("Stub sensors on", "debug.sensors")
        current_app.stub_sensors.stop()
        return done("Stub sensors off, and their readings removed", "debug.sensors")

    @bp.route("/family")
    def family():
        """Try the presence tile with made-up people."""
        return render_template("debug/family.html", stub=current_app.stub_presence.latest, panels=PANELS.values())

    @bp.route("/family/stub", methods=["POST"])
    def family_stub():
        if request.form.get("run") == "on":
            current_app.stub_presence.start()
            return done("Made-up presence on", "debug.family")
        current_app.stub_presence.stop()
        return done("Made-up presence off", "debug.family")

    @bp.route("/family/move", methods=["POST"])
    def family_move():
        name, home = request.form.get("name", ""), request.form.get("home") == "yes"
        try:
            current_app.stub_presence.move(name, home)
        except ValueError as exc:
            return done(str(exc), "debug.family", status=400)
        return done("%s is now %s" % (name, "home" if home else "away"), "debug.family")

    @bp.route("/network")
    def network():
        return render_template("debug/network.html", **network_sweep_context())

    @bp.route("/messages")
    def messages():
        return render_template("debug/messages.html", log=current_app.displays.log(),
                               connected=mqtt_service.connected, default_topic=DISPLAY_TOPIC,
                               subscriptions=mqtt_service.subscription_status)

    @bp.route("/settings")
    def settings():
        now = time.time()
        return render_template(
            "debug/settings.html", settings=_settings(mqtt_service.config), panels=PANELS.values(),
            announcements=sorted((next_run(now, minutes), tile, sorted(set(minutes)))
                                 for tile, minutes in current_app.announcements.items()),
            calendar=[calendar_day(d) for d in [today()] + days_ahead()])

    return bp
