"""Validate six CSV sources and construct a NetworkX directed property graph."""

import argparse
import csv
import hashlib
import math
from datetime import date, timedelta
from pathlib import Path

import networkx as nx

from retail_agent.common import ROOT, require
from retail_agent.graph.storage import save_graph


COMMON = {"is_synthetic": "bool", "source_id": "str"}
# file -> (node type, primary key, column types). '?' means a nullable value.
SCHEMA = {
    "categories.csv": (
        "Category",
        "category_id",
        {"category_id": "str", "name": "str", **COMMON},
    ),
    "warehouses.csv": (
        "Warehouse",
        "warehouse_id",
        {"warehouse_id": "str", "name": "str", "location": "str", **COMMON},
    ),
    "products.csv": (
        "Product",
        "product_id",
        {
            "product_id": "str",
            "name": "str",
            "category_id": "str",
            "brand": "str",
            "price": "float",
            "cost": "float",
            "currency": "str",
            "snapshot_date": "date",
            **COMMON,
        },
    ),
    "inventory_batches.csv": (
        "InventoryBatch",
        "batch_id",
        {
            "batch_id": "str",
            "product_id": "str",
            "warehouse_id": "str",
            "available_quantity": "int",
            "expiry_date": "date?",
            "snapshot_date": "date",
            **COMMON,
        },
    ),
    "daily_performance.csv": (
        "DailyPerformance",
        "performance_id",
        {
            "performance_id": "str",
            "product_id": "str",
            "date": "date",
            "units_sold": "int",
            "page_visits": "int?",
            "purchases": "int?",
            "measurement_status": "str",
            **COMMON,
        },
    ),
    "replenishments.csv": (
        "Replenishment",
        "replenishment_id",
        {
            "replenishment_id": "str",
            "product_id": "str",
            "warehouse_id": "str",
            "expected_quantity": "int",
            "expected_arrival_date": "date",
            "status": "str",
            "snapshot_date": "date",
            **COMMON,
        },
    ),
}
# Source node type -> (foreign-key column, relationship, target node type).
RELATIONSHIPS = {
    "Product": [("category_id", "BELONGS_TO", "Category")],
    "InventoryBatch": [
        ("product_id", "CONTAINS", "Product"),
        ("warehouse_id", "STORED_AT", "Warehouse"),
    ],
    "DailyPerformance": [("product_id", "MEASURES", "Product")],
    "Replenishment": [
        ("product_id", "SUPPLIES", "Product"),
        ("warehouse_id", "DESTINED_FOR", "Warehouse"),
    ],
}


def parse_value(raw, kind):
    if raw is None or not raw.strip():
        if kind.endswith("?"):
            return None
        raise ValueError("required value is missing")
    value = raw.strip()
    kind = kind.rstrip("?")
    if kind == "date":
        parsed = date.fromisoformat(value)
        require(parsed.isoformat() == value, "expected ISO date YYYY-MM-DD")
    elif kind == "int":
        return int(value)
    elif kind == "float":
        number = float(value)
        require(math.isfinite(number), "number must be finite")
        return number
    elif kind == "bool":
        require(value.lower() in {"true", "false"}, "expected True or False")
        return value.lower() == "true"
    return value


def read_sources(data_dir):
    graph, sources = nx.DiGraph(), []
    for filename, (label, key, columns) in SCHEMA.items():
        path = data_dir / filename
        count = 0
        with path.open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            headers = reader.fieldnames or []
            require(
                len(headers) == len(set(headers)) and set(headers) == set(columns),
                f"{filename}: headers must match {list(columns)}",
            )
            for row in reader:
                location = f"{filename}:{reader.line_num}"
                require(None not in row, f"{location}: extra CSV values")
                properties = {}
                for column, kind in columns.items():
                    try:
                        properties[column] = parse_value(row[column], kind)
                    except (ValueError, TypeError) as error:
                        raise ValueError(f"{location}: {column}: {error}") from error
                node_id = f"{label}:{properties[key]}"
                require(node_id not in graph, f"{location}: duplicate ID {node_id}")
                graph.add_node(
                    node_id,
                    type=label,
                    properties=properties,
                    provenance={
                        "source_file": filename,
                        "source_row": reader.line_num,
                        "source_record_id": properties[key],
                        "source_id": properties["source_id"],
                    },
                )
                count += 1
        require(count > 0, f"{filename}: table is empty")
        sources.append(
            {
                "file": filename,
                "row_count": count,
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            }
        )
    return graph, sources


