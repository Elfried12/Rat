import asyncio

from client.core.client import PRASClient
from client.services.logger import logger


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
        logger.info("PRAS client stopped (interrupted).")
