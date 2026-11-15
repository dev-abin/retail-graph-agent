"""Generate the small, entirely fictional retailer dataset. Standard library only."""

import argparse
import csv
import json
import random
from datetime import date, timedelta


from retail_agent.common import ROOT

OUTPUT = ROOT / "data"
AS_OF = date(2026, 11, 9)
SEED = 42
SOURCE = "synthetic_retail_fixture_v1"


def stamped(**fields):
    return {**fields, "is_synthetic": True, "source_id": SOURCE}


def build_data():
    rng = random.Random(SEED)
    categories = [
        stamped(category_id="BAT", name="Batteries"),
        stamped(category_id="AIR", name="Air fryers"),
        stamped(category_id="FAN", name="Fans"),
    ]
    warehouses = [
        stamped(warehouse_id="W01", name="Central warehouse", location="Bengaluru"),
        stamped(warehouse_id="W02", name="Secondary warehouse", location="Chennai"),
    ]
    # All names, brands, prices and costs below are fictional; prices are INR.
    specs = [
        ("B01", "AA Alkaline 4 Pack", "BAT", "VoltNest", 200, 140),
        ("B02", "AAA Alkaline 4 Pack", "BAT", "VoltNest", 180, 120),
        ("B03", "9V Alkaline 2 Pack", "BAT", "CellHarbor", 250, 170),
        ("B04", "Rechargeable AA Starter Kit", "BAT", "CellHarbor", 900, 620),
        ("A01", "Air Fryer 4L", "AIR", "CrispNest", 6500, 4800),
        ("A02", "Air Fryer 5L", "AIR", "CrispNest", 8000, 5700),
        ("A03", "Compact Air Fryer 2L", "AIR", "HeatHarbor", 4500, 3400),
        ("A04", "Smart Air Fryer 6L", "AIR", "HeatHarbor", 10000, 7600),
        ("F01", "Table Fan 400mm", "FAN", "BreezeNest", 1800, 1200),
        ("F02", "Ceiling Fan 1200mm", "FAN", "BreezeNest", 2200, 1500),
        ("F03", "Pedestal Fan 400mm", "FAN", "WindHarbor", 2400, 1700),
        ("F04", "Desk Fan 200mm", "FAN", "WindHarbor", 1200, 800),
    ]
    products = [
        stamped(
            product_id=pid,
            name=name,
            category_id=cat,
            brand=brand,
            price=price,
            cost=cost,
            currency="INR",
            snapshot_date=str(AS_OF),
        )
        for pid, name, cat, brand, price, cost in specs
    ]

    # quantity is available stock at AS_OF, not the opening balance of the sales window.
    batch_specs = [
        ("B01", "W01", 180, 12),
        ("B01", "W02", 40, 150),
        ("B02", "W01", 70, 180),
        ("B02", "W02", 20, 210),
        ("B03", "W01", 35, 10),
        ("B04", "W02", 300, 240),
        ("A01", "W01", 100, None),
        ("A02", "W01", 55, None),
        ("A02", "W02", 5, None),
        ("A03", "W02", 40, None),
        ("A04", "W01", 50, None),
        ("F01", "W01", 25, None),
        ("F02", "W01", 95, None),
        ("F02", "W02", 25, None),
        ("F03", "W02", 100, None),
        ("F04", "W01", 60, None),
    ]
    batches = [
        stamped(
            batch_id=f"IB{i:02d}",
            product_id=pid,
            warehouse_id=wid,
            available_quantity=qty,
            expiry_date=str(AS_OF + timedelta(days=expiry))
            if expiry is not None
            else None,
            snapshot_date=str(AS_OF),
        )
        for i, (pid, wid, qty, expiry) in enumerate(batch_specs, 1)
    ]
    replenishments = [
        stamped(
            replenishment_id="R01",
            product_id="F01",
            warehouse_id="W01",
            expected_quantity=200,
            expected_arrival_date=str(AS_OF + timedelta(days=21)),
            status="delayed",
            snapshot_date=str(AS_OF),
        ),
        stamped(
            replenishment_id="R02",
            product_id="F02",
            warehouse_id="W01",
            expected_quantity=100,
            expected_arrival_date=str(AS_OF + timedelta(days=7)),
            status="confirmed",
            snapshot_date=str(AS_OF),
        ),
    ]

    performance = []
    for p in products:
        pid = p["product_id"]
        for day_index in range(30):
            day = AS_OF - timedelta(days=30 - day_index)
            if pid == "B01":
                units, visits = 4, rng.randint(90, 110)
            elif pid == "B02":
                units, visits = 5, rng.randint(85, 115)
            elif pid == "B03":
                units, visits = 7, rng.randint(110, 140)
            elif pid == "B04":
                units, visits = 1, rng.randint(65, 85)
            elif pid == "A01":
                units, visits = 2, 20
            elif pid == "A02":
                units, visits = 4, rng.randint(110, 130)
            elif pid == "A03":
                units, visits = (1 if day_index % 4 == 0 else 0), 15
            elif pid == "A04":
                units, visits = 0, None
            elif pid == "F01":
                units = 3 if day_index < 16 else (4 if day_index < 23 else 10)
                visits = units * 20 + rng.randint(0, 10)
            elif pid == "F02":
                units, visits = 4, rng.randint(85, 105)
            elif pid == "F03":
                units, visits = (3 if day_index < 23 else 1), rng.randint(60, 80)
            else:
                units, visits = 3, rng.randint(60, 80)
            performance.append(
                stamped(
                    performance_id=f"DP_{pid}_{day:%Y%m%d}",
                    product_id=pid,
                    date=str(day),
                    units_sold=units,
                    page_visits=visits,
                    purchases=units if visits is not None else None,
                    measurement_status="traffic_tracking_unavailable"
                    if visits is None
                    else "complete",
                )
            )

    return {
        "categories": categories,
        "warehouses": warehouses,
        "products": products,
        "inventory_batches": batches,
        "replenishments": replenishments,
        "daily_performance": performance,
    }


