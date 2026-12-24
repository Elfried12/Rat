import asyncio

from server.interface.command_handler import CommandHandler
from server.interface.formatter import show_banner, show_help


class ServerConsole:
    def __init__(self, server):
        self.server = server
        self.handler = CommandHandler(server)

    async def run(self):
        show_banner()
        show_help()

        while self.handler.running:
            if self.handler.selected_agent:
                prompt = f"rat[{self.handler.selected_agent}] > "
            else:
                prompt = "rat > "

            try:
                command = await asyncio.to_thread(input, prompt)

                await self.handler.execute(command)

            except EOFError:
                print("\n[*] Console input closed.")
                self.handler.running = False

            except KeyboardInterrupt:
                print("\n[*] Use 'exit' to stop the server.")
