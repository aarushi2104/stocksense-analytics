const money = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  maximumFractionDigits: 0,
});

const preciseMoney = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  maximumFractionDigits: 2,
});

function showToast(message) {
  const toast = document.querySelector("#toast");
  toast.textContent = message;
  toast.classList.add("show");
  window.setTimeout(() => toast.classList.remove("show"), 3200);
}

async function loadDashboard() {
  const response = await fetch("/api/dashboard");
  const data = await response.json();

  document.querySelector("#revenue").textContent = money.format(data.kpis.revenue);
  document.querySelector("#orders").textContent = data.kpis.orders.toLocaleString();
  document.querySelector("#units").textContent = data.kpis.units.toLocaleString();
  document.querySelector("#aov").textContent = preciseMoney.format(data.kpis.average_order_value);
  document.querySelector("#updated").textContent = `Updated ${data.last_updated}`;

  renderRevenueChart(data.revenue_trend, data.forecast);
  renderCategoryBars(data.category_revenue);
  renderProducts(data.top_products);
  renderAlerts(data.low_stock_alerts);
  renderSegments(data.customer_segments);
}

function renderRevenueChart(actuals, forecast) {
  const canvas = document.querySelector("#revenueChart");
  const ctx = canvas.getContext("2d");
  const width = canvas.width;
  const height = canvas.height;
  ctx.clearRect(0, 0, width, height);

  const values = [...actuals.map((d) => d.revenue), ...forecast.map((d) => d.revenue)];
  const max = Math.max(...values) * 1.18 || 1;
  const padding = { top: 20, right: 24, bottom: 34, left: 52 };
  const plotWidth = width - padding.left - padding.right;
  const plotHeight = height - padding.top - padding.bottom;

  ctx.strokeStyle = "#d9e1e8";
  ctx.lineWidth = 1;
  ctx.font = "12px Inter, sans-serif";
  ctx.fillStyle = "#64717f";

  for (let i = 0; i <= 4; i += 1) {
    const y = padding.top + (plotHeight / 4) * i;
    const value = max - (max / 4) * i;
    ctx.beginPath();
    ctx.moveTo(padding.left, y);
    ctx.lineTo(width - padding.right, y);
    ctx.stroke();
    ctx.fillText(money.format(value), 8, y + 4);
  }

  const points = [...actuals, ...forecast];
  const xFor = (index) => padding.left + (plotWidth / Math.max(points.length - 1, 1)) * index;
  const yFor = (value) => padding.top + plotHeight - (value / max) * plotHeight;

  drawLine(ctx, actuals.map((d, index) => [xFor(index), yFor(d.revenue)]), "#0f766e", false);
  drawLine(
    ctx,
    forecast.map((d, index) => [xFor(actuals.length - 1 + index), yFor(d.revenue)]),
    "#c77d14",
    true
  );

  const lastActual = actuals[actuals.length - 1];
  if (lastActual) {
    ctx.fillStyle = "#17212b";
    ctx.fillText(actuals[0].date.slice(5), padding.left, height - 10);
    ctx.fillText(lastActual.date.slice(5), xFor(actuals.length - 1) - 18, height - 10);
    ctx.fillText("Forecast", width - 86, height - 10);
  }
}

function drawLine(ctx, points, color, dashed) {
  if (!points.length) return;
  ctx.save();
  ctx.strokeStyle = color;
  ctx.lineWidth = 3;
  ctx.setLineDash(dashed ? [7, 7] : []);
  ctx.beginPath();
  points.forEach(([x, y], index) => {
    if (index === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  });
  ctx.stroke();
  ctx.setLineDash([]);
  ctx.fillStyle = color;
  points.forEach(([x, y]) => {
    ctx.beginPath();
    ctx.arc(x, y, 3.5, 0, Math.PI * 2);
    ctx.fill();
  });
  ctx.restore();
}

function renderCategoryBars(categories) {
  const root = document.querySelector("#categoryBars");
  const max = Math.max(...categories.map((item) => item.revenue), 1);
  root.innerHTML = categories
    .map(
      (item) => `
        <div class="bar-row">
          <div class="bar-meta">
            <span>${item.category}</span>
            <span>${money.format(item.revenue)}</span>
          </div>
          <div class="bar-track">
            <div class="bar-fill" style="width: ${(item.revenue / max) * 100}%"></div>
          </div>
        </div>
      `
    )
    .join("");
}

function renderProducts(products) {
  document.querySelector("#productRows").innerHTML = products
    .map(
      (item) => `
        <tr>
          <td><strong>${item.product_name}</strong><br><span>${item.product_id}</span></td>
          <td>${item.category}</td>
          <td>${item.units.toLocaleString()}</td>
          <td>${preciseMoney.format(item.revenue)}</td>
        </tr>
      `
    )
    .join("");
}

function renderAlerts(alerts) {
  const root = document.querySelector("#alerts");
  if (!alerts.length) {
    root.innerHTML = `<div class="alert"><strong>Inventory looks healthy</strong><span>No urgent reorder signals found.</span></div>`;
    return;
  }
  root.innerHTML = alerts
    .map(
      (item) => `
        <div class="alert">
          <strong>${item.product_name}</strong>
          <span>${item.stock} units left, reorder at ${item.reorder_level}. ${
        item.days_left ? `${item.days_left} days of stock remaining.` : "No recent velocity."
      }</span>
        </div>
      `
    )
    .join("");
}

function renderSegments(segments) {
  document.querySelector("#segments").innerHTML = segments
    .map(
      (item) => `
        <div class="segment-card">
          <strong>${item.segment}</strong>
          <span>${item.customers} customers · avg recency ${item.avg_recency} days</span>
          <div class="value">${money.format(item.revenue)}</div>
        </div>
      `
    )
    .join("");
}

async function uploadCsv(kind, inputId) {
  const input = document.querySelector(inputId);
  const file = input.files[0];
  if (!file) {
    showToast(`Choose a ${kind} CSV first.`);
    return;
  }

  const response = await fetch(`/api/upload?kind=${kind}&replace=true`, {
    method: "POST",
    headers: { "Content-Type": "text/csv" },
    body: await file.text(),
  });
  const result = await response.json();
  if (!response.ok) {
    showToast(result.error || "Upload failed.");
    return;
  }
  showToast(`Loaded ${result.rows} ${kind} rows.`);
  await loadDashboard();
}

document.querySelector("#uploadSales").addEventListener("click", () => uploadCsv("sales", "#salesFile"));
document.querySelector("#uploadInventory").addEventListener("click", () => uploadCsv("inventory", "#inventoryFile"));

loadDashboard().catch((error) => {
  showToast("Dashboard failed to load.");
  console.error(error);
});