def query_metrics(data):
    metrics = {}
    for product in data["products"]:
        pid = product["product_id"]
        rows = [r for r in data["daily_performance"] if r["product_id"] == pid]
        recent = [
            r for r in rows if str(AS_OF - timedelta(days=7)) <= r["date"] < str(AS_OF)
        ]
        previous = [
            r
            for r in rows
            if str(AS_OF - timedelta(days=14))
            <= r["date"]
            < str(AS_OF - timedelta(days=7))
        ]
        sold = sum(r["units_sold"] for r in recent)
        prior = sum(r["units_sold"] for r in previous)
        traffic_known = all(
            r["page_visits"] is not None and r["purchases"] is not None for r in recent
        )
        visits = sum(r["page_visits"] for r in recent) if traffic_known else None
        purchases = sum(r["purchases"] for r in recent) if traffic_known else None
        stock = sum(
            b["available_quantity"]
            for b in data["inventory_batches"]
            if b["product_id"] == pid
        )
        metrics[pid] = {
            "last_7d_units_sold": sold,
            "previous_7d_units_sold": prior,
            "average_daily_units_sold": round(sold / 7, 4),
            "available_quantity": stock,
            "stock_days_of_cover": round(stock / (sold / 7), 4) if sold else None,
            "last_7d_page_visits": visits,
            "last_7d_purchases": purchases,
            "conversion_pct": round(100 * purchases / visits, 4) if visits else None,
            "sales_growth_pct": round(100 * (sold - prior) / prior, 4)
            if prior
            else None,
        }
    return metrics


