# DrJonEAHomeDisplay

![A Cosmic Unicorn showing the weather tile: new display tiles, no new firmware](images/banner.jpg)

A display control architecture for my home. Initially using the 
[PIMORONI Cosmic Unicorn V1](https://shop.pimoroni.com/products/space-unicorns?variant=40842626596947).
Each device is a IoT devices publishing temperature and humidity (from AHT10) over MQTT. 
Then responding to commands over MQTT to provide details of what to share.

To allow a Cosmic Unicorn to adapt to different data to visualise I went with a simple LVGL two tile 
architecture. A local tile that just displays local data: Clock, Temperature, Humidity and Status. Plus a 
Image tile that pulls an image of HTTP to display. Overlays of clock and scroll text are also supported.

![The local tile, weather, sun and moon, and calendar tiles on a Cosmic Unicorn](images/tiles-in-action.jpg)

![Local tile and image tile](images/two-tiles.jpg)

MQTT carries sensor data out and announcements in. When a new tile is ready, the display pulls the image over HTTP.

![MQTT for sensor data and announcements, HTTP to pull images](images/mqtt-http.jpg)

## Cloning and Building
This is a Pico SDK based project in C++. Where libraries are included as submodules. When cloning please
recurse submodules. 

I have a blog that explains how to clone repos and build my projects on 
[drjonea.co.uk](https://drjonea.co.uk/2025/12/15/building-my-projects-from-repo/).

## Libraries
The libraries I am using for this is PIMORONI's driver for the Cosmic Unicorn plus LVGL v9.5. For MQTT
I am using CoreMQTT and coreMQTT-Agent from FreeRTOS plus FreeRTOS Kernel. For HTTP I am using
coreHTTP. Plus some libraries for JSON and URL decoding.

Right now I am not securing the data transport but that is a longer term plan. WolfSSL is in the build as a
TLS library for when I add this capability.

The server for this architecture is the Display Manager in the *manager* folder, written in Python with
Flask, Paho and Pillow (see [Server](#server-display-manager) below). Earlier experiments are in the *exp* folder.

The MQTT broker, TLS proxy and digital twin infrastructure are in a separate repo,
[oracIoTHub](https://github.com/DrJonEA/oracIoTHub) (EMQX, HAProxy, TwinThing and Ansible roles).

![Displays talk MQTT and HTTP to the EMQX and HAProxy infrastructure and the Display Manager service](images/architecture.jpg)

## Firmware

### Cosmic Unicorn V1
Firmware build is targetted at the Cosmic Unicorn using a Pico W. Other firmware may be added over time.

Unit can be configured over USB Serial by sending a JSON string. See *exp/pyConfig* as example.

![Config JSON with Wi-Fi and MQTT credentials sent over serial USB to the display](images/config-usb.jpg)

### Sensor node with wolfMQTT (Pico 2 W)
*firmware/Sensor-Wolf-Pico2W* is a sensor node with no display, for the Raspberry Pi Pico 2 W. It
publishes temperature, humidity (AHT10), RSSI and upload speed to `<ORG>/sensor/<group>/<clientid>`, and
runs the speed test when asked on its display topics. It uses wolfMQTT instead of TwinThing and coreMQTT,
so it doesn't answer the TwinThing MQTT ping. It connects to the broker over TLS (port 8883) and checks
the broker's certificate against a CA built into the firmware. It is configured over USB serial like the
displays. See its
[README](firmware/Sensor-Wolf-Pico2W/README.md) for the details.

### Network speed test
A display can measure its own network upload speed and report it in its device state.

To start a test, send a display command over MQTT that contains a `speedtest` key. The value is
ignored, for example:
```json
{"speedtest": true}
```
The display then POSTs 100 KB to `<httpConn>/speedtest`, where `<httpConn>` is the display's
configured HTTP server. It times the request, and if the server answers `200` it sets `mbps` in the
device state to the upload speed in megabits per second. The new value goes out with the next state
update, alongside `wifiRSSI`, so you can compare speed and signal strength.

- The payload is the first 100 KB of the Pico's flash (`XIP_BASE`: boot stage 2, the vector table and
  code), so the server should accept any body and ignore its content. The request is sent as
  `Content-Type: application/json`, so the endpoint must not try to parse it.
- **Security warning:** the payload is real device memory, sent over plain HTTP. Earlier versions sent
  the start of RAM (`SRAM_BASE`), which almost certainly includes the Wi-Fi password and MQTT
  credentials. Flash is safer but not guaranteed clean: credentials live in flash too (in NVS, and as
  any defaults built in with `WIFI_PASSWORD` or `MQTT_PASSWD`). Only point `<httpConn>` at a server you
  own, on your own network, that discards the body.
- The time includes connecting, sending the headers and waiting for the response, so `mbps` slightly
  understates the raw transfer rate.
- To give TCP enough memory for a fast upload, lwIP's `MEM_SIZE` is now 16 KB (it was 4000 bytes) in
  *port/lwip/lwipopts.h*.
- The Display Manager provides this endpoint: `POST /speedtest` reads and discards the body and returns
  `200`. It also runs the test on every display every 10 minutes (see [Network sweep](#network-sweep)).
- The result also goes out in the display's next sensor report (see below), about 10 seconds later.

### Stand-alone sensor
*firmware/Sensor-Pico2W* is a display-less node, a Pico 2 W with a temperature and humidity sensor. It
uses the same topics as the displays, so the Display Manager treats it like any other node:

- It publishes `{"id", "temperature", "humidity", "mbps", "rssi"}` to `<ORG>/sensor/<group>/<client>`
  every 10 seconds. The group defaults to `sensor`, and can be changed with `{"group": "..."}`.
- It accepts `{"speedtest": true}` and `{"tz": n}` on `<ORG>/display`, `<ORG>/display/<group>` and
  `<ORG>/display/<group>/<client>`. After a speed test it sends a report straight away with the new
  `mbps`.
- It joins the TwinThing `display` group, so it answers the manager's group ping with its IP address.

### Sensor reports and ping
Ten seconds after it last handled a command (`TILE_TIME_MS` in *TileAgent.h*), a display publishes a
sensor report to `<ORG>/sensor/<group>/<clientid>`:
```json
{"id": "studycosmic", "temperature": 21.57, "humidity": 46.84, "mbps": 8.08, "rssi": -58}
```
`sendSensors()` in *TileAgent.cpp* currently closes the JSON object twice, so reports end with a stray
`},`. The Display Manager ignores anything after the first complete object.

Each display also answers TwinThing pings from *lib/twinThingPico1-2W*. It listens on
`TNG/<clientid>/TPC/PING`, `GRP/<group>/TPC/PING` and `GRP/ALL/TPC/PING`, and replies on
`TNG/<clientid>/TPC/PONG` with the ping's payload plus its IP address:
```json
{"id": 0, "ip": "192.168.22.115"}
```
- The pong is built in a fixed buffer, `MAXPINGPAYLOAD` in *MQTTPingTask.h*. It must hold the ping
  payload plus the IP (about 25 bytes more), so it is set to 80 bytes. The original 20 overflowed.
- The ping task waits 20 ms before replying, which is included in any MQTT ping time.

## Server: Display Manager
The Display Manager (*manager/*) is a Flask app that generates the 32x32 tiles the displays download,
publishes display commands and clock data over MQTT, and serves two web apps: one for the household and one for debugging.

![Data sources: local time, time zone, weather now, forecast, solar and lunar](images/data-sources.jpg)

### Running
```
cd manager
pip install -r requirements.txt
python main.py
```
It listens on port 5000. Configuration is by environment variable:

| Variable | Purpose | Default |
|---|---|---|
| `MQTT_HOST`, `MQTT_PORT` | MQTT broker | port 1883 |
| `MQTT_CLIENT`, `MQTT_USER`, `MQTT_PASSWD` | MQTT credentials | |
| `SMARTCLOCKGOOGLE` | Google Weather API key | |
| `WEATHER_LAT`, `WEATHER_LNG` | Location for weather and sun/moon times | Brighton, UK |
| `DISPLAY_TIMEZONE` | IANA timezone for the clock offset and calendar date | `Europe/London` |
| `CALENDAR_THEMES_DIR` | Calendar theme collections | `manager/calendar_themes` |
| `CALENDAR_IMAGE_DIR` | Calendar theme images | `manager/static/img/calendar` |
| `SENSOR_TOPIC` | MQTT subscription for sensor node readings | `drjonea/sensor/#` |
| `UNIFI_API_KEY`, or `UNIFI_USER` and `UNIFI_PASSWD` | UniFi gateway login for the external network view; leave unset to disable it | |
| `UNIFI_HOST`, `UNIFI_SITE` | UniFi gateway address and site | `192.168.1.1`, `default` |
| `UNIFI_CA_FILE` | CA bundle for the gateway's certificate (TLS isn't verified without it) | |
| `SENSOR_CONFIG_FILE` | Sensor names and locations, saved by the debug app. Must be in a folder the manager can write to | `manager/sensor_config.json` |
| `DB_HOST`, `DB_PORT` | MariaDB server for [sensor history](#sensor-history); leave the host unset to turn it off | port 3306 |
| `DB_USER`, `DB_PASSWD`, `DB_NAME` | Its login and database | `homedisplay` for the database |
| `HISTORY_DAYS` | How long sensor history is kept | `365` |
| `STUB_SENSORS` | `1` to start with made-up sensors, for testing the heat map | off |
| `STUB_PRESENCE` | `1` to start with made-up family and guests, for testing the presence tile | off |
| `PRESENCE_FILE` | People and their devices for family presence (needs the UniFi settings) | `manager/presence.json` |
| `DEFCON_INTERVAL_SECONDS` | How often the DEFCON level is sent to the displays | `30` |
| `DEFCON_MIN_LEVEL` | Lowest level the manager will set | `2` |
| `DEFCON_SLOW_LATENCY_MS` | Internet or cloud latency that counts as slow WAN | `80` |
| `DEFCON_SLOW_DOWN_MBPS`, `DEFCON_SLOW_UP_MBPS` | ISP speed test results below which the WAN counts as slow | `250`, `25` |
| `WAN_PING_TARGETS` | Hosts to ping if the gateway's own latency monitors can't be read | Google, Microsoft, 1.1.1.1, AWS |

Run it detached from a terminal (for example as a systemd service, or with `nohup ... > manager.log 2>&1`).
All runtime output goes through `logging`. The variables must be set in the environment the manager
runs in, such as the service definition, not only in the shell where you run the *exp* scripts. For
example, if the `UNIFI_*` settings are missing, the presence, external network and DEFCON WAN checks are
off, and a warning is logged at start-up.

### Tiles
Each tile is available as a PNG for viewing and as BRG565 for the displays:

| Tile | PNG | Display |
|---|---|---|
| Current weather | `/weather.png` | `/32x32/weather.brg565` |
| Today's forecast | `/forecast.png` | `/32x32/forecast.brg565` |
| Sun and moon paths | `/solar.png` | `/32x32/solar.brg565` |
| Calendar | `/32x32/cal.png` | `/32x32/cal.brg565` |
| Pride flag | `/32x32/pride.png` | `/32x32/pride.brg565` |
| Sensors: temperature and humidity, all nodes | `/32x32/env.png` | `/32x32/env.brg565` |
| Sensors: Mbps and WiFi signal, all nodes | `/32x32/net.png` | `/32x32/net.brg565` |
| Sensors: one node, with 24h trend | `/32x32/env/<node>.png` | `/32x32/env/<node>.brg565` |
| Network: one node, with 24h trend | `/32x32/net/<node>.png` | `/32x32/net/<node>.brg565` |
| Ping: ICMP and MQTT round trip, all nodes | `/32x32/ping.png` | `/32x32/ping.brg565` |
| Ping: one node, with 24h ICMP trend | `/32x32/ping/<node>.png` | `/32x32/ping/<node>.brg565` |
| Sensors, network or ping: one group's nodes | `/32x32/<env\|net\|ping>/group/<group>.png` | `/32x32/<env\|net\|ping>/group/<group>.brg565` |
| External network: ISP speed, cloud latency, 24h WAN traffic | `/32x32/wan.png` | `/32x32/wan.brg565` |
| Heat map of the flat | `/32x32/heatmap/<temperature\|humidity\|speed\|ping>.png` | `/32x32/heatmap/<temperature\|humidity\|speed\|ping>.brg565` |
| Family presence: who is home and who is away | `/32x32/presence.png` | `/32x32/presence.brg565` |

The calendar tile accepts `?date=dd/mm/yyyy` to preview any day, e.g. `/32x32/cal.png?date=25/12/2026`.
`/32x32/cal/<yyyy-mm-dd>.png` and `.brg565` give a specific day as a plain path, which is what a display
command uses, e.g. `{"type": "img", "data": "cal/2026-12-25.brg565"}`.

### Panels
Each type of display is a *panel*, with its own URL prefix and tiles drawn for its shape:

| Panel | Prefix | Formats |
|---|---|---|
| Cosmic Unicorn | `/32x32/` | `.png`, `.brg565` |
| HUB75 matrix, 128x64 | `/128x64/` | `.png` (the display format is still to be decided) |
| Web browsers, 640x400 | `/web/` | `.png` |

The 128x64 panel has every tile in the table above under the same names, e.g. `/128x64/weather.png`
or `/128x64/env/<node>.png`. `/debug/panels/128x64` shows all of them.
The `web` panel isn't a display: it draws the same tiles, apart from `test`, with smooth text for the Home app.
The `test` tile is for bringing up new hardware: a frame, a colour in each corner and brightness ramps.

To add a panel, subclass `Panel` in a new module in *manager/app/panels/*, giving its name, size, formats
and a function to draw each tile, then list it in *manager/app/panels/\_\_init\_\_.py*. The data comes from
`TileData` (*manager/app/tile_data.py*), so a panel only does the drawing. The routes and test page follow.
To add a format, write an encoder (see *manager/app/panels/base.py*) and add it to the panel's `encoders`.
To let the web app switch its displays, set the panel's `group` (its MQTT topic group) and `display_format`.

### Sensor nodes
Nodes publish readings to `drjonea/sensor/<group>/<node>` as JSON, for example
`{"id": "studycosmic", "temperature": 21.5, "humidity": 46.8, "mbps": 8.1, "rssi": -58}`. Every field
is optional, and the node ID falls back to the last topic segment. The manager subscribes to
`drjonea/sensor/#`, so it picks up every group: the Cosmic Unicorn displays (`cosmic`), the stand-alone
sensors (`sensor`, see [Stand-alone sensor](#stand-alone-sensor)) and any others. The overview tiles
cover all groups, and `<kind>/group/<group>` shows just one group, so each group has room for its own
four rows.

- Nodes are keyed by their `id`, so every device needs its own MQTT client ID. If the same ID arrives
  on two topics, the Sensor Nodes panel warns that two devices are probably sharing it and showing as
  one node.
- Messages that aren't valid JSON are listed in the panel with their topic, count and last payload,
  instead of being dropped silently.
- Temperatures outside -40 to 85 °C and humidity outside 0 to 100% are ignored. The sensor firmware
  sends -100 until its sensor gives a good reading. The manager keeps each node's latest
values and 24 hours of history in memory (lost on restart), and marks a node stale after 10 minutes
without a message. `/sensors` returns the cache as JSON.

- **Overview tiles** (`env`, `net`, `ping`) show up to four nodes, one 8-pixel row each. Each row starts
  with a stripe and the first letter of the node's name, both in the node's colour, e.g. S for
  studycosmic. Nodes keep their colour in the order they were first seen. Two nodes with the same
  initial are told apart by colour. When a row's two values wouldn't leave a gap, one is shortened: a
  temperature loses its decimal (-12.5 shows as -12), and an MQTT time shows in seconds (1.4S, then 1S). `env` shows temperature
  (blue under 16 °C, cyan to 19, green to 24, yellow to 27, red above) and humidity % (orange under 30,
  cyan to 60, blue above). `net` shows Mbps, a ping summary and four WiFi signal bars (-55, -67, -75
  and -85 dBm). The ping summary is two blocks (2 pixels wide on the overview, 3 on the node tile), ICMP then MQTT, coloured by round trip (ICMP: green
  under 50 ms, yellow under 200; MQTT: green under 500 ms, yellow under 1200, since it normally takes
  about 800 ms; red above, or when nothing replied; dark when not yet measured).
  Stale nodes are dimmed and listed last.
- **Node tiles** (`env/<node>`, `net/<node>`) show the main reading at double size, the second reading
  below it, and a 24-hour trend along the bottom 11 rows, scaled to that day's own range.
- **Ping tiles** show the ICMP round trip on the left and the MQTT round trip on the right of each
  row, in ms, coloured with the same bands as the `net` ping summary. An ICMP `--` in red means every echo was
  lost. The node tile shows ICMP at double size, MQTT below it, and a 24-hour ICMP trend.
- Overview tiles return `503` until a node has reported, and node tiles return `404` for an unknown node.

### Network sweep
Every 10 minutes (at :07, :17 ... :57, minutes when no display preset is announced, so tile downloads
don't skew the figures) the manager measures each live sensor node in three stages:

1. **MQTT ping:** five `{"id": n}` pings to `GRP/display/TPC/PING`, one second apart, timed against
   the pongs on `TNG/<node>/TPC/PONG`. The median is stored as `mqtt_ms`, the share of pings with no
   pong as `mqtt_loss` (%), and the node's IP is taken
   from the pong's `ip` field. This is the full round trip through the broker and the firmware.
2. **ICMP ping:** ten echoes to each node's IP. The median is stored as `icmp_ms` and the loss as
   `icmp_loss` (%). This is the network round trip alone. It uses unprivileged ICMP sockets
   (`icmplib`), which work without root on macOS and in Docker 20.10+; on a bare Linux host the
   `net.ipv4.ping_group_range` sysctl must include the manager's group.
3. **Speed test:** `{"speedtest": true}` to each node's own display topic, for example
   `drjonea/display/cosmic/studycosmic`, one node at a time. The sweep waits for the node's next sensor
   report (which carries the new `mbps`, about 10 seconds later) before testing the next node, so the
   uploads never compete. A report whose `mbps` has changed is taken as the result straight away, as the
   stand-alone sensors report right after their test. Otherwise only a report from 2 seconds after the
   command counts, because an earlier one may already have been on its way.

You can also start a sweep from the debug app (see [Web apps](#web-apps)), or with
`curl -X POST -d stages=speed http://<server>:5000/network-sweep/run` (`stages` is `all`, `speed` or
`ping`; add `-d group=sensor` or `-d node=<node>` to test one group or one node). The pings run first, while the network is quiet. The sweep runs on its own thread, so it doesn't delay
the other scheduled jobs, and a sweep that is still running when the next slot comes round is skipped.
The manager's MQTT account needs permission to publish to `GRP/display/TPC/PING` and the display
topics, and to subscribe to `TNG/+/TPC/PONG`. If the broker refuses the pong subscription, the manager
logs an error, skips the MQTT ping stage, and shows a note on the debug app's Network page. Without that check,
every node would look as if it had stopped answering. Without pongs there are no IP addresses, so ICMP is
skipped too.

### Heat map
The `heatmap/temperature`, `heatmap/humidity`, `heatmap/speed` and `heatmap/ping` tiles colour the flat's plan by room. On the 32x32 tile, under
the plan, are the colour scale, the lowest and highest indoor readings, and the indoor average over 24 hours.
Adding a room, as in `heatmap/temperature/living`, draws that room brighter, marks it on the scale and graphs it
instead. The rooms are `living`, `kitchen`, `hall`, `entry`, `bed1`, `bed2`, `bed3`, `bath1`, `bath2` and `balcony`.

- The plan, colours and 32x32 drawing are in *manager/app/flat_heatmap.py*. Rooms take the mean of their live sensors.
- A room with no live sensor is dark grey and doesn't affect the colours. The balcony, being outdoors, is always
  dark grey and left out of the lowest, highest and average. If it has a sensor, the web tile still writes its reading.
- The full colour range is spread between the current lowest and highest indoor readings, so colours compare rooms
  now and don't stand for fixed temperatures.
- `speed` is each sensor's last speed test in Mbps, and `ping` its last ICMP round trip in ms, both measured by the
  [network sweep](#network-sweep) every 10 minutes. Green is the best room and red the worst, which needn't mean it's
  bad: look at the figures. A sensor that answered no pings, or hasn't done a speed test, has no reading, so its room is dark grey.
- Temperature, humidity and speed are on the [schedule](#schedule), each skipped while no indoor room has a live reading
  for it. Stub sensors count. Send `ping`, or any single room, from the Displays page.

**Stub sensors** make up temperature, humidity, network speed and ping for seven rooms, with a day of history, so the heat maps can be
tried without hardware. Switch them on and off on the debug app's Sensors page, or set `STUB_SENSORS=1` to start
with them on. They don't use MQTT, the network sweep skips them, and a real sensor in a room replaces the stub there.
The `env` overview leaves them out; `env/group/stub` shows them.

### Sensor history
With a MariaDB 10 server set up, the manager saves each sensor's temperature, humidity and Wi-Fi speed every 10
minutes and keeps them for a year (`HISTORY_DAYS`). The History page charts them, one chart per sensor on a shared
scale, with a CSV download. With UniFi set up too, it also saves and charts the internet speed tests and traffic.

**Setting up.** Allow TCP connections to the server (on a Synology NAS, that's a setting in the MariaDB 10 package,
which also shows its port). As an administrator, for example in phpMyAdmin, create the database and a user for the
manager. Replace the password, and put the manager's IP address in place of `192.168.1.%` if it's fixed:

```sql
CREATE DATABASE homedisplay CHARACTER SET utf8mb4;
CREATE USER 'homedisplay'@'192.168.1.%' IDENTIFIED BY 'choose-a-password';
GRANT CREATE, SELECT, INSERT, UPDATE, DELETE ON homedisplay.* TO 'homedisplay'@'192.168.1.%';
```

Then run `pip install -r requirements.txt`, set `DB_HOST`, `DB_USER` and `DB_PASSWD`, and check it all works with
`python tools/check_history_db.py` before restarting the manager, which creates its own tables.

**What's saved.** One row in `sensor_history` per sensor for each 10 minutes it reported in, timed at the start in UTC:

| Columns | Value |
|---|---|
| `temperature`, `humidity` | Average, with the lowest and highest in `_min` and `_max` |
| `mbps` | The last value. Sensors repeat their latest speed test in every report, so an average would mix in the test before |

A reading the sensor didn't send is `NULL`. Stub sensors aren't saved. If the server can't be reached, readings are
saved once it's back, as long as that's within the 24 hours the manager holds in memory. Restarting the manager loses
the 10 minutes in progress, and anything still waiting to be saved.

**Internet.** These come from the gateway reads described under [External network](#external-network):

| Table | One row per | Columns |
|---|---|---|
| `internet_speedtest` | Speed test | `tested_at`, `down_mbps`, `up_mbps`, `ping_ms` |
| `internet_traffic` | 10 minutes | `slot_start`, `seconds` (how much of it the gateway reported, normally 600), `down_bytes`, `up_bytes`, and the highest 5-minute rates `down_mbps_max`, `up_mbps_max` |

The gateway is asked for the last 7 days of tests and 24 hours of traffic each time, so history starts with those, and
gaps shorter than that fill themselves in, including after a restart. A 10-minute traffic row appears 10 to 20 minutes after it ends.

**Size.** A year is 52,560 rows per sensor. Each takes about 55 bytes (28 of readings, 7 of key, the rest InnoDB's
overhead), and InnoDB pages are typically half to nearly full, so allow 3 to 6 MB per sensor:

| Sensors | Rows in a year | Disk space |
|---|---|---|
| 5 | 262,800 | 15 to 30 MB |
| 10 | 525,600 | 30 to 60 MB |
| 20 | 1,051,200 | 60 to 120 MB |

Internet traffic is another 52,560 rows a year, about the same as one more sensor. Speed tests are negligible: under 1 MB
even if run hourly.

It stops growing after a year, as older rows are deleted daily. InnoDB reuses that space rather than shrinking the file.

### External network
With UniFi credentials set, the manager reads the gateway (tested against a UCG Ultra) every 5 minutes
(at :04, :09 ... :59), using the UniFi Network API under `/proxy/network/api`:

- **ISP:** name, WAN IP, internet latency, uptime and drops, from `stat/health`.
- **ISP speed tests:** the last 7 days from `stat/report/archive.speedtest`. The newest result is used as
  the last speed test, because the health summary reports 0 and "Idle". Turn on the gateway's scheduled
  speed test (Settings > Internet > WAN) to build a history.
- **WAN throughput:** the current rate, and 5-minute (24 hours) and daily (7 days) WAN byte reports.
  UniFi Network 11 keeps this history in a new API and leaves the `stat/report` ones empty, so when they're empty
  the manager reads `v2/api/site/<site>/speedtest` and `v2/api/stats/recent/series` instead. Traffic history there
  starts at the upgrade to 11.
- **Cloud latency:** the gateway's own latency checks, which the UCG Ultra reports in `stat/health`
  under `wan.uptime_stats.WAN` in two lists:
  - `monitors`: the console's internet latency view, e.g. Microsoft, Google and 1.1.1.1. These come first.
  - `alerting_monitors`: WAN health checks, e.g. ping.ui.com, 1.1.1.1 and 8.8.8.8. These are added only
    for targets not already listed.

  If neither list is found, the manager pings `WAN_PING_TARGETS` itself with `icmplib`. The Internet page
  lists every target and where the figures came from; the tile has room for the first four.

Use an API key (Settings > Control Plane > Integrations) or a local-only account. A read-only ("View Only")
account is enough up to UniFi Network 10. Version 11 refuses it the traffic history (HTTP 403), which needs the Full
Admin role; the manager only ever reads, but that login could change settings, so look after it. Ubiquiti cloud accounts with MFA can't log in this way. *exp/Unifi/unifiStats.py* runs the
same reads from the command line, with `--raw` to dump the JSON, and reports where it finds latency
monitors.

The `wan` tile shows:

- rows 0-4: ↓ ISP download Mbps, and internet latency on the right
- rows 6-10: ↑ ISP upload Mbps
- rows 12-22: up to four cloud targets as a letter and ms (G Google, M Microsoft, C Cloudflare,
  A Amazon, U Ubiquiti, Q Quad9, F Facebook; other IP addresses use their first digit, e.g. 8 for
  8.8.8.8, and anything else shows ?), coloured green under 30 ms, yellow under 80, red
  above or no reply
- rows 24-31: 24 hours of WAN traffic, download in cyan and upload in orange, on one Mbps scale

The download and upload figures are drawn in the same colours as their trend lines. The tile returns
`503` until the gateway has been read. `/wan` returns the data as JSON.

### Family presence
The manager can show who is home, based on whose phone is connected to the UniFi network. List the
people and their devices in *manager/presence.json*. That file is in `.gitignore` because it holds
device MACs; *manager/presence.example.json* shows the format:

```json
{
  "grace_minutes": 3,
  "people": [
    {"name": "Jon", "letter": "J", "macs": ["aa:bb:cc:dd:ee:01"], "client_names": ["Jons-Phone"]}
  ],
  "guests": [
    {"name": "Joe", "letter": "JS", "macs": ["aa:bb:cc:dd:ee:03"], "client_names": ["Joes-Phone"]}
  ]
}
```

- Every minute the manager reads the gateway's connected clients (`stat/sta`). A person is home while
  any of their devices is connected, matched by MAC or by its name in the UniFi console. The name match
  catches a phone that has switched to a randomised ("private") Wi-Fi MAC.
- Phones drop off Wi-Fi for a while when idle, so a person only counts as away once none of their
  devices has been seen for `grace_minutes` (3 by default). Their "away since" time is when they were
  last seen.
- At start-up, each person's last-seen time comes from the gateway's client records (`stat/user`), so
  someone who left shortly before a restart isn't marked away straight away.
- *exp/Unifi/clientPresence.py* checks a single device from the command line (`--mac`, `--name`,
  `--watch`). It's useful for finding a phone's MAC and console name, and for seeing how quickly the
  gateway notices a phone has left.

The `presence` tile is split down the middle: home on the left under a house icon, away on the right
under a pine tree. Each person's initial is drawn at double size on the side they're on, in their own
colour (in the order they're listed): full brightness when home, dimmed when away, and grey before the
first reading. Each side has room for four people. `/presence` returns the data as JSON.

**Guests** are optional, in their own list. They only ever appear on the home side, while they're home, in small
letters below the family, and their `letter` can be two characters. They're announced when they arrive, but don't
count towards DEFCON. The 32x32 tile fits four guests, or eight people in all with nobody or three or more of the
family at home. With three or more, everyone on the home side is drawn small to make room.

**Made-up presence** is for testing the tile. Switch it on under Family in the debug app, or start with
`STUB_PRESENCE=1`. The tile, the Family page and `/presence` then show made-up family and guests, whom you can
send home or away. An arrival is announced on the real displays. Meanwhile real arrivals aren't announced, and
DEFCON still uses the real family.

The tile is sent to the displays only when someone comes home; it isn't on the schedule. When someone
changes from away to home, the manager immediately sends it with a scrolling message, "Jon is home", or
"Jon and Kevin are home" if they arrive in the same minute. Scheduled tiles wait for 30 seconds, then carry on as usual.
The message's `duration` keeps the tile on the Cosmic Unicorns for those 30 seconds. Firmware from before
`duration` was added ignores it and shows the tile for about 10:

```json
{"layout": "layout2", "duration": 30, "widgets": [{"type": "img", "data": "presence.brg565"}, {"type": "txt", "data": "Jon is home"}]}
```

Nothing is sent at start-up, when someone leaves, or when a phone briefly drops off Wi-Fi within the
grace period.

### DEFCON status
The displays show a DEFCON level from 5 (all well) down to 1. The manager keeps one central level and
sends `{"defcon": <level>}` to `drjonea/display` every 30 seconds. The level starts at 5 and current
issues move it down:

| Issue | Effect |
|---|---|
| Each person away (family presence), e.g. Jon or Kevin out | down 1 each |
| Slow WAN: internet or cloud latency at or above `DEFCON_SLOW_LATENCY_MS`, a cloud target not replying, or the last ISP speed test below `DEFCON_SLOW_DOWN_MBPS` / `DEFCON_SLOW_UP_MBPS` | down 1, however many signs |
| WAN problem: the gateway reports the WAN or internet status as not `ok`, or no cloud target replies | straight to 2 |

- The level never goes below `DEFCON_MIN_LEVEL`, which is 2 for now. Level 1 is reserved.
- People with no devices configured aren't counted.
- Missing data (presence or WAN not read yet, or the gateway unreachable) is listed as a reason but
  doesn't change the level, because the manager can't tell a problem from a gap in what it can see.
- Sending pauses while a network sweep runs. Every display command restarts the firmware's 10-second
  wait before its sensor report, and the speed tests wait for that report.

`/defcon` returns the level, the reasons for it, and when it was last sent.

### Schedule
A background scheduler refreshes data and re-announces display presets on fixed minutes past the hour:
weather every 15 minutes, forecast every 30, and the calendar preset hourly. Every minute it publishes
`{"tz": <UTC offset in minutes>, "blue": <bool>}` to `drjonea/display`, so the displays keep local time
across daylight saving changes; `blue` is true during the night window (20:00 to 05:00 local).

| Minutes past the hour | Job |
|---|---|
| :00 | Calendar preset |
| :01, :06 ... :56 | Forecast preset |
| :02, :22, :32, :52 | Temperature heat map |
| :03, :18, :33, :48 | Solar preset |
| :04, :09 ... :59 | External network read from the UniFi gateway (if set up) |
| :05, :10 ... :55 | Weather preset |
| :07, :17 ... :57 | Network sweep |
| :12, :42 | Wi-Fi speed heat map |
| :13, :23, :43, :53 | Humidity heat map |
| every minute | Clock offset; family presence check (if set up), which sends the tile if someone has come home |
| every 30 seconds | DEFCON level (paused during the network sweep) |

### Web apps
The manager serves two web apps, laid out for touch: tabs run along the bottom on a phone, and down the
side on a tablet or desktop. Pages update themselves, so one can be left open on a wall tablet.

**Home**, at `http://<server>:5000/`, is for everyday use:

| Page | Shows |
|---|---|
| Home | What each display was last told to show, DEFCON and its reasons, weather, family, rooms, internet and today's calendar theme |
| Displays (`/displays`) | Every tile for a panel. Choose all displays or just one, then tap a tile to show it |
| Rooms (`/rooms`) | Temperature, humidity and the 24-hour temperature range from each sensor |
| History (`/history`) | Temperature, humidity, Wi-Fi speed, internet speed tests and internet traffic over a day, week, month or year, from the [database](#sensor-history) |
| Family (`/family`) | Who is home, since when, and their connected devices |
| Internet (`/internet`) | Current speeds, last speed test, cloud latency, traffic by day and speed test history |
| Schedule (`/schedule`) | What the displays show next, the display [schedule](#schedule), and when each kind of data is collected, with its last run and any failure |

A display is listed once it has reported its sensor readings. Tiles go to `drjonea/display/cosmic`, or
`drjonea/display/cosmic/<clientid>` for one display, and calendar tiles are sent with the clock overlay.
The [schedule](#schedule) carries on regardless, so it soon replaces a tile chosen by hand; the page says when.
Displays don't report what they are showing, so the pages give the last tile sent since the manager started.

**Debug**, at `/debug`, is for setting up and testing:

| Page | Shows |
|---|---|
| Panels (`/debug/panels/<panel>`) | Every tile a panel can draw, with links to each format. A tile that can't be drawn shows the reason |
| Displays (`/debug/displays`) | Set brightness, scroll a message or run a speed test on one display or all; set the DEFCON level by hand; send any scheduled announcement |
| Sensors (`/debug/sensors`) | Raw readings for every node, tests for a node or group, duplicate client IDs, and messages that couldn't be read |
| Network (`/debug/network`) | Network sweep progress, results and earlier runs, with buttons to start one |
| Messages (`/debug/messages`) | Publish any payload to any topic, the broker connection and subscriptions, and recent display messages |
| Settings (`/debug/settings`) | The settings in use and the variable that sets each, the display schedule, and the calendar theme rule for each of the next few days |

The Settings page is read-only: those come from the environment, and changing one needs a restart. Passwords and
keys are shown only as set or not set. Neither app has a login, so keep the manager on a trusted network.

**Sensor locations** (`/debug/sensors/locations`, from the Sensors page) gives each sensor a name and a room.
Choose a sensor, tap its room on the plan, and save. The names are used throughout the Home app, and the rooms by
the [heat map](#heat-map). Changes apply straight away and are kept in `SENSOR_CONFIG_FILE`, which is in
`.gitignore`. If the manager runs in a container, put that file on a volume. `/sensors` includes each node's
`name` and `zone`.

The same data is available as JSON from `/sensors`, `/history/data`, `/wan`, `/presence`, `/defcon`, `/network-sweep` and
`/latest`, with `/events` streaming display messages.

### Calendar themes
![Eight calendar tiles: Alan Turing, Mendeleev, Easter, summer solstice, two advent days, Dickens and Monday: the Moon](images/calendar-themes.png)

*Calendar tiles rendered from the theme collections (the clock fills the blank bottom rows on the display).*

The calendar tile shows the day of week, date and month over a themed 32x22 background image. The bottom
10 rows are left clear, because the display draws its clock there. Themes are defined in JSON
*collections*, one file per set, in *manager/calendar_themes/*. They are re-read on every request, so
edits take effect without a restart.

```json
{
    "description": "Family birthdays.",
    "priority": 100,
    "defaults": {"outline": "#000000"},
    "annual": {
        "13/01": {"title": "Kevin's Birthday", "image": "birthday_kevin.png"}
    }
}
```

A collection can contain any of these rule kinds. When several rules match a day, the **rule kind** decides
first, in this order:

1. `dates`: one specific day, `"dd/mm/yyyy"`
2. `events`: dates calculated each year. These are `easter`, `spring_equinox`, `summer_solstice`,
   `autumn_equinox` and `winter_solstice`. Solstices and equinoxes are placed on the local date.
3. `annual`: the same day every year, `"dd/mm"`
4. `weekdays`: the day of the week, e.g. `"monday"`

If two rules of the same kind match, the collection with the higher `priority` wins. So an entry in
`overrides.json` (a specific date) always wins, and the weekday themes only show on otherwise free days.
Each rule holds a theme: `title`, `image`, an optional text `outline` colour, and optional per-field
`text` colour and position overrides. A collection can also define named `themes` that any collection
reuses by name, and can be switched off with `"enabled": false`. The full format is documented in
*manager/app/calendar_themes.py*.

The current sets, highest priority first:

| Collection | Priority | Contents |
|---|---|---|
| overrides | 1000 | One-off specific dates (empty) |
| birthdays | 100 | Family birthdays |
| seasonal | 80 | Easter, spring and autumn equinoxes, summer solstice |
| advent | 70 | A theme for every day of December |
| tolkien | 50 | The Hobbit and Lord of the Rings anniversaries |
| doctorwho | 45 | Doctor Who episodes and milestones |
| bladerunner, blakes7, scifi, terminator | 40 | Blade Runner, Blake's 7, Alien/Prometheus/Star Trek/Matrix, Terminator |
| marvel | 30 | MCU dates and Marvel debut days |
| midkemia | 20 | Raymond E. Feist's Midkemian calendar |
| computing | 18 | History of computing (Unix and open technology) |
| chemistry | 17 | History of chemistry |
| dickens | 15 | Charles Dickens and the Victorian era |
| weekdays | 10 | Norse and planetary day-of-week themes, and the default |

### Calendar tools
- **`python manager/tools/calendar_report.py [YEAR] [--all]`** lists every themed day of a year, with the
  rule that chose it and anything it hides. It then checks for missing images, unknown theme names,
  duplicate keys and unused images, and exits non-zero on a problem, so it can be run as a check before
  deploying.
- **`python manager/tools/make_calendar_images.py`** regenerates the theme images in
  *manager/static/img/calendar/*. Each image is drawn from a 12x12 ASCII pixel-art sprite in the
  `*_images.py` modules next to it, placed in the corner the text leaves free. To change an image, edit its
  sprite and rerun. Images can also be drawn by hand: any 32x22 PNG works, and other sizes are scaled to
  fit.

## Topics Used
Relative to topic <ORG> which can be set as a parameter. Defaults to drjonea

![Topic hierarchy: one display, all Cosmic Unicorns, or every display](images/topics.jpg)

- drjonea/display/cosmic/<clientid>	
- drjonea/display/cosmic
- drjonea/display
- drjonea/sensor/cosmic/<clientid>

Display commands are JSON objects sent on a display topic. The keys can be combined:

| Key | Example | Effect |
|---|---|---|
| `layout`, `widgets` | `{"layout": "layout2", "widgets": [{"type": "img", "data": "weather.brg565"}, {"type": "txt", "data": "Jon is home"}, {"type": "clock"}]}` | Show a tile fetched from `<httpConn>/32x32/<data>`, with optional scrolling text and clock overlay |
| `duration` | `{"layout": "layout2", "duration": 30, "widgets": [...]}` | With `layout2`: whole seconds to show the tile before going back to the display's own screen, up to 3600. 10 if left out or not valid |
| `defcon` | `{"defcon": 4}` | Set the DEFCON level, 1 to 5 |
| `tz` | `{"tz": 60}` | Set the UTC offset in minutes |
| `blue` | `{"blue": true}` | Night-time blue mode |
| `brightness` | `{"brightness": 0.5}` | Set the brightness, 0.0 to 1.0 |
| `speedtest` | `{"speedtest": true}` | Run the upload speed test (see [Network speed test](#network-speed-test)) |

TwinThing topics used for ping (not under <ORG>):

- GRP/display/TPC/PING, GRP/ALL/TPC/PING and TNG/<clientid>/TPC/PING: ping a group, everything, or one display
- TNG/<clientid>/TPC/PONG: a display's reply, with its IP address

## Provisioning with Ansible
*ansible/roles* holds two roles, used alongside the EMQX roles in
[oracIoTHub](https://github.com/DrJonEA/oracIoTHub):

- **OracIotDisplay** creates a display's MQTT user and ACLs (`purge.json`, `thing.json`,
  `display.json`) and then provisions the hardware over USB serial from the provisioning server, with
  Wi-Fi, MQTT and HTTP settings.
- **OracIotDisplayManager** creates the Display Manager's MQTT user and ACLs (`purge.json`,
  `thing.json`, `displaymanager.json`).

Both work out the MQTT password the same way:

1. Use `passwd` if it is given and not blank.
2. Otherwise use the password stored for that user, read from the `shadow` column of `mqtt_user` and
   decrypted with `mqtt_shadow_key`.
3. Otherwise generate a random 20-character password.

The password is printed by the "Display MQTT Password as debug" task. After the ACL roles have run, it is
written back to `shadow`, encrypted, so later runs reuse it. This step is needed because `purge.json`
deletes and re-creates the user without `shadow`. Without it, a stored password would be lost, and every
run would set a new one and lock out whatever is using the old one. After the first run for the Display
Manager, set the printed password as its `MQTT_PASSWD`.

---

## More from Dr Jon EA

- 📺 **Videos:** [Part 1: MQTT + HTTP: The Unusual Architecture Behind My Pico W Display](https://youtu.be/Bp9ovLeLuKA) · [Part 2: EMQX + HAProxy + Ansible: The IoT Stack Behind My Pico W Display](https://youtu.be/ck1F96P57RM)
- 📝 **Write-up:** [New Tiles, No New Firmware: My Pico W Cosmic Unicorn Display and the IoT Stack Behind It](https://drjonea.co.uk/2026/11/09/cosmic-unicorn-pico-w-home-display-mqtt-http-emqx-haproxy-ansible/)
- 🛠️ **Building my projects:** [How to clone and build from my repos](https://drjonea.co.uk/2025/12/15/building-my-projects-from-repo/)
- 🎓 **Courses and training:** [drjonea.co.uk/training](https://drjonea.co.uk/training/)

Made by [Dr Jon Durrant](https://jondurrant.com) at [Dr Jon EA Ltd](https://drjonea.co.uk) · [YouTube](https://www.youtube.com/@drjonea)
