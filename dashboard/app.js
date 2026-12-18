const API_BASE = "";

let telemetryChart = null;

function initChart() {
  const ctx = document.getElementById("telemetryChart");
  if (!ctx || typeof Chart === "undefined") return;

  telemetryChart = new Chart(ctx, {
    type: "line",
    data: {
      labels: [],
      datasets: [
        {
          label: "Température (°C)",
          data: [],
          borderColor: "#f97316",
          backgroundColor: "rgba(249, 115, 22, 0.12)",
          yAxisID: "y",
          tension: 0.25,
        },
        {
          label: "Fumée / Gaz (ppm)",
          data: [],
          borderColor: "#38bdf8",
          backgroundColor: "rgba(56, 189, 248, 0.12)",
          yAxisID: "y1",
          tension: 0.25,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      animation: false,
      scales: {
        x: { ticks: { color: "#94a3b8", maxTicksLimit: 8 }, grid: { color: "#1e293b" } },
        y: {
          type: "linear",
          position: "left",
          ticks: { color: "#f97316" },
          grid: { color: "#334155" },
        },
        y1: {
          type: "linear",
          position: "right",
          ticks: { color: "#38bdf8" },
          grid: { drawOnChartArea: false },
        },
      },
      plugins: {
        legend: { labels: { color: "#e2e8f0" } },
      },
    },
  });
}

function alertBadgeClass(level) {
  if (level === "CRITICAL") return "pill pill-critical";
  if (level === "PRE_ALERT") return "pill pill-pre";
  return "pill pill-normal";
}

function formatTime(isoStr) {
  if (!isoStr) return "--";
  const d = new Date(isoStr);
  return isNaN(d.getTime()) ? isoStr : d.toLocaleTimeString("fr-FR");
}

function renderStatus(data) {
  const act = data.actuators || {};
  const zones = data.zones || [];

  const badgeAlert = document.getElementById("badge-alert");
  badgeAlert.textContent = act.alert_level || "NORMAL";
  badgeAlert.className = alertBadgeClass(act.alert_level);

  const badgeMqtt = document.getElementById("badge-mqtt");
  badgeMqtt.textContent = act.mqtt_connected ? "MQTT: Connecté" : "MQTT: Hors-ligne";

  const badgeDb = document.getElementById("badge-db");
  badgeDb.textContent = act.db_mode === "firebase_rtdb" ? "BD: Firebase" : "BD: Cache Local";

  document.getElementById("mode-badge").textContent = `Mode: ${act.control_mode || "AUTO"}`;
  document.getElementById("last-reason").textContent = act.reason || "";
  document.getElementById("kpi-pump").textContent =
    `Pompe: ${act.extinguisher ? "ON" : "OFF"} | Buzzer: ${act.buzzer ? "ON" : "OFF"}`;

  document.querySelectorAll("[data-mode]").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.mode === act.control_mode);
  });

  if (zones.length > 0) {
    // Met en avant la zone la plus critique ou la plus recente
    const primary = [...zones].sort((a, b) => b.smoke_ppm - a.smoke_ppm)[0];
    document.getElementById("kpi-temp").textContent = `${primary.temperature} °C`;
    document.getElementById("kpi-hum").textContent = `${primary.humidity} %`;
    document.getElementById("kpi-smoke").textContent = `${primary.smoke_ppm} ppm`;
    document.getElementById("kpi-zone").textContent = `Zone: ${primary.zone}`;
    document.getElementById("kpi-ai").textContent =
      `${primary.alert_level} (${Math.round((primary.ai_confidence || 0) * 100)}%)`;
  }

  const mapEl = document.getElementById("thermal-map");
  mapEl.innerHTML = zones
    .map(
      (z) => `
      <div class="zone-tile ${z.alert_level || "NORMAL"}">
        <div class="zone-title">${z.zone}</div>
        <div class="zone-metrics">
          <span>${z.temperature} °C</span>
          <span>${z.smoke_ppm} ppm</span>
        </div>
        <div class="hint">${z.alert_level}${z.is_anomaly ? " • Anomalie IA" : ""}</div>
      </div>`
    )
    .join("");
}

function renderHistory(items) {
  if (!telemetryChart) return;
  telemetryChart.data.labels = items.map((i) => formatTime(i.timestamp));
  telemetryChart.data.datasets[0].data = items.map((i) => i.temperature);
  telemetryChart.data.datasets[1].data = items.map((i) => i.smoke_ppm);
  telemetryChart.update();
}

function renderAlerts(items) {
  document.getElementById("alerts-count").textContent = `${items.length} événement(s)`;
  const tbody = document.getElementById("alerts-body");
  if (!items.length) {
    tbody.innerHTML = '<tr><td colspan="7" class="empty">Aucune alerte enregistrée.</td></tr>';
    return;
  }
  tbody.innerHTML = items
    .map(
      (a) => `
      <tr>
        <td>${formatTime(a.timestamp)}</td>
        <td style="text-transform:capitalize">${a.zone || "--"}</td>
        <td><span class="${alertBadgeClass(a.alert_level)}">${a.alert_level}</span></td>
        <td>${a.temperature ?? "--"} °C</td>
        <td>${a.smoke_ppm ?? "--"} ppm</td>
        <td>${a.reason || "--"}</td>
        <td>${a.acknowledged ? "Acquittée" : "Active"}</td>
      </tr>`
    )
    .join("");
}

async function refreshAll() {
  try {
    const [statusRes, histRes, alertsRes] = await Promise.all([
      fetch(`${API_BASE}/api/status`),
      fetch(`${API_BASE}/api/history?limit=30`),
      fetch(`${API_BASE}/api/alerts?limit=20`),
    ]);
    if (statusRes.ok) renderStatus(await statusRes.json());
    if (histRes.ok) renderHistory((await histRes.json()).items || []);
    if (alertsRes.ok) renderAlerts((await alertsRes.json()).items || []);
  } catch (err) {
    console.warn("Erreur rafraîchissement API:", err);
  }
}

async function setControlMode(mode) {
  await fetch(`${API_BASE}/api/control/mode`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ mode }),
  });
  await refreshAll();
}

async function setPump(extinguisher) {
  await fetch(`${API_BASE}/api/control/pump`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ extinguisher }),
  });
  await refreshAll();
}

async function acknowledgeAlert() {
  await fetch(`${API_BASE}/api/control/ack`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ zone: "cuisine" }),
  });
  await refreshAll();
}

async function sendScenario(temperature, humidity, smoke_ppm) {
  await fetch(`${API_BASE}/api/simulate/reading`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ zone: "cuisine", temperature, humidity, smoke_ppm }),
  });
  await refreshAll();
}

document.addEventListener("DOMContentLoaded", () => {
  initChart();
  refreshAll();
  setInterval(refreshAll, 2000);
});
