"""Display panels the manager can draw for, plus one for web browsers. Each is served under /<panel name>/<tile>.<format>.

To add a panel: subclass Panel in a new module here (see base.py), and add it to this list.
Its image routes and its page under /debug/panels follow from that.
"""
from .hub75_128x64 import Hub75Panel128x64
from .unicorn_32x32 import CosmicUnicornPanel
from .web import WebPanel

PANELS = {panel.name: panel for panel in (CosmicUnicornPanel(), Hub75Panel128x64(), WebPanel())}
WEB = PANELS["web"]   # pictures for the home app, rather than a display
