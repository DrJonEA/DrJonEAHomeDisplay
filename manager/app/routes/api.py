"""JSON/SSE API routes (publish, latest, events, sensors, speedtest)."""
import json

from flask import Blueprint, Response, current_app, jsonify, request, stream_with_context

from ..heatmap import node_zone
from .context import done


def create_api_blueprint(mqtt_service):
    bp = Blueprint("api", __name__)

    @bp.route("/publish", methods=["POST"])
    def publish():
        topic = request.form.get("topic", mqtt_service.config.MQTT_TOPIC)
        payload = request.form.get("payload", "")
        if not payload:
            return done("Nothing to send: the payload is empty", "debug.messages", status=400)
        if not mqtt_service.publish(topic, payload):
            return done("Not connected to the MQTT broker", "debug.messages", status=503)
        return done("Sent to %s" % topic, "debug.messages")

    @bp.route("/defcon")
    def defcon():
        """Current DEFCON level, the reasons for it, and when it was last sent."""
        return jsonify(current_app.defcon.snapshot())

    @bp.route("/speedtest", methods=["POST"])
    def speedtest():
        # Upload sink for speed tests. The client labels the body as JSON but
        # it isn't, so never call get_json()/request.json/request.form here.
        # Read the raw stream in chunks and discard it so the full upload is
        # received without buffering it in memory.
        stream = request.stream
        while stream.read(64 * 1024):
            pass
        return "", 200

    @bp.route("/sensors")
    def sensors():
        """Cached sensor nodes with latest values and history (?since=<epoch secs> trims history),
        and the name and heat map zone of each."""
        try:
            since = float(request.args.get("since", 0))
        except ValueError:
            since = 0.0
        snapshot = mqtt_service.sensor_store.snapshot(since=since)
        places = current_app.sensor_config.sensors()
        for node in snapshot["nodes"]:
            node["name"] = places.get(node["id"], {}).get("name") or node["id"]
            node["zone"] = node_zone(node, places)
        return jsonify(snapshot)

    @bp.route("/latest")
    def latest():
        return jsonify(_snapshot())

    @bp.route("/events")
    def events():
        last_id_header = request.headers.get("Last-Event-ID")
        try:
            last_id = int(last_id_header) if last_id_header else 0
        except ValueError:
            last_id = 0

        @stream_with_context
        def event_stream(last_id):
            while True:
                if mqtt_service.last_message["version"] > last_id:
                    data = json.dumps(_snapshot())
                    yield f"id: {mqtt_service.last_message['version']}\n"
                    yield f"data: {data}\n\n"
                    last_id = mqtt_service.last_message["version"]
                else:
                    mqtt_service.message_event.wait(timeout=15)
                    mqtt_service.message_event.clear()
                    if mqtt_service.last_message["version"] <= last_id:
                        yield ": keep-alive\n\n"

        headers = {
            "Content-Type": "text/event-stream",
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        }
        return Response(event_stream(last_id), headers=headers)

    def _snapshot():
        m = mqtt_service.last_message
        return {
            "topic": m["topic"],
            "payload": m["payload"],
            "layout": m["layout"],
            "widgets": m["widgets"],
            "version": m["version"],
        }

    return bp
