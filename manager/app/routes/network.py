"""Network sweep routes: status (JSON), manual re-runs, and page context."""
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from flask import Blueprint, current_app, jsonify, request

from ..network_sweep import STAGE_LABELS, STAGES
from .context import done, next_run

RUN_CHOICES = {"all": STAGES, "speed": ("speed",), "ping": ("mqtt", "icmp")}


def network_sweep_context():
    """Template variables for the network sweep panel."""
    sweep = current_app.network_sweep
    tz = ZoneInfo(current_app.mqtt_service.config.DISPLAY_TIMEZONE)

    def fmt_time(epoch):
        return datetime.fromtimestamp(epoch, tz).strftime("%a %H:%M:%S") if epoch else "-"

    runs = sweep.runs()
    for run in runs:
        run["stage_text"] = ", ".join(STAGE_LABELS[s] for s in run["stages"])
        run["speed_summary"] = ", ".join(
            "%s %.1f" % (node_id, r["speed"]["mbps"])
            for node_id, r in sorted(run["nodes"].items())
            if r["speed"] and r["speed"].get("mbps") is not None
        ) or "-"
    return {
        "sweep_running": sweep.running,
        "sweep_runs": runs,
        "sweep_last": runs[0] if runs else None,
        "sweep_next": next_run(time.time(), sweep.schedule_minutes) if sweep.schedule_minutes else None,
        "fmt_time": fmt_time,
    }


def create_network_blueprint():
    bp = Blueprint("network", __name__)

    @bp.route("/network-sweep")
    def status():
        ctx = network_sweep_context()
        return jsonify({"running": ctx["sweep_running"], "next_run": ctx["sweep_next"], "runs": ctx["sweep_runs"]})

    @bp.route("/network-sweep/run", methods=["POST"])
    def run():
        stages = RUN_CHOICES.get(request.form.get("stages", "all"), STAGES)
        started = current_app.network_sweep.start(
            stages=stages, trigger="manual",
            group=request.form.get("group") or None, node=request.form.get("node") or None)
        return done("Network test started" if started else "A network test is already running",
                    "debug.network", status=200 if started else 409)

    return bp
