"""Made-up family and guests, for testing the presence tile without anyone coming or going.

While it's on, the presence tile, the Family page and /presence show these people instead of the real
ones. Marking someone as home announces it on the displays like a real arrival. DEFCON still uses the
real family. Switch it on and off, and move people, on the debug app's Family page, or start with
STUB_PRESENCE=1.
"""
import threading
import time

# (name, letter, home at first)
FAMILY = (("Ann", "A", True), ("Ben", "B", True), ("Cat", "C", False), ("Dan", "D", False))
GUESTS = (("Eve", "EV", True), ("Fred", "F", True), ("Gina", "GI", False), ("Hal", "HL", False), ("Ivy", "I", False))


class StubPresence:
    def __init__(self, on_arrival):
        self._on_arrival = on_arrival
        self._lock = threading.Lock()
        self._people = None     # set while running
        self._last_arrival = None

    @property
    def running(self):
        return self._people is not None

    def start(self):
        with self._lock:
            if self._people is None:
                now = time.time()
                self._last_arrival = None
                self._people = [
                    {"name": name, "letter": letter, "guest": guest, "home": home, "since": now}
                    for guest, group in ((False, FAMILY), (True, GUESTS)) for name, letter, home in group]

    def stop(self):
        with self._lock:
            self._people = None

    def move(self, name, home):
        """Send someone home or away. ValueError if it's off or there's no such person."""
        with self._lock:
            person = next((p for p in self._people or () if p["name"] == name), None)
            if person is None:
                raise ValueError("No made-up person called %s" % name if self._people else "Made-up presence is off")
            arrived = home and not person["home"]
            if home != person["home"]:
                person.update(home=home, since=time.time())
            if arrived:
                self._last_arrival = {"names": [name], "time": person["since"]}
        if arrived:     # after the change, as the displays fetch the tile straight away
            self._on_arrival([name])

    @property
    def latest(self):
        """A snapshot like PresenceTracker's, or None if it's off."""
        with self._lock:
            if self._people is None:
                return None
            now = time.time()
            people = [{
                "name": p["name"], "letter": p["letter"], "slot": slot, "guest": p["guest"], "configured": True,
                "home": p["home"], "since": p["since"], "last_seen": now if p["home"] else p["since"], "devices": [],
            } for slot, p in enumerate(self._people)]
            return {"updated": now, "grace_minutes": 3, "last_arrival": self._last_arrival, "stub": True,
                    "people": [p for p in people if not p["guest"]], "guests": [p for p in people if p["guest"]]}
