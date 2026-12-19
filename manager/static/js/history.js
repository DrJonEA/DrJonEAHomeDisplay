// History: one chart per sensor or internet figure, with a marker that moves across them all.
(function () {
  "use strict";
  const root = document.getElementById("charts");
  const NS = "http://www.w3.org/2000/svg";
  const HEIGHT = 170, LEFT = 38, RIGHT = 10, TOP = 10, BOTTOM = 24;
  const DAY = 86400;
  let data = null, charts = [];

  const format = (options) => {
    const f = new Intl.DateTimeFormat("en-GB", { timeZone: root.dataset.timezone, ...options });
    return (t) => f.format(new Date(t * 1000));
  };
  const hour = { hour: "2-digit", minute: "2-digit" };
  // Days shown -> seconds between time labels, the labels, and the time given with a reading.
  const TIMES = {
    1: [6 * 3600, format(hour), format({ weekday: "short", ...hour })],
    7: [2 * DAY, format({ weekday: "short", day: "numeric" }), format({ weekday: "short", day: "numeric", month: "short", ...hour })],
    30: [7 * DAY, format({ day: "numeric", month: "short" }), format({ weekday: "short", day: "numeric", month: "short", ...hour })],
    365: [61 * DAY, format({ month: "short", year: "2-digit" }), format({ weekday: "short", day: "numeric", month: "short", year: "numeric" })],
  };

  function svg(tag, attrs, parent) {
    const el = document.createElementNS(NS, tag);
    Object.entries(attrs).forEach(([k, v]) => el.setAttribute(k, v));
    if (parent) parent.appendChild(el);
    return el;
  }
  function html(tag, className, text, parent) {
    const el = document.createElement(tag);
    el.className = className;
    el.textContent = text;
    parent.appendChild(el);
    return el;
  }

  // Round numbers spanning lo..hi in about four steps.
  function scale(lo, hi) {
    const rough = Math.max(hi - lo, 1) / 4;
    const power = 10 ** Math.floor(Math.log10(rough));
    const step = [1, 2, 5, 10].map((n) => n * power).find((n) => n >= rough);
    const ticks = [];
    for (let n = Math.floor(lo / step); ; n++) {
      ticks.push(Number((n * step).toFixed(6)));
      if (n * step >= hi) return ticks;
    }
  }

  const value = (v) => v.toFixed(data.metric === "humidity" ? 0 : 1);
  const withUnit = (text, unit) => text + (unit === "Mbps" || unit === "ms" ? " " : "") + unit;
  const bytes = (n) => {
    const power = Math.min(4, Math.max(2, Math.floor(Math.log10(Math.max(n, 1)) / 3)));
    return (n / 1000 ** power).toFixed(1) + " " + ["", "", "MB", "GB", "TB"][power];
  };

  function summary(series) {
    const points = series.points;
    const low = Math.min(...points.map((p) => p[2])), high = Math.max(...points.map((p) => p[3]));
    const mean = points.reduce((sum, p) => sum + p[1], 0) / points.length;
    if ("total_bytes" in series) {
      return "Total " + bytes(series.total_bytes) + ", average " + value(mean) + ", peak " + withUnit(value(high), series.unit);
    }
    return "Low " + value(low) + ", average " + value(mean) + ", high " + withUnit(value(high), series.unit);
  }

  // Points in runs, split where readings are missing.
  function runs(points) {
    const found = [];
    points.forEach((p, i) => {
      if (!i || p[0] - points[i - 1][0] > data.join) found.push([]);
      found[found.length - 1].push(p);
    });
    return found;
  }

  function draw() {
    if (!data) return;
    root.textContent = "";
    charts = [];
    if (!data.series.length) {
      html("p", "notice", "Nothing saved for this period.", root);
      return;
    }
    const fromZero = !["temperature", "humidity"].includes(data.metric);
    // Traffic peaks are so far above the average that showing them would flatten the line.
    const band = data.metric !== "traffic";
    const ticksFor = (points) => scale(
      fromZero ? 0 : Math.min(...points.map((p) => p[2])), Math.max(...points.map((p) => p[band ? 3 : 1])));
    const shared = data.shared_scale ? ticksFor(data.series.flatMap((s) => s.points)) : null;
    const [gap, label] = TIMES[data.days];

    // All the cards first, as how many there are decides their width.
    const cards = data.series.map(() => html("section", "card", "", root));
    data.series.forEach((sensor, index) => {
      const ticks = shared || ticksFor(sensor.points);
      const lo = ticks[0], hi = ticks[ticks.length - 1];
      const card = cards[index];
      html("h2", "", sensor.name, card);
      const readout = html("p", "readout", summary(sensor), card);
      const width = Math.max(card.clientWidth - 32, 200);
      const x = (t) => LEFT + ((t - data.start) / (data.end - data.start)) * (width - LEFT - RIGHT);
      const y = (v) => HEIGHT - BOTTOM - ((v - lo) / (hi - lo)) * (HEIGHT - TOP - BOTTOM);
      const chart = svg("svg", {
        class: "chart", viewBox: "0 0 " + width + " " + HEIGHT, height: HEIGHT, tabindex: 0, role: "img",
        "aria-label": sensor.name + ". " + summary(sensor) + ". Arrow keys move through the readings.",
      }, card);
      ticks.forEach((tick) => {
        svg("line", { class: "grid", x1: LEFT, x2: width - RIGHT, y1: y(tick), y2: y(tick) }, chart);
        svg("text", { x: LEFT - 6, y: y(tick), "text-anchor": "end", "dominant-baseline": "central" }, chart).textContent = tick;
      });
      const first = Math.ceil((data.start + data.utc_offset) / gap) * gap - data.utc_offset;
      for (let t = first; t < data.end; t += gap) {
        if (x(t) < LEFT + 16 || x(t) > width - RIGHT - 16) continue;
        svg("text", { x: x(t), y: HEIGHT - 6, "text-anchor": "middle" }, chart).textContent = label(t);
      }
      runs(sensor.points).forEach((run) => {
        if (run.length === 1 || (data.metric === "speedtest" && sensor.points.length <= 60)) {
          run.forEach((p) => svg("circle", { class: "dot", cx: x(p[0]), cy: y(p[1]), r: data.metric === "speedtest" ? 3 : 2 }, chart));
        }
        if (run.length === 1) return;
        const path = (points, column) => points.map((p) => x(p[0]).toFixed(1) + "," + y(p[column]).toFixed(1)).join(" L");
        if (band) svg("path", { class: "band", d: "M" + path(run, 3) + " L" + path([...run].reverse(), 2) + "Z" }, chart);
        svg("path", { class: "trace", d: "M" + path(run, 1) }, chart);
      });
      const marker = svg("g", { class: "marker", visibility: "hidden" }, chart);
      const line = svg("line", { y1: TOP, y2: HEIGHT - BOTTOM }, marker);
      const dot = svg("circle", { r: 4 }, marker);
      charts.push({ sensor, readout, x, y, marker, line, dot });

      const follow = (event) => {
        const box = chart.getBoundingClientRect();
        const across = ((event.clientX - box.left) / box.width) * width;
        mark(data.start + ((across - LEFT) / (width - LEFT - RIGHT)) * (data.end - data.start));
      };
      chart.addEventListener("pointermove", follow);
      chart.addEventListener("pointerdown", follow);
      chart.addEventListener("pointerleave", (event) => { if (event.pointerType === "mouse") mark(null); });
      chart.addEventListener("blur", () => mark(null));
      chart.addEventListener("keydown", (event) => {
        const move = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
        if (!move) return;
        event.preventDefault();
        const points = sensor.points;
        const at = marked === null ? -1 : points.indexOf(nearest(points, marked));
        mark(points[at < 0 ? (move < 0 ? points.length - 1 : 0) : Math.min(points.length - 1, Math.max(0, at + move))][0]);
      });
    });
    if (marked !== null) mark(marked);
  }

  let marked = null;
  const nearest = (points, t) => points.reduce((best, p) => (Math.abs(p[0] - t) < Math.abs(best[0] - t) ? p : best));

  function mark(t) {
    marked = t;
    charts.forEach((c) => {
      const p = t === null ? null : nearest(c.sensor.points, t);
      const shown = p && Math.abs(p[0] - t) <= data.join;
      c.marker.setAttribute("visibility", shown ? "visible" : "hidden");
      if (!shown) {
        c.readout.textContent = t === null ? summary(c.sensor) : "No reading then";
        return;
      }
      const at = c.x(p[0]);
      c.line.setAttribute("x1", at);
      c.line.setAttribute("x2", at);
      c.dot.setAttribute("cx", at);
      c.dot.setAttribute("cy", c.y(p[1]));
      c.readout.textContent = withUnit(value(p[1]), c.sensor.unit) +
        ("total_bytes" in c.sensor ? ", peak " + value(p[3]) : p[2] !== p[3] ? " (" + value(p[2]) + " to " + value(p[3]) + ")" : "") + ", " + TIMES[data.days][2](p[0]);
    });
  }

  async function load() {
    try {
      const resp = await fetch(root.dataset.source, { cache: "no-store" });
      const reply = await resp.json();
      if (!resp.ok) throw new Error(reply.error);
      data = reply;
      draw();
    } catch (err) {
      if (!data) {
        root.textContent = "";
        html("p", "notice", err.message || "Couldn't reach the manager", root);
      }
    }
  }

  let lastWidth = root.clientWidth;
  new ResizeObserver(() => {
    if (root.clientWidth !== lastWidth) { lastWidth = root.clientWidth; draw(); }
  }).observe(root);
  load();
  if (root.dataset.latest) setInterval(() => { if (!document.hidden && marked === null) load(); }, 5 * 60 * 1000);
})();
