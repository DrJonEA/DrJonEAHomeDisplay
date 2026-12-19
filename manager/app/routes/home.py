"""The household web app: status at a glance, and switching what the displays show."""
import json
import time

from flask import Blueprint, abort, current_app, render_template, request

from ..heatmap import zone_maps
from ..panels import PANELS, WEB
from ..tile_catalogue import tile_label, tile_sections
from ..tile_data import TileNotFound
from .context import (
    age, calendar_day, clock_time, days_ahead, done, next_announcement, sensor_nodes, today,
)
from .presence import presence_context
from .schedule import schedule_context
from .wan import wan_context

# Tiles for setting displays up rather than for everyday use.
HIDDEN_TILES = {"test"}


def _display_status():
    """Every display on every switchable panel, with what it was last told to show."""
    displays = current_app.displays
    names = current_app.sensor_config.names()
    return [dict(device, panel=panel, name=names.get(device["id"], device["id"]), showing=displays.showing(panel, device["id"]))
            for panel in PANELS.values() if panel.switchable for device in displays.devices(panel)]


def _rooms():
    """Nodes with climate readings, plus their 24h temperature range."""
    rooms = []
    for node in sensor_nodes(history=True)["nodes"]:
        if "temperature" in node["latest"] or "humidity" in node["latest"]:
            temps = [v for _, v in node["history"]["temperature"]]
            node["range"] = (min(temps), max(temps)) if temps else None
            rooms.append(node)
    # Real sensors first, then stubs.
    return sorted(rooms, key=lambda r: (r["stub"], r["name"].lower()))


def create_home_blueprint(mqtt_service):
    bp = Blueprint("home", __name__)

    @bp.context_processor
    def shell():
        return {"app_area": "home"}

    @bp.route("/")
    def index():
        scheduler = current_app.scheduler
        return render_template(
            "home/index.html",
            displays=_display_status(),
            next_tile=next_announcement(),
            defcon=current_app.defcon.snapshot(),
            weather=scheduler.get("weather")[0],
            forecast=scheduler.get("forecast")[0],
            rooms=_rooms(),
            calendar=calendar_day(today()),
            **wan_context(),
            **presence_context(),
        )

    @bp.route("/displays")
    def displays():
        panel = PANELS.get(request.args.get("panel") or next(iter(PANELS)))
        if panel is None or not panel.physical:
            abort(404)
        devices = current_app.displays.devices(panel)
        selected = request.args.get("display")
        if selected not in [d["id"] for d in devices]:
            selected = None
        sections = [(title, [p for p in paths if p not in HIDDEN_TILES]) for title, paths in tile_sections(
            panel, sensor_nodes()["nodes"], [d.isoformat() for d in days_ahead()])]
        return render_template(
            "home/displays.html", panels=[p for p in PANELS.values() if p.physical], panel=panel, devices=devices, selected=selected,
            showing=current_app.displays.showing(panel, selected) if panel.switchable else None,
            next_tile=next_announcement(), sections=sections)

    @bp.route("/displays/show", methods=["POST"])
    def show():
        """Show a tile on one display, or on all of a panel's."""
        panel = PANELS.get(request.form.get("panel", ""))
        display, tile = request.form.get("display") or None, request.form.get("tile", "")
        back = {"panel": panel.name if panel else None, "display": display}
        try:
            if panel is None:
                raise ValueError("Unknown panel")
            command, topic = panel.command(tile), current_app.displays.topic(panel, display)
        except (ValueError, TileNotFound) as exc:
            return done(str(exc), "home.displays", status=400, **back)
        if not mqtt_service.publish(topic, json.dumps(command)):
            return done("Not connected to the MQTT broker, so nothing was sent", "home.displays", status=503, **back)
        return done("Sent to %s" % (display or "all displays"), "home.displays", **back)

    @bp.route("/rooms")
    def rooms():
        # From every sensor, as some only report a network speed.
        maps = zone_maps(sensor_nodes()["nodes"], current_app.sensor_config.sensors())
        return render_template("home/rooms.html", rooms=_rooms(), maps=["heatmap/" + metric for metric in maps])

    @bp.route("/family")
    def family():
        return render_template("home/family.html", **presence_context())

    @bp.route("/schedule")
    def schedule():
        return render_template("home/schedule.html", **schedule_context())

    @bp.route("/internet")
    def internet():
        return render_template("home/internet.html", **wan_context())

    @bp.app_context_processor
    def helpers():
        # Changes each minute, so a page left open fetches fresh tiles.
        names = current_app.sensor_config.names()
        return {"tile_label": lambda path: tile_label(path, names), "sensor_names": names, "web_panel": WEB, "age": age, "clock_time": clock_time, "minute": int(time.time() // 60)}

    return bp
