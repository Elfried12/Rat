import asyncio

from server.core.server import PRASServer
from server.interface.console import ServerConsole
from server.services.audit_logger import logger


async def main():
    server = PRASServer()

    # Démarrage du serveur réseau en tâche indépendante
    server_task = asyncio.create_task(server.start())

    try:
        # Laisser le temps au serveur de commencer son écoute
        await asyncio.sleep(0.2)

        if server_task.done():
            await server_task
            return

        # Démarrage de la console interactive
        console = ServerConsole(server)
        await console.run()

    finally:
        logger.info("Stopping PRAS server...")

        await server.stop()

        if not server_task.done():
            server_task.cancel()

        await asyncio.gather(server_task, return_exceptions=True)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n[!] PRAS server stopped.")
