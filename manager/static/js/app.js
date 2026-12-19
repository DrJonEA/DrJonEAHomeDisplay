// Shared by both web apps: live sections, actions without a page reload, and tile picture errors.
(function () {
  "use strict";

  // --- Short confirmation messages ---
  let toast;
  let toastTimer;
  function notify(message, isError) {
    if (!toast) {
      toast = document.createElement("div");
      toast.className = "toast";
      toast.setAttribute("role", "status");
      document.body.appendChild(toast);
    }
    toast.textContent = message;
    toast.classList.toggle("error", Boolean(isError));
    toast.classList.add("visible");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => toast.classList.remove("visible"), isError ? 6000 : 3000);
  }

  // --- Live sections: <div id="..." data-live="seconds"> is re-fetched from this page's own URL ---
  const served = new Map(); // id -> HTML as last served, to leave unchanged sections alone
  const sections = () => document.querySelectorAll("[data-live][id]");
  sections().forEach((el) => served.set(el.id, el.innerHTML));

  let timer;
  let latest = 0;
  function schedule() {
    clearTimeout(timer);
    const waits = [...sections()].map((el) => Number(el.dataset.live)).filter((n) => n > 0);
    if (waits.length) timer = setTimeout(refresh, Math.min(...waits) * 1000);
  }

  async function refresh() {
    clearTimeout(timer);
    if (document.hidden) return; // resumes on visibilitychange
    const request = ++latest;
    try {
      const resp = await fetch(location.href, { cache: "no-store" });
      const page = new DOMParser().parseFromString(resp.ok ? await resp.text() : "", "text/html");
      if (request !== latest) return; // a newer refresh has overtaken this one
      document.body.classList.toggle("offline", !resp.ok);
      sections().forEach((el) => {
        const fresh = page.getElementById(el.id);
        if (!fresh || served.get(el.id) === fresh.innerHTML) return;
        served.set(el.id, fresh.innerHTML);
        el.dataset.live = fresh.dataset.live;
        const focused = el.contains(document.activeElement) ? document.activeElement : null;
        const scrolled = [...el.querySelectorAll(".table-scroll")].map((s) => s.scrollLeft);
        el.innerHTML = fresh.innerHTML;
        el.querySelectorAll(".table-scroll").forEach((s, i) => { s.scrollLeft = scrolled[i] || 0; });
        if (focused) restoreFocus(el, focused);
      });
    } catch (err) {
      document.body.classList.add("offline");
    }
    if (request === latest) schedule();
  }

  function restoreFocus(root, old) {
    const same = [...root.querySelectorAll(old.tagName)].find((el) =>
      el.name === old.name && el.value === old.value && el.getAttribute("href") === old.getAttribute("href") &&
      (!el.form || !old.form || [...new FormData(el.form)].join() === [...new FormData(old.form)].join()));
    if (same) same.focus({ preventScroll: true });
  }

  document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
  schedule();

  // --- Actions: <form data-action> posts in the background. data-with adds another form's fields ---
  document.addEventListener("submit", async (event) => {
    const form = event.target;
    if (!form.matches("[data-action]")) return;
    event.preventDefault();
    const button = event.submitter;
    const body = new URLSearchParams(new FormData(form));
    if (button && button.name) body.set(button.name, button.value);
    const extra = form.dataset.with && document.getElementById(form.dataset.with);
    if (extra) new FormData(extra).forEach((value, name) => body.set(name, value));
    if (button) button.classList.add("busy");
    try {
      // getAttribute: a field called "action" would hide form.action.
      const resp = await fetch(form.getAttribute("action"), {
        method: "POST", body, headers: { Accept: "application/json" },
      });
      const reply = await resp.json();
      notify(reply.message, !resp.ok);
      refresh();
    } catch (err) {
      notify("Couldn't reach the manager", true);
    } finally {
      if (button) button.classList.remove("busy");
    }
  });

  document.addEventListener("input", (event) => {
    const output = event.target.type === "range" && event.target.closest("label").querySelector("output");
    if (output) output.textContent = event.target.value + "%";
  });

  // --- A tile that can't be drawn shows the server's reason in place of a broken picture ---
  function explain(img) {
    const note = document.createElement("span");
    note.className = "tile-reason";
    note.style.aspectRatio = img.getAttribute("width") + " / " + img.getAttribute("height");
    note.textContent = "Not available";
    img.replaceWith(note);
    fetch(img.src)
      .then((resp) => (resp.ok ? null : resp.text()))
      .then((reason) => { if (reason) note.textContent = reason; })
      .catch(() => {});
  }
  document.addEventListener("error", (event) => {
    if (event.target.matches && event.target.matches("img.tile-image")) explain(event.target);
  }, true);
  document.querySelectorAll("img.tile-image").forEach((img) => {
    if (img.complete && img.naturalWidth === 0) explain(img);
  });
})();
