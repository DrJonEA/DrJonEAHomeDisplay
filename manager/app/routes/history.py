"""Sensor and internet history: a page of charts, with its data as JSON or CSV."""
import csv
import io
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from flask import Blueprint, Response, abort, current_app, jsonify, render_template, request

from ..history import INTERNET_METRICS, METRICS, RANGES, SLOT_SECONDS, SPEEDTEST_RANGES, HistoryError
from .context import clock_time


def _choice():
    """(metric, days, end, latest) from the query. `latest`: the period runs up to now."""
    metric = request.args.get("metric", "temperature")
    days = request.args.get("days", 1, type=int)
    if metric not in {**METRICS, **INTERNET_METRICS} or days not in RANGES:
        abort(404)
    now = (int(time.time()) // SLOT_SECONDS + 1) * SLOT_SECONDS
    end = request.args.get("end", type=int)
    if end is None or not 0 < end < now:
        return metric, days, now, True
    return metric, days, end, False


def _read():
    metric, days, end, _ = _choice()
    zone = ZoneInfo(current_app.mqtt_service.config.DISPLAY_TIMEZONE)
    offset = int((datetime.fromtimestamp(end, zone).utcoffset() or timedelta()).total_seconds())
    start, step = end - days * 86400, (SPEEDTEST_RANGES if metric == "speedtest" else RANGES)[days]
    database = current_app.history.database
    if metric in INTERNET_METRICS:
        found = database.read_internet(metric, start, end, step, offset)
        series = [{"id": i, "name": label, "unit": unit, "points": found[i]}
                  for i, (label, unit) in INTERNET_METRICS[metric][1].items() if i in found]
        if metric == "traffic" and series:
            totals = database.traffic_totals(start, end)
            for s in series:
                s["total_bytes"] = totals[s["id"]]
    else:
        names = current_app.sensor_config.names()
        series = [{"id": i, "name": names.get(i, i), "unit": METRICS[metric][1], "points": points}
                  for i, points in database.read(metric, start, end, step, offset).items()]
        series.sort(key=lambda s: s["name"].lower())
    return {"metric": metric, "days": days, "start": start, "end": end, "step": step, "utc_offset": offset,
            # Points further apart than this aren't joined up. Speed tests are often only daily.
            "join": 3 * 86400 if metric == "speedtest" else step * 2.5,
            "shared_scale": metric in METRICS, "series": series}


def create_history_blueprint():
    bp = Blueprint("history", __name__)

    @bp.context_processor
    def shell():
        return {"app_area": "home"}

    @bp.route("/history")
    def page():
        metric, days, end, latest = _choice()
        recorder = current_app.history
        metrics = {key: label for key, (label, _) in METRICS.items()}
        if current_app.wan_enabled or metric in INTERNET_METRICS:
            metrics.update((key, label) for key, (label, _) in INTERNET_METRICS.items())
        pattern = "%a %d %b %H:%M" if days == 1 else "%d %b %Y"
        return render_template(
            "home/history.html", enabled=recorder.database.configured, metrics=metrics, ranges=RANGES, metric=metric,
            days=days, end=None if latest else end, latest=latest, earlier=end - days * 86400,
            later=end + days * 86400, period="%s to %s" % (
                clock_time(end - days * 86400, pattern), "now" if latest else clock_time(end, pattern)),
            error=recorder.error, saved_until=recorder.saved_until,
            timezone=current_app.mqtt_service.config.DISPLAY_TIMEZONE)

    @bp.route("/history/data")
    @bp.route("/history/data.<fmt>")
    def data(fmt="json"):
        """Points are [time, average, lowest, highest], one per `step` seconds that has data."""
        if fmt not in ("json", "csv"):
            abort(404)
        if not current_app.history.database.configured:
            return jsonify({"error": "No database is set up"}), 404
        try:
            found = _read()
        except HistoryError as exc:
            return jsonify({"error": str(exc)}), 503
        if fmt == "json":
            return jsonify(found)
        zone = ZoneInfo(current_app.mqtt_service.config.DISPLAY_TIMEZONE)
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(["time", "id", "name", "unit", "average", "lowest", "highest"])
        for series in found["series"]:
            # A name starting like a formula would run as one in a spreadsheet.
            cells = ["'" + text if text[:1] in "=+-@" else text for text in (series["id"], series["name"])]
            for t, *values in series["points"]:
                writer.writerow([datetime.fromtimestamp(t, zone).isoformat()] + cells + [series["unit"]] + values)
        return Response(out.getvalue(), mimetype="text/csv", headers={
            "Content-Disposition": "attachment; filename=%s-%dd.csv" % (found["metric"], found["days"])})

    return bp