def validate_nodes(nodes):
    """Enforce this POC's single-snapshot, complete daily-series contract."""
    snapshots = {
        n["properties"]["snapshot_date"]
        for n in nodes.values()
        if "snapshot_date" in n["properties"]
    }
    require(
        len(snapshots) == 1,
        "snapshot_date must agree across products, batches and replenishments",
    )
    as_of = date.fromisoformat(next(iter(snapshots)))
    daily_keys, days_by_product, missing_traffic = set(), {}, {}
    all_days = set()
    for node_id, node in nodes.items():
        p, label = node["properties"], node["type"]
        provenance = node["provenance"]
        location = f"{provenance['source_file']}:{provenance['source_row']} ({node_id})"
        for field in (
            "price",
            "cost",
            "available_quantity",
            "expected_quantity",
            "units_sold",
            "page_visits",
            "purchases",
        ):
            if p.get(field) is not None:
                require(p[field] >= 0, f"{location}: {field} must be nonnegative")
        if label == "Product":
            require(p["price"] > 0, f"{location}: price must be positive")
        if label == "InventoryBatch":
            product = nodes[f"Product:{p['product_id']}"]["properties"]
            if product["category_id"] == "BAT":
                require(
                    p["expiry_date"] is not None,
                    f"{location}: battery batch expiry_date is required",
                )
        if label == "DailyPerformance":
            observed = date.fromisoformat(p["date"])
            require(
                observed < as_of, f"{location}: performance must precede snapshot_date"
            )
            key = (p["product_id"], p["date"])
            require(key not in daily_keys, f"{location}: duplicate product/date {key}")
            daily_keys.add(key)
            days_by_product.setdefault(p["product_id"], set()).add(observed)
            all_days.add(observed)
            known = p["page_visits"] is not None and p["purchases"] is not None
            if known:
                require(
                    p["measurement_status"] == "complete",
                    f"{location}: inconsistent measurement_status",
                )
                require(
                    p["purchases"] <= p["page_visits"],
                    f"{location}: purchases exceed page_visits",
                )
                require(
                    p["purchases"] <= p["units_sold"],
                    f"{location}: purchases exceed units_sold",
                )
            else:
                require(
                    p["page_visits"] is None
                    and p["purchases"] is None
                    and p["measurement_status"] == "traffic_tracking_unavailable",
                    f"{location}: missing traffic requires both values null and an outage status",
                )
                missing_traffic[p["product_id"]] = (
                    missing_traffic.get(p["product_id"], 0) + 1
                )
        if label == "Replenishment":
            require(
                p["status"] in {"confirmed", "delayed"},
                f"{location}: unknown delivery status",
            )
            require(
                date.fromisoformat(p["expected_arrival_date"]) >= as_of,
                f"{location}: pending delivery arrival precedes snapshot_date",
            )
    start, end = min(all_days), as_of - timedelta(days=1)
    expected_days = {start + timedelta(days=i) for i in range((end - start).days + 1)}
    for node in nodes.values():
        if node["type"] == "Product":
            pid = node["properties"]["product_id"]
            require(
                days_by_product.get(pid, set()) == expected_days,
                f"Product:{pid}: missing daily records within {start} through {end}",
            )
    warnings = [
        {
            "product_id": pid,
            "missing_traffic_days": count,
            "handling": "Preserved as null; exclude incomplete windows from traffic/conversion query.",
        }
        for pid, count in sorted(missing_traffic.items())
    ]
    return as_of, start, end, warnings


def build_graph(data_dir=ROOT / "data"):
    graph, sources = read_sources(Path(data_dir))
    # Rebuild from stable IDs on each run. This makes repeated imports idempotent.
    for node_id, node in graph.nodes(data=True):
        for field, relationship, target_type in RELATIONSHIPS.get(node["type"], []):
            target = f"{target_type}:{node['properties'][field]}"
            provenance = node["provenance"]
            # NetworkX auto-creates unknown endpoints, so validate before add_edge.
            require(
                target in graph,
                f"{provenance['source_file']}:{provenance['source_row']}: unknown reference {target}",
            )
            require(
                not graph.has_edge(node_id, target),
                f"Multiple relationships between {node_id} and {target} require a MultiDiGraph",
            )
            graph.add_edge(
                node_id, target, type=relationship, provenance=dict(provenance)
            )
    as_of, start, end, warnings = validate_nodes(graph.nodes)
    graph.graph.update(
        schema_version=2,
        implementation="networkx.DiGraph",
        networkx_version=nx.__version__,
        as_of_date=str(as_of),
        performance_start=str(start),
        performance_end=str(end),
        node_count=graph.number_of_nodes(),
        edge_count=graph.number_of_edges(),
        sources=sources,
        warnings=warnings,
    )
    return graph


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data")
    parser.add_argument(
        "--output", type=Path, default=ROOT / "artifacts" / "knowledge_graph.json"
    )
    args = parser.parse_args()
    try:
        graph = build_graph(args.data_dir)
        save_graph(args.output, graph)
    except (ValueError, OSError) as error:
        parser.exit(1, f"Graph build failed: {error}\n")
    meta = graph.graph
    print(
        f"Saved {meta['node_count']} nodes and {meta['edge_count']} relationships to {args.output}"
    )
    print(f"Reference date: {meta['as_of_date']}")
    for warning in meta["warnings"]:
        print(
            f"Warning: {warning['product_id']} has {warning['missing_traffic_days']} days with unknown traffic."
        )


if __name__ == "__main__":
    main()