def expected_results(data):
    metrics = query_metrics(data)
    # Independent fixture definitions; do not import graph query code here.
    t = {
        "expiring_within_days": 14,
        "high_inventory_min_units": 100,
        "slow_sales_max_units_per_day": 4,
        "low_traffic_max_visits_per_day": 30,
        "healthy_conversion_min_pct": 5,
        "healthy_conversion_min_visits_in_window": 100,
        "healthy_conversion_min_purchases_in_window": 5,
    }
    ranked = sorted(
        metrics, key=lambda pid: (-metrics[pid]["last_7d_units_sold"], pid)
    )[:3]
    expiring = [
        b["batch_id"]
        for b in data["inventory_batches"]
        if b["expiry_date"] is not None
        and str(AS_OF)
        <= b["expiry_date"]
        <= str(AS_OF + timedelta(days=t["expiring_within_days"]))
    ]
    return stamped(
        as_of_date=str(AS_OF),
        window_start=str(AS_OF - timedelta(days=7)),
        window_end=str(AS_OF - timedelta(days=1)),
        metrics_by_product=metrics,
        query_answers={
            "top_three_by_units_sold_last_7_days": [
                {"product_id": pid, "units_sold": metrics[pid]["last_7d_units_sold"]}
                for pid in ranked
            ],
            "batches_expiring_within_14_days": expiring,
            "high_inventory_and_slow_sales": [
                pid
                for pid, m in metrics.items()
                if m["available_quantity"] >= t["high_inventory_min_units"]
                and m["average_daily_units_sold"] <= t["slow_sales_max_units_per_day"]
            ],
            "low_traffic_and_healthy_conversion": [
                pid
                for pid, m in metrics.items()
                if m["last_7d_page_visits"] is not None
                and m["last_7d_page_visits"]
                >= t["healthy_conversion_min_visits_in_window"]
                and m["last_7d_page_visits"] / 7 <= t["low_traffic_max_visits_per_day"]
                and m["last_7d_purchases"]
                >= t["healthy_conversion_min_purchases_in_window"]
                and m["conversion_pct"] >= t["healthy_conversion_min_pct"]
            ],
        },
        warning="Evaluation fixture only. Do not supply expected answers to graph ingestion or query calculations.",
    )


def validate(data, expected):
    """Fail before writing if fixture counts, references or values break."""
    products = {p["product_id"]: p for p in data["products"]}
    categories = {c["category_id"] for c in data["categories"]}
    warehouses = {w["warehouse_id"] for w in data["warehouses"]}
    assert len(products) == 12 and len(data["daily_performance"]) == 360
    assert all(
        p["category_id"] in categories and p["price"] > p["cost"] > 0
        for p in products.values()
    )
    for table, key in [
        ("inventory_batches", "batch_id"),
        ("daily_performance", "performance_id"),
        ("replenishments", "replenishment_id"),
    ]:
        assert len({r[key] for r in data[table]}) == len(data[table])
        assert all(
            r["product_id"] in products and r["is_synthetic"] for r in data[table]
        )
    for batch in data["inventory_batches"]:
        assert batch["warehouse_id"] in warehouses and batch["available_quantity"] >= 0
        assert (batch["expiry_date"] is not None) == (
            products[batch["product_id"]]["category_id"] == "BAT"
        )
        assert batch["snapshot_date"] == str(AS_OF)
    for arrival in data["replenishments"]:
        assert arrival["warehouse_id"] in warehouses and arrival[
            "expected_arrival_date"
        ] > str(AS_OF)
    for pid in products:
        rows = [r for r in data["daily_performance"] if r["product_id"] == pid]
        assert {r["date"] for r in rows} == {
            str(AS_OF - timedelta(days=d)) for d in range(1, 31)
        }
        for row in rows:
            assert row["units_sold"] >= 0
            if pid == "A04":
                assert row["page_visits"] is None and row["purchases"] is None
            else:
                assert 0 <= row["purchases"] <= row["page_visits"]
                assert row["units_sold"] >= row["purchases"]
    assert expected["query_answers"]["batches_expiring_within_14_days"] == [
        "IB01",
        "IB05",
    ]
    assert expected["query_answers"]["low_traffic_and_healthy_conversion"] == ["A01"]
    assert expected["query_answers"]["top_three_by_units_sold_last_7_days"] == [
        {"product_id": "F01", "units_sold": 70},
        {"product_id": "B03", "units_sold": 49},
        {"product_id": "B02", "units_sold": 35},
    ]
    assert expected["metrics_by_product"]["A04"]["conversion_pct"] is None


def write_json(path, value):
    path.write_text(
        json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    data = build_data()
    expected = expected_results(data)
    validate(data, expected)
    OUTPUT.mkdir(exist_ok=True)
    csv_tables = [
        "categories",
        "warehouses",
        "products",
        "inventory_batches",
        "replenishments",
        "daily_performance",
    ]
    for name in csv_tables:
        rows = data[name]
        with (OUTPUT / f"{name}.csv").open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    evaluation = ROOT / "evaluation"
    evaluation.mkdir(exist_ok=True)
    write_json(evaluation / "expected_results.json", expected)
    print(
        "Validated and generated: six CSVs with 12 products, 16 batches and 360 daily rows."
    )
    print(json.dumps(expected["query_answers"], indent=2))


if __name__ == "__main__":
    main()
