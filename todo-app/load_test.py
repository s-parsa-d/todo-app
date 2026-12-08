#!/usr/bin/env python3
"""Configurable HTTP load generator for testing Kubernetes HPA scaling."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
import math
import threading
import time
import urllib.error
import urllib.request


def parse_args() -> argparse.Namespace:
    """Parse CLI parameters for the load test."""
    parser = argparse.ArgumentParser(
        description="Send concurrent HTTP requests to test Kubernetes HPA scaling."
    )
    parser.add_argument(
        "--url",
        default="http://10.10.10.31:30080/stress",
        help="Target URL (default: http://10.10.10.31:30080/stress)",
    )
    parser.add_argument(
        "-c",
        "--concurrency",
        type=int,
        default=8,
        help="Number of concurrent worker threads (default: 8)",
    )
    parser.add_argument(
        "-d",
        "--duration",
        type=float,
        default=60.0,
        help="Test duration in seconds when --requests is not set (default: 60)",
    )
    parser.add_argument(
        "-n",
        "--requests",
        type=int,
        default=0,
        help="Total number of requests to send; 0 means run for --duration (default: 0)",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=10.0,
        help="Per-request HTTP timeout in seconds (default: 10)",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=5.0,
        help="Progress report interval in seconds; 0 disables periodic output (default: 5)",
    )
    args = parser.parse_args()
    if args.concurrency < 1:
        parser.error("--concurrency must be >= 1")
    if args.requests < 0:
        parser.error("--requests must be >= 0")
    if args.requests == 0 and args.duration <= 0:
        parser.error("--duration must be > 0 when --requests is 0")
    return args


def send_one(url: str, timeout: float) -> tuple[bool, float, str]:
    """Perform a single HTTP GET request and return (ok, latency_sec, label)."""
    start = time.monotonic()
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", errors="replace").strip()
            latency = time.monotonic() - start
            ok = 200 <= resp.status < 400
            label = body.removeprefix("ok from ") if body.startswith("ok from ") else f"http-{resp.status}"
            return ok, latency, label
    except urllib.error.HTTPError as exc:
        return False, time.monotonic() - start, f"http-{exc.code}"
    except Exception as exc:
        return False, time.monotonic() - start, type(exc).__name__


def percentile(sorted_values: list[float], pct: float) -> float:
    """Return the given percentile (0-100) from a sorted non-empty list."""
    idx = min(len(sorted_values) - 1, max(0, math.ceil((pct / 100.0) * len(sorted_values)) - 1))
    return sorted_values[idx]


def run_load(args: argparse.Namespace) -> None:
    """Run concurrent HTTP requests until target duration or request count is reached."""
    stop_event = threading.Event()
    lock = threading.Lock()
    latencies: list[float] = []
    pods = Counter()
    errors = Counter()
    ok_count = 0
    err_count = 0
    remaining = args.requests

    start_time = time.monotonic()
    deadline = start_time + args.duration if args.requests == 0 else None

    def next_allowed() -> bool:
        nonlocal remaining
        if stop_event.is_set():
            return False
        if deadline is not None:
            return time.monotonic() < deadline
        with lock:
            if remaining <= 0:
                return False
            remaining -= 1
            return True

    def worker() -> None:
        nonlocal ok_count, err_count
        while next_allowed():
            ok, latency, label = send_one(args.url, args.timeout)
            with lock:
                latencies.append(latency)
                if ok:
                    ok_count += 1
                    pods[label] += 1
                else:
                    err_count += 1
                    errors[label] += 1

    def reporter() -> None:
        while not stop_event.wait(args.interval):
            with lock:
                elapsed = time.monotonic() - start_time
                total = ok_count + err_count
                rps = total / elapsed if elapsed > 0 else 0.0
                pod_summary = ", ".join(f"{name}:{cnt}" for name, cnt in sorted(pods.items())) or "-"
                print(
                    f"[{elapsed:6.1f}s] total={total} ok={ok_count} err={err_count} "
                    f"rps={rps:.1f} pods=[{pod_summary}]",
                    flush=True,
                )

    mode = f"{args.requests} requests" if args.requests > 0 else f"{args.duration:.0f}s"
    print(f"Starting load test: url={args.url} concurrency={args.concurrency} target={mode}")

    report_thread = None
    if args.interval > 0:
        report_thread = threading.Thread(target=reporter, daemon=True)
        report_thread.start()

    pool = ThreadPoolExecutor(max_workers=args.concurrency)
    try:
        futures = [pool.submit(worker) for _ in range(args.concurrency)]
        for fut in as_completed(futures):
            fut.result()
    except KeyboardInterrupt:
        print("\nInterrupted, stopping workers...")
        stop_event.set()
    finally:
        stop_event.set()
        pool.shutdown(wait=True)
        if report_thread is not None:
            report_thread.join(timeout=1.0)

    elapsed = max(time.monotonic() - start_time, 1e-6)
    total = ok_count + err_count
    print("\n--- Summary ---")
    print(f"Elapsed:     {elapsed:.2f}s")
    print(f"Requests:    {total} (ok={ok_count}, err={err_count})")
    print(f"Throughput:  {total / elapsed:.2f} req/s")

    if latencies:
        lat_ms = sorted(x * 1000.0 for x in latencies)
        print(
            f"Latency(ms): min={lat_ms[0]:.1f} avg={sum(lat_ms)/len(lat_ms):.1f} "
            f"p95={percentile(lat_ms, 95):.1f} max={lat_ms[-1]:.1f}"
        )

    if pods:
        print("Pod distribution:")
        for name, cnt in sorted(pods.items()):
            print(f"  {name}: {cnt}")

    if errors:
        print("Errors:")
        for name, cnt in sorted(errors.items()):
            print(f"  {name}: {cnt}")


if __name__ == "__main__":
    run_load(parse_args())
