# StockSense Analytics

A full-stack Python analytics app for small businesses to upload sales and inventory data, monitor revenue, forecast demand, and spot stock risks.

## Why This Is Resume-Worthy

- Full-stack app with a Python backend and a polished dashboard frontend
- CSV ingestion pipeline with validation and SQLite persistence
- Sales forecasting with scikit-learn linear regression
- Customer segmentation with RFM analytics and KMeans clustering
- Low-stock alerts based on inventory and recent sales velocity
- CSV export endpoints for analytics outputs

## Run Locally

Install the Python analytics dependencies if needed:

```bash
python3 -m pip install -r requirements.txt
```

```bash
python3 backend/app.py
```

Then open:

```text
http://localhost:8000
```

## Demo Data

The app seeds itself from:

- `data/sample_sales.csv`
- `data/sample_inventory.csv`

You can upload your own CSVs from the dashboard.

## Expected CSV Columns

Sales CSV:

```text
order_id,date,customer_id,customer_name,product_id,product_name,category,quantity,unit_price
```

Inventory CSV:

```text
product_id,product_name,category,stock,reorder_level,supplier
```
