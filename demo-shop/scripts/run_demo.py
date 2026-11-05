"""Development runner script for DemoShop with auto-seed and bug-mode controls."""

import argparse
import asyncio
import os
import sys
import uvicorn

# Ensure demo_shop source is accessible
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

from demo_shop.seed import reset_and_seed_database


def main() -> None:
    parser = argparse.ArgumentParser(description="Run DemoShop reference e-commerce server.")
    parser.add_argument("--host", default="0.0.0.0", help="Bind host address.")
    parser.add_argument("--port", type=int, default=8000, help="Bind port number.")
    parser.add_argument("--bug-mode", action="store_true", help="Enable deliberate BUG-001 coupon calculation defect.")
    parser.add_argument("--seed", action="store_true", help="Reset and seed database prior to starting server.")
    parser.add_argument("--reload", action="store_true", help="Enable auto-reload on code change.")
    args = parser.parse_args()

    if args.bug_mode:
        os.environ["BUG_MODE"] = "true"
        print("[!] BUG_MODE ENABLED: Running buggy benchmark variant (BUG-001 active).")
    else:
        os.environ["BUG_MODE"] = "false"
        print("[*] BUG_MODE DISABLED: Running clean, verified application variant.")

    if args.seed:
        print("[*] Seeding database prior to startup...")
        asyncio.run(reset_and_seed_database())

    print(f"[*] Starting DemoShop server on http://{args.host}:{args.port}")
    uvicorn.run("demo_shop.main:app", host=args.host, port=args.port, reload=args.reload)


if __name__ == "__main__":
    main()
