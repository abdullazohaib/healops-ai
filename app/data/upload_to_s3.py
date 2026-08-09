"""
Upload the prepared dataset to S3 for scalable storage / later ingestion.

Requires AWS credentials to be configured (env vars, ~/.aws/credentials, or IAM role).

Usage:
    python app/data/upload_to_s3.py --bucket my-incident-logs-bucket --prefix raw/
"""

import argparse
from pathlib import Path

import boto3

DATA_DIR = Path(__file__).parent


def upload(bucket: str, prefix: str):
    s3 = boto3.client("s3")
    files = ["logs.json", "logs.csv"]

    for fname in files:
        local_path = DATA_DIR / fname
        if not local_path.exists():
            print(f"Skipping {fname} (not found — run prepare_dataset.py first)")
            continue
        key = f"{prefix.rstrip('/')}/{fname}"
        s3.upload_file(str(local_path), bucket, key)
        print(f"Uploaded s3://{bucket}/{key}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--bucket", required=True)
    parser.add_argument("--prefix", default="raw/logs")
    args = parser.parse_args()

    upload(args.bucket, args.prefix)
