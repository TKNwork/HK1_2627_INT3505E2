import argparse
import random
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError
from urllib.request import ProxyHandler, build_opener


BASE_URL = "http://127.0.0.1:8003"
# Each phase has a duration, request rate, slow-order share, and unavailable-order share.
PHASES = (
    (20, 4, 0.02, 0.02),
    (45, 10, 0.48, 0.14),
    (30, 7, 0.06, 0.07),
    (25, 5, 0.02, 0.02),
)


def request_order(order_id):
    opener = build_opener(ProxyHandler({}))
    try:
        with opener.open(f"{BASE_URL}/api/orders/{order_id}", timeout=3) as response:
            return response.status
    except HTTPError as error:
        with error:
            return error.code


def generate(duration):
    randomizer = random.Random(3505)
    stop_at = time.monotonic() + duration
    counts = Counter()
    with ThreadPoolExecutor(max_workers=8) as pool:
        while time.monotonic() < stop_at:
            for seconds, rate, slow, unavailable in PHASES:
                phase_end = min(time.monotonic() + seconds, stop_at)
                pending = []
                next_request = time.monotonic()
                while next_request < phase_end:
                    time.sleep(max(0, next_request - time.monotonic()))
                    order = randomizer.choices((1, 2, 3), (1 - slow - unavailable, slow, unavailable))[0]
                    pending.append(pool.submit(request_order, order))
                    next_request += 1 / rate
                counts.update(task.result() for task in pending)
                if time.monotonic() >= stop_at:
                    break
    print(f"Sent {sum(counts.values())} requests: {dict(sorted(counts.items()))}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Generate demo traffic for the local Flask API")
    parser.add_argument("--seconds", type=int, default=120)
    args = parser.parse_args()
    if not 1 <= args.seconds <= 3600:
        parser.error("--seconds must be between 1 and 3600")
    generate(args.seconds)
