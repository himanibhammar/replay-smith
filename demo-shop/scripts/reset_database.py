"""CLI utility to reset and seed the DemoShop reference database safely."""

import argparse
import asyncio
import os
import sys

# Ensure demo_shop source is accessible
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

from demo_shop.config import get_settings
from demo_shop.seed import reset_and_seed_database


def is_safe_to_reset(db_url: str) -> bool:
    """Validate that the target database URL is safe for reset."""
    safe_substrings = [
        "demo_shop",
        "test",
        "dev",
        "localhost",
        "127.0.0.1",
        "sqlite",
    ]
    lower_url = db_url.lower()
    return any(safe in lower_url for safe in safe_substrings)


async def main() -> None:
    parser = argparse.ArgumentParser(description="Reset and seed DemoShop reference database.")
    parser.add_argument(
        "--yes", "-y",
        action="store_true",
        help="Bypass interactive confirmation prompt.",
    )
    args = parser.parse_args()

    settings = get_settings()
    db_url = settings.database_url

    print("==================================================")
    print("ReplaySmith DemoShop Database Reset Utility")
    print(f"Target Database URL: {db_url}")
    print("==================================================")

    if not is_safe_to_reset(db_url):
        print("ERROR: Target database URL does not appear to be a local demo or test database.")
        print("Refusing to execute destructive reset on an unrecognized database.")
        sys.exit(1)

    if not args.yes:
        confirm = input("Are you sure you want to drop and re-seed all tables? [y/N]: ").strip().lower()
        if confirm != "y":
            print("Aborted.")
            sys.exit(0)

    print("Dropping existing schema, recreating tables, and inserting deterministic fixtures...")
    counts = await reset_and_seed_database(db_url)
    print("Database reset and seeded successfully!")
    print(f"Summary: {counts['users']} users, {counts['products']} products, {counts['coupons']} coupons.")


if __name__ == "__main__":
    asyncio.run(main())
