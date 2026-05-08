from __future__ import annotations

import csv
import io
import json
import sqlite3
from datetime import datetime, timedelta
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.linear_model import LinearRegression
from sklearn.preprocessing import StandardScaler


ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
DB_PATH = DATA_DIR / "stocksense.sqlite"
FRONTEND_DIR = ROOT / "frontend"

SALES_COLUMNS = [
    "order_id",
    "date",
    "customer_id",
    "customer_name",
    "product_id",
    "product_name",
    "category",
    "quantity",
    "unit_price",
]

INVENTORY_COLUMNS = [
    "product_id",
    "product_name",
    "category",
    "stock",
    "reorder_level",
    "supplier",
]


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    DATA_DIR.mkdir(exist_ok=True)
    with connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS sales (
                order_id TEXT,
                date TEXT,
                customer_id TEXT,
                customer_name TEXT,
                product_id TEXT,
                product_name TEXT,
                category TEXT,
                quantity INTEGER,
                unit_price REAL,
                revenue REAL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS inventory (
                product_id TEXT PRIMARY KEY,
                product_name TEXT,
                category TEXT,
                stock INTEGER,
                reorder_level INTEGER,
                supplier TEXT
            )
            """
        )

        sales_count = conn.execute("SELECT COUNT(*) FROM sales").fetchone()[0]
        inventory_count = conn.execute("SELECT COUNT(*) FROM inventory").fetchone()[0]

    if sales_count == 0:
        import_sales(DATA_DIR / "sample_sales.csv", replace=True)
    if inventory_count == 0:
        import_inventory(DATA_DIR / "sample_inventory.csv", replace=True)


def read_table(table: str) -> pd.DataFrame:
    with connect() as conn:
        return pd.read_sql_query(f"SELECT * FROM {table}", conn)


def normalize_sales(df: pd.DataFrame) -> pd.DataFrame:
    missing = set(SALES_COLUMNS) - set(df.columns)
    if missing:
        raise ValueError(f"Missing sales columns: {', '.join(sorted(missing))}")

    clean = df[SALES_COLUMNS].copy()
    clean["date"] = pd.to_datetime(clean["date"], errors="coerce")
    clean["quantity"] = pd.to_numeric(clean["quantity"], errors="coerce").fillna(0).astype(int)
    clean["unit_price"] = pd.to_numeric(clean["unit_price"], errors="coerce").fillna(0.0)
    clean = clean.dropna(subset=["date", "order_id", "product_id", "customer_id"])
    clean["date"] = clean["date"].dt.strftime("%Y-%m-%d")
    clean["revenue"] = clean["quantity"] * clean["unit_price"]
    return clean


def normalize_inventory(df: pd.DataFrame) -> pd.DataFrame:
    missing = set(INVENTORY_COLUMNS) - set(df.columns)
    if missing:
        raise ValueError(f"Missing inventory columns: {', '.join(sorted(missing))}")

    clean = df[INVENTORY_COLUMNS].copy()
    clean["stock"] = pd.to_numeric(clean["stock"], errors="coerce").fillna(0).astype(int)
    clean["reorder_level"] = pd.to_numeric(clean["reorder_level"], errors="coerce").fillna(0).astype(int)
    clean = clean.dropna(subset=["product_id", "product_name"])
    return clean


def import_sales(path: Path, replace: bool) -> int:
    df = normalize_sales(pd.read_csv(path))
    with connect() as conn:
        if replace:
            conn.execute("DELETE FROM sales")
        df.to_sql("sales", conn, if_exists="append", index=False)
    return len(df)


def import_inventory(path: Path, replace: bool) -> int:
    df = normalize_inventory(pd.read_csv(path))
    with connect() as conn:
        if replace:
            conn.execute("DELETE FROM inventory")
        df.to_sql("inventory", conn, if_exists="append", index=False)
    return len(df)


def money(value: float) -> float:
    return round(float(value), 2)


def dashboard_payload() -> dict:
    sales = read_table("sales")
    inventory = read_table("inventory")
    if sales.empty:
        return {"error": "No sales data loaded"}

    sales["date"] = pd.to_datetime(sales["date"])
    sales["revenue"] = sales["quantity"] * sales["unit_price"]

    total_revenue = sales["revenue"].sum()
    total_orders = sales["order_id"].nunique()
    total_units = sales["quantity"].sum()
    avg_order_value = total_revenue / max(total_orders, 1)

    by_day = (
        sales.groupby("date", as_index=False)["revenue"]
        .sum()
        .sort_values("date")
    )
    revenue_trend = [
        {"date": row.date.strftime("%Y-%m-%d"), "revenue": money(row.revenue)}
        for row in by_day.itertuples()
    ]

    category_revenue = (
        sales.groupby("category", as_index=False)["revenue"]
        .sum()
        .sort_values("revenue", ascending=False)
    )

    top_products = (
        sales.groupby(["product_id", "product_name", "category"], as_index=False)
        .agg(units=("quantity", "sum"), revenue=("revenue", "sum"))
        .sort_values("revenue", ascending=False)
        .head(8)
    )

    product_payload = [
        {
            "product_id": row.product_id,
            "product_name": row.product_name,
            "category": row.category,
            "units": int(row.units),
            "revenue": money(row.revenue),
        }
        for row in top_products.itertuples()
    ]

    alerts = low_stock_alerts(sales, inventory)
    forecast = sales_forecast(by_day)
    segments = customer_segments(sales)

    return {
        "kpis": {
            "revenue": money(total_revenue),
            "orders": int(total_orders),
            "units": int(total_units),
            "average_order_value": money(avg_order_value),
        },
        "revenue_trend": revenue_trend,
        "category_revenue": [
            {"category": row.category, "revenue": money(row.revenue)}
            for row in category_revenue.itertuples()
        ],
        "top_products": product_payload,
        "low_stock_alerts": alerts,
        "forecast": forecast,
        "customer_segments": segments,
        "inventory_count": int(len(inventory)),
        "last_updated": datetime.now().strftime("%Y-%m-%d %H:%M"),
    }


def sales_forecast(by_day: pd.DataFrame) -> list[dict]:
    if len(by_day) < 2:
        return []

    daily = by_day.copy().sort_values("date")
    daily["day_number"] = (daily["date"] - daily["date"].min()).dt.days
    model = LinearRegression()
    model.fit(daily[["day_number"]], daily["revenue"])

    start = int(daily["day_number"].max()) + 1
    future_days = np.arange(start, start + 14).reshape(-1, 1)
    predictions = np.maximum(model.predict(future_days), 0)
    first_date = daily["date"].min()

    return [
        {
            "date": (first_date + timedelta(days=int(day[0]))).strftime("%Y-%m-%d"),
            "revenue": money(pred),
        }
        for day, pred in zip(future_days, predictions)
    ]


def low_stock_alerts(sales: pd.DataFrame, inventory: pd.DataFrame) -> list[dict]:
    if inventory.empty:
        return []

    latest = sales["date"].max()
    recent = sales[sales["date"] >= latest - pd.Timedelta(days=30)]
    velocity = (
        recent.groupby("product_id", as_index=False)["quantity"]
        .sum()
        .rename(columns={"quantity": "units_30d"})
    )
    merged = inventory.merge(velocity, on="product_id", how="left")
    merged["units_30d"] = merged["units_30d"].fillna(0)
    merged["daily_velocity"] = merged["units_30d"] / 30
    merged["days_left"] = np.where(
        merged["daily_velocity"] > 0,
        merged["stock"] / merged["daily_velocity"],
        np.inf,
    )
    risky = merged[
        (merged["stock"] <= merged["reorder_level"]) | (merged["days_left"] <= 21)
    ].sort_values(["days_left", "stock"])

    alerts = []
    for row in risky.itertuples():
        days_left = None if np.isinf(row.days_left) else round(float(row.days_left), 1)
        alerts.append(
            {
                "product_id": row.product_id,
                "product_name": row.product_name,
                "stock": int(row.stock),
                "reorder_level": int(row.reorder_level),
                "daily_velocity": round(float(row.daily_velocity), 2),
                "days_left": days_left,
                "supplier": row.supplier,
            }
        )
    return alerts


def customer_segments(sales: pd.DataFrame) -> list[dict]:
    snapshot_date = sales["date"].max() + pd.Timedelta(days=1)
    rfm = (
        sales.groupby(["customer_id", "customer_name"], as_index=False)
        .agg(
            last_purchase=("date", "max"),
            frequency=("order_id", "nunique"),
            monetary=("revenue", "sum"),
        )
    )
    rfm["recency"] = (snapshot_date - rfm["last_purchase"]).dt.days

    if len(rfm) < 3:
        rfm["segment"] = "Growing"
    else:
        features = rfm[["recency", "frequency", "monetary"]]
        scaled = StandardScaler().fit_transform(features)
        cluster_count = min(4, len(rfm))
        kmeans = KMeans(n_clusters=cluster_count, random_state=42, n_init=10)
        rfm["cluster"] = kmeans.fit_predict(scaled)

        summaries = rfm.groupby("cluster").agg(
            recency=("recency", "mean"),
            frequency=("frequency", "mean"),
            monetary=("monetary", "mean"),
        )
        ranked = summaries.sort_values(["monetary", "frequency", "recency"], ascending=[False, False, True])
        labels = ["Champions", "Loyal Buyers", "Promising", "At Risk"]
        mapping = {cluster: labels[index] for index, cluster in enumerate(ranked.index)}
        rfm["segment"] = rfm["cluster"].map(mapping)

    grouped = (
        rfm.groupby("segment", as_index=False)
        .agg(customers=("customer_id", "count"), revenue=("monetary", "sum"), avg_recency=("recency", "mean"))
        .sort_values("revenue", ascending=False)
    )

    return [
        {
            "segment": row.segment,
            "customers": int(row.customers),
            "revenue": money(row.revenue),
            "avg_recency": round(float(row.avg_recency), 1),
        }
        for row in grouped.itertuples()
    ]


def dataframe_to_csv(df: pd.DataFrame) -> bytes:
    buffer = io.StringIO()
    df.to_csv(buffer, index=False, quoting=csv.QUOTE_MINIMAL)
    return buffer.getvalue().encode("utf-8")


class StockSenseHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(FRONTEND_DIR), **kwargs)

    def log_message(self, format: str, *args) -> None:
        return

    def send_json(self, payload: dict, status: int = HTTPStatus.OK) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/api/dashboard":
            self.send_json(dashboard_payload())
            return

        if parsed.path == "/api/export":
            table = parse_qs(parsed.query).get("table", ["sales"])[0]
            if table not in {"sales", "inventory"}:
                self.send_json({"error": "table must be sales or inventory"}, HTTPStatus.BAD_REQUEST)
                return
            body = dataframe_to_csv(read_table(table))
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/csv")
            self.send_header("Content-Disposition", f'attachment; filename="{table}.csv"')
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if parsed.path.startswith("/api/"):
            self.send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)
            return

        if parsed.path == "/":
            self.path = "/index.html"
        super().do_GET()

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path != "/api/upload":
            self.send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)
            return

        length = int(self.headers.get("Content-Length", "0"))
        content_type = self.headers.get("Content-Type", "")
        query = parse_qs(parsed.query)
        kind = query.get("kind", ["sales"])[0]
        replace = query.get("replace", ["true"])[0].lower() == "true"

        if "text/csv" not in content_type and "application/vnd.ms-excel" not in content_type:
            self.send_json({"error": "Upload a CSV file"}, HTTPStatus.BAD_REQUEST)
            return

        body = self.rfile.read(length).decode("utf-8")
        df = pd.read_csv(io.StringIO(body))

        try:
            if kind == "sales":
                clean = normalize_sales(df)
                with connect() as conn:
                    if replace:
                        conn.execute("DELETE FROM sales")
                    clean.to_sql("sales", conn, if_exists="append", index=False)
            elif kind == "inventory":
                clean = normalize_inventory(df)
                with connect() as conn:
                    if replace:
                        conn.execute("DELETE FROM inventory")
                    clean.to_sql("inventory", conn, if_exists="append", index=False)
            else:
                self.send_json({"error": "kind must be sales or inventory"}, HTTPStatus.BAD_REQUEST)
                return
        except Exception as exc:
            self.send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
            return

        self.send_json({"status": "ok", "rows": int(len(clean)), "kind": kind, "replace": replace})


def main() -> None:
    init_db()
    server = ThreadingHTTPServer(("localhost", 8000), StockSenseHandler)
    print("StockSense Analytics running at http://localhost:8000")
    server.serve_forever()


if __name__ == "__main__":
    main()
