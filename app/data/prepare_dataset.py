"""
Dataset & Data Prep
--------------------
Option A: Use a real Loghub dataset (e.g. HDFS, Hadoop, OpenStack logs).
          Download from: https://github.com/logpai/loghub
Option B: Use this script to generate a synthetic-but-realistic log dataset
          so you can develop/test the pipeline without downloading anything.

Output: app/data/logs.json  (list of structured log records)
        app/data/logs.csv   (flat CSV version)

Usage:
    python app/data/prepare_dataset.py --mode synthetic --rows 2000
    python app/data/prepare_dataset.py --mode loghub --input raw_HDFS.log
"""

import argparse
import csv
import json
import random
from datetime import datetime, timedelta
from pathlib import Path

DATA_DIR = Path(__file__).parent
SERVICES = ["checkout-service", "payment-service", "auth-service", "inventory-service", "notification-service"]
LEVELS = ["INFO", "WARN", "ERROR", "CRITICAL"]

NORMAL_MESSAGES = [
    "Request processed successfully",
    "Health check passed",
    "Cache hit for key {key}",
    "User {user} authenticated",
    "Order {order} confirmed",
]

ANOMALY_MESSAGES = [
    "Connection timeout to database after 30000ms",
    "OutOfMemoryError: Java heap space",
    "Pod restarted due to CrashLoopBackOff",
    "503 Service Unavailable from upstream {service}",
    "Disk usage at 95% on node {node}",
    "Deadlock detected in transaction {txn}",
    "Failed to acquire connection from pool: pool exhausted",
    "NullPointerException at OrderProcessor.process()",
]


def generate_synthetic(rows: int, anomaly_ratio: float = 0.08):
    logs = []
    start = datetime.utcnow() - timedelta(hours=6)

    for i in range(rows):
        ts = start + timedelta(seconds=i * random.randint(1, 5))
        service = random.choice(SERVICES)
        is_anomaly = random.random() < anomaly_ratio

        if is_anomaly:
            level = random.choice(["ERROR", "CRITICAL"])
            msg_template = random.choice(ANOMALY_MESSAGES)
            message = msg_template.format(
                service=random.choice(SERVICES),
                node=f"node-{random.randint(1,5)}",
                txn=f"txn-{random.randint(1000,9999)}",
            )
        else:
            level = random.choices(LEVELS, weights=[80, 15, 4, 1])[0]
            msg_template = random.choice(NORMAL_MESSAGES)
            message = msg_template.format(
                key=f"k{random.randint(1,100)}",
                user=f"user{random.randint(1,50)}",
                order=f"ord-{random.randint(1000,9999)}",
            )

        logs.append({
            "timestamp": ts.isoformat() + "Z",
            "service": service,
            "level": level,
            "message": message,
            "is_anomaly_label": is_anomaly,  # ground truth, useful for eval only
        })

    return logs


def parse_loghub_line(line: str, idx: int):
    """Very simple generic parser fallback for raw Loghub-style lines.
    Adjust regex/splitting per the specific Loghub dataset you pick
    (HDFS, Hadoop, OpenStack, etc. all have slightly different formats).
    """
    level = "ERROR" if any(k in line for k in ["ERROR", "FATAL", "Exception"]) else \
            "WARN" if "WARN" in line else "INFO"
    return {
        "timestamp": datetime.utcnow().isoformat() + "Z",
        "service": "loghub-import",
        "level": level,
        "message": line.strip()[:500],
        "is_anomaly_label": level in ("ERROR", "CRITICAL"),
    }


def save(logs):
    json_path = DATA_DIR / "logs.json"
    csv_path = DATA_DIR / "logs.csv"

    with open(json_path, "w") as f:
        json.dump(logs, f, indent=2)

    with open(csv_path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=logs[0].keys())
        writer.writeheader()
        writer.writerows(logs)

    print(f"Saved {len(logs)} log records to:\n  {json_path}\n  {csv_path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["synthetic", "loghub"], default="synthetic")
    parser.add_argument("--rows", type=int, default=2000)
    parser.add_argument("--input", type=str, help="Path to raw loghub .log file (mode=loghub)")
    args = parser.parse_args()

    if args.mode == "synthetic":
        logs = generate_synthetic(args.rows)
    else:
        if not args.input:
            raise SystemExit("--input is required for mode=loghub")
        with open(args.input) as f:
            lines = f.readlines()
        logs = [parse_loghub_line(line, i) for i, line in enumerate(lines)]

    save(logs)
