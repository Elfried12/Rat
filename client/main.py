import asyncio

from client.core.client import PRASClient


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
