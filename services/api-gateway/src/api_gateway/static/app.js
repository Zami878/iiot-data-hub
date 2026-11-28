// Polls the API once per second and renders one card per motor.
// Values are inserted with textContent (never innerHTML), so data can't inject HTML.
"use strict";

const PROTOCOLS = { mqtt: "MQTT", modbus: "Modbus TCP", opcua: "OPC UA" };
const LABELS = { temperature: "Temperature", vibration: "Vibration", current: "Current", speed: "Speed", load: "Load" };

function el(tag, attrs = {}, text = "") {
  const node = document.createElement(tag);
  Object.entries(attrs).forEach(([k, v]) => node.setAttribute(k, v));
  if (text) node.textContent = text;
  return node;
}

function renderCard(data) {
  const card = el("section", { class: "card" });
  card.append(el("h2", {}, data.device_id));
  const protocol = data.values[0]?.source_protocol;
  if (protocol) card.append(el("p", { class: "protocol" }, `via ${PROTOCOLS[protocol] ?? protocol}`));
  const table = el("table");
  for (const v of data.values) {
    const row = el("tr", { title: `${v.quality}, ${v.age_s}s old` });
    row.append(
      el("td", { class: v.quality }, `${LABELS[v.metric] ?? v.metric}${v.quality === "good" ? "" : ` (${v.quality})`}`),
      el("td", { class: "value" }, v.value.toFixed(v.metric === "speed" ? 0 : 2)),
      el("td", { class: "unit" }, v.unit),
    );
    table.append(row);
  }
  card.append(table);
  return card;
}

async function refresh() {
  const status = document.getElementById("status");
  try {
    const { motors } = await (await fetch("/api/v1/motors")).json();
    const results = await Promise.all(
      motors.map(async (id) => {
        const res = await fetch(`/api/v1/motors/${encodeURIComponent(id)}/latest`);
        return res.ok ? res.json() : null;
      }),
    );
    document.getElementById("motors").replaceChildren(...results.filter(Boolean).map(renderCard));
    status.textContent = motors.length ? `Updated ${new Date().toLocaleTimeString()}` : "No motors reporting yet.";
  } catch (err) {
    status.textContent = `API unavailable, retrying… (${err})`;
  }
}

refresh();
setInterval(refresh, 1000);
