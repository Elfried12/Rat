import asyncio
import logging

from client.core.client import PRASClient

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)


async def main():

    client = PRASClient()

    try:
        await client.connect()

    finally:
        await client.stop()


if __name__ == "__main__":
    try:
        asyncio.run(main())

    except KeyboardInterrupt:
        print("\n[!] Client stopped.")
