"""Serves generated tiles to the displays: /<panel>/<tile>.<format>, e.g. /32x32/env/hall.brg565.

What each panel can show, and in which formats, is defined by the panel itself (see app/panels/).
"""
import logging
from datetime import datetime

from flask import Blueprint, Response, request

from ..panels import PANELS
from ..tile_data import TileNotFound, TileUnavailable


def create_images_blueprint(tile_data):
    bp = Blueprint("images", __name__)

    def _error(exc, status):
        # Plain text: messages can repeat parts of the requested path.
        return Response(str(exc), status=status, mimetype="text/plain")

    def _respond(panel_name, path, fmt):
        panel = PANELS[panel_name]
        try:
            # ?date=dd/mm/yyyy previews another day's calendar, like cal/<yyyy-mm-dd>.
            if path == "cal" and request.args.get("date"):
                path = "cal/%s" % datetime.strptime(request.args["date"], "%d/%m/%Y").date().isoformat()
            encode = panel.encoder(fmt)
            body, mimetype, headers = encode(panel.render(path, tile_data))
        except TileNotFound as exc:
            return _error(exc, 404)
        except TileUnavailable as exc:
            return _error(exc, 503)
        except ValueError as exc:
            return _error(exc, 400)
        except Exception as exc:
            logging.exception("Tile %s/%s.%s failed", panel_name, path, fmt)
            return _error(exc, 500)
        return Response(body, mimetype=mimetype, headers=headers)

    # Only registered panel names match, so this can't swallow the app's other URLs.
    # Formats are listed too, so a node ID with a dot in it isn't cut short.
    def any_of(names):
        return "any(%s)" % ", ".join('"%s"' % name for name in sorted(names))

    formats = {fmt for panel in PANELS.values() for fmt in panel.encoders}

    @bp.route("/<%s:panel>/<path:tile>.<%s:fmt>" % (any_of(PANELS), any_of(formats)))
    def tile(panel, tile, fmt):
        return _respond(panel, tile, fmt)

    # Older addresses, from before there was more than one panel. The displays fetch /32x32/home.
    @bp.route("/32x32/home")
    def home():
        return _respond("32x32", "home", "brg565")

    @bp.route("/<any(weather, forecast, solar):tile>.png")
    def unprefixed_png(tile):
        return _respond("32x32", tile, "png")

    return bp
