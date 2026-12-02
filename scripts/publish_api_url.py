"""Publish the API's public address for the web on Render, read by /api/runtime-config.

A quick tunnel gets a new trycloudflare.com address on every start, and the web's
NEXT_PUBLIC_* values are fixed at build time. This writes {"api_url": ...} to
``runtime/api.json`` in the S3 bucket (public-read, never cached), so the web picks up the new
address within ``CONFIG_TTL`` of its route without a rebuild. Set API_URL_SOURCE on Render to
the URL this prints, once.

  python scripts/publish_api_url.py                    # wait for the local quick tunnel
  python scripts/publish_api_url.py --url https://api.example.com

Reads S3_ENDPOINT_URL, S3_REGION, S3_BUCKET, S3_ACCESS_KEY, S3_SECRET_KEY from .env.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services" / "api" / "src"))

from visualseek_api.application.s3_storage import S3ImageStorage  # noqa: E402

KEY = "runtime/api.json"
NO_CACHE = "no-store, max-age=0"


def load_env(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        key, sep, value = line.partition("=")
        if sep and key.strip() and not key.startswith("#"):
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def tunnel_url(metrics: str, deadline: float) -> str:
    """The quick tunnel's https address, from cloudflared's metrics server."""
    while True:
        try:
            hostname = httpx.get(f"http://{metrics}/quicktunnel", timeout=3).json()["hostname"]
            if hostname:
                return f"https://{hostname}"
        except (httpx.HTTPError, ValueError, KeyError):
            pass
        if time.monotonic() > deadline:
            raise SystemExit(f"No quick tunnel address at http://{metrics}/quicktunnel.")
        time.sleep(2)


def wait_healthy(url: str, deadline: float) -> None:
    """A new trycloudflare.com name takes a few seconds to resolve."""
    while True:
        try:
            if httpx.get(f"{url}/api/v1/health", timeout=10).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        if time.monotonic() > deadline:
            raise SystemExit(f"{url}/api/v1/health did not answer 200; nothing published.")
        time.sleep(3)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--url", help="the API's public address (default: the quick tunnel's)")
    parser.add_argument("--metrics", default="127.0.0.1:20241", help="cloudflared --metrics")
    parser.add_argument("--wait", type=float, default=120, help="seconds to wait for the tunnel")
    args = parser.parse_args()
    load_env(ROOT / ".env")

    deadline = time.monotonic() + args.wait
    url = (args.url or tunnel_url(args.metrics, deadline)).rstrip("/")
    if not url.startswith("https://"):
        raise SystemExit("The API address must be https://.")
    wait_healthy(url, deadline)

    endpoint, bucket = os.environ.get("S3_ENDPOINT_URL", ""), os.environ.get("S3_BUCKET", "")
    access, secret = os.environ.get("S3_ACCESS_KEY", ""), os.environ.get("S3_SECRET_KEY", "")
    if not (endpoint and bucket and access and secret):
        raise SystemExit("S3_ENDPOINT_URL, S3_BUCKET, S3_ACCESS_KEY and S3_SECRET_KEY are needed.")
    s3 = S3ImageStorage(
        endpoint_url=endpoint,
        region=os.environ.get("S3_REGION", "hn"),
        bucket=bucket,
        access_key=access,
        secret_key=secret,
    )
    body = json.dumps(
        {"api_url": url, "updated_at": datetime.now(UTC).isoformat(timespec="seconds")}
    ).encode("utf-8")
    s3.put_bytes(
        KEY, body, content_type="application/json", public_read=True, cache_control=NO_CACHE
    )
    public = os.environ.get("S3_PUBLIC_URL", "").rstrip("/")
    source = f"{public}/{KEY}" if public else f"{endpoint.rstrip('/')}/{bucket}/{KEY}"
    check = httpx.get(source, timeout=10)
    if check.status_code != 200 or check.json().get("api_url") != url:
        raise SystemExit(f"Uploaded, but {source} answered {check.status_code} without a key.")
    print(f"Published {url}")
    print(f"API_URL_SOURCE on Render: {source}")


if __name__ == "__main__":
    main()
