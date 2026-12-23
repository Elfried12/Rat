import asyncio
import ssl

from client.config.settings import (
    CERTIFICATE_FILE,
    SERVER_HOST,
    SERVER_PORT,
)


def create_tls_context():
    if not CERTIFICATE_FILE.exists():
        raise FileNotFoundError("Server certificate not found.")

    context = ssl.create_default_context(
        ssl.Purpose.SERVER_AUTH,
        cafile=str(CERTIFICATE_FILE),
    )

    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.check_hostname = True

    return context


async def connect_to_server():
    context = create_tls_context()

    return await asyncio.open_connection(
        SERVER_HOST,
        SERVER_PORT,
        ssl=context,
        server_hostname="PRAS-LAB",
    )
