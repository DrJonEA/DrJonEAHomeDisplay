// Sensor locations: tap a room on the plan to choose it for the sensor being edited.
(function () {
  "use strict";
  const form = document.getElementById("location");
  if (!form) return;
  const room = form.elements.namedItem("zone");
  const used = new Set(JSON.parse(document.getElementById("used-zones").textContent));

  function show() {
    document.querySelectorAll(".plan [data-zone]").forEach((part) => {
      part.classList.toggle("chosen", part.dataset.zone === room.value);
      part.classList.toggle("used", used.has(part.dataset.zone));
    });
    document.querySelectorAll(".plan [data-label]").forEach((label) => {
      label.classList.toggle("chosen", label.dataset.label === room.value);
    });
  }

  document.querySelector(".plan").addEventListener("click", (event) => {
    const part = event.target.closest("[data-zone]");
    if (!part) return;
    room.value = part.dataset.zone;
    show();
  });
  room.addEventListener("change", show);
  show();
})();
