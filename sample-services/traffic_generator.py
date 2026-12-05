"""Lightweight traffic simulator sending periodic orders into order-service."""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import random

import httpx

from common.observability import get_service_logger

CUSTOMERS = ("ada@acme.io", "grace@acme.io", "linus@acme.io", "margaret@acme.io")
ITEMS = ("cloud-plan-pro", "telemetry-addon", "storage-pack", "enterprise-seat")


async def send_order(client: httpx.AsyncClient, logger: logging.Logger) -> int:
    payload = {
        "customer_email": random.choice(CUSTOMERS),
        "amount": round(random.uniform(19.0, 499.0), 2),
        "item": random.choice(ITEMS),
    }
    try:
        resp = await client.post("/orders", json=payload)
        logger.info(
            "simulated order request",
            extra={
                "extra_fields": {
                    "status_code": resp.status_code,
                    "trace_id": resp.headers.get("X-Trace-Id"),
                }
            },
        )
        return resp.status_code
    except httpx.HTTPError as exc:
        logger.error("traffic request failed: %s", exc)
        return 0


async def run_loop(base_url: str, interval_seconds: float, count: int | None) -> None:
    logger = get_service_logger("traffic-generator")
    sent = 0
    async with httpx.AsyncClient(base_url=base_url.rstrip("/"), timeout=5.0) as client:
        while count is None or sent < count:
            await send_order(client, logger)
            sent += 1
            if count is None or sent < count:
                await asyncio.sleep(interval_seconds)


def main() -> None:
    parser = argparse.ArgumentParser(description="NexusOps sample traffic generator")
    parser.add_argument(
        "--url",
        default=os.getenv("ORDER_SERVICE_URL", "http://localhost:8002"),
        help="Base URL of order-service",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=float(os.getenv("TRAFFIC_INTERVAL_SECONDS", "2.0")),
        help="Seconds between simulated order requests",
    )
    parser.add_argument(
        "--count",
        type=int,
        default=None,
        help="Stop after N requests (default: run indefinitely)",
    )
    args = parser.parse_args()
    asyncio.run(run_loop(args.url, args.interval, args.count))


if __name__ == "__main__":
    main()
