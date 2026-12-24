import asyncio
import contextlib
import signal
import sys

from server.config.settings import WEB_HOST, WEB_PORT, WEB_TOKEN
from server.core.server import PRASServer
from server.interface.console import ServerConsole
from server.services.audit_logger import logger


async def _start_web(server):
    """Démarre l'interface web si un jeton est configuré. Retourne le runner."""

    if not WEB_TOKEN:
        return None

    # Importé seulement si le web est activé : aiohttp reste optionnel.
    from server.config.settings import WEB_TLS
    from server.web.app import start_web

    ssl_context = server.ssl_context if WEB_TLS else None
    scheme = "https" if ssl_context else "http"

    try:
        runner = await start_web(server, WEB_HOST, WEB_PORT, WEB_TOKEN, ssl_context)
    except OSError as error:
        # L'interface web est optionnelle : le serveur PRAS continue sans elle.
        logger.error(
            "Web interface could not start on %s:%s (%s)", WEB_HOST, WEB_PORT, error
        )
        print(f"[!] Interface web indisponible sur {WEB_HOST}:{WEB_PORT} : {error}")
        print("[!] Le serveur continue sans elle. Changez PRAS_WEB_PORT puis relancez.")
        return None

    logger.info("Web interface available on %s://%s:%s", scheme, WEB_HOST, WEB_PORT)
    print(f"[*] Interface web : {scheme}://{WEB_HOST}:{WEB_PORT}")

    return runner


def _install_shutdown(stop):
    """Permet un arrêt propre par signal, utile sans console (conteneur)."""

    loop = asyncio.get_running_loop()

    for sig in (signal.SIGTERM, signal.SIGINT):
        with contextlib.suppress(NotImplementedError):
            loop.add_signal_handler(sig, stop.set)


async def main():
    server = PRASServer()
    server_task = asyncio.create_task(server.start())

    # Laisser le temps au serveur de commencer son écoute.
    await asyncio.sleep(0.2)

    if server_task.done():
        await server_task
        return

    web_runner = await _start_web(server)
    console_task = None
    stop = asyncio.Event()

    # Sans terminal (par exemple en conteneur), la console est inutile :
    # le serveur tourne jusqu'à un signal d'arrêt.
    if sys.stdin and sys.stdin.isatty():
        console_task = asyncio.create_task(ServerConsole(server).run())
    else:
        _install_shutdown(stop)
        logger.info("No interactive console; running until a stop signal.")

    try:
        if console_task is not None:
            await console_task
        else:
            await stop.wait()

    finally:
        logger.info("Stopping PRAS server...")

        if web_runner is not None:
            await web_runner.cleanup()

        await server.stop()

        if not server_task.done():
            server_task.cancel()

        await asyncio.gather(server_task, return_exceptions=True)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n[!] PRAS server stopped.")
