import asyncio
import base64
import logging

from client.config.settings import (
    AGENT_ID,
    HEARTBEAT_INTERVAL,
    RECONNECT_DELAY,
    SHARED_TOKEN,
    TRANSFER_CHUNK_SIZE,
)
from client.core.connection import connect_to_server
from client.modules.file_manager import ClientFileManager
from client.modules.network_info import get_network_info
from client.modules.system_info import get_system_info
from shared.protocol import (
    MESSAGE_GOODBYE,
    MESSAGE_HEARTBEAT,
    MESSAGE_HEARTBEAT_ACK,
    MESSAGE_TRANSFER_CANCEL,
    MESSAGE_TRANSFER_COMPLETE,
    MESSAGE_TRANSFER_CONFIRMATION,
    MESSAGE_TRANSFER_DATA,
    MESSAGE_TRANSFER_DECISION,
    MESSAGE_TRANSFER_READY,
    MESSAGE_TRANSFER_REQUEST,
    MESSAGE_TRANSFER_RESULT,
    receive_message,
    send_message,
)

logger = logging.getLogger("PRAS_CLIENT")

QUEUE_LIMIT = 100
HEARTBEAT_TIMEOUT = 10

CONTROL_MESSAGES = {
    MESSAGE_TRANSFER_REQUEST,
    MESSAGE_TRANSFER_DECISION,
    MESSAGE_TRANSFER_CONFIRMATION,
    MESSAGE_TRANSFER_READY,
    MESSAGE_TRANSFER_COMPLETE,
    MESSAGE_TRANSFER_RESULT,
    MESSAGE_TRANSFER_CANCEL,
    "TRANSFER_REQUESTED",
}


class PRASClient:
    def __init__(self):
        if not SHARED_TOKEN:
            raise RuntimeError("PRAS_SHARED_TOKEN is not configured.")

        self.running = True
        self.connected = False

        self.reader = None
        self.writer = None

        self.heartbeat_queue = asyncio.Queue(maxsize=QUEUE_LIMIT)
        self.control_queue = asyncio.Queue(maxsize=QUEUE_LIMIT)

        self.reader_task = None
        self.heartbeat_task = None
        self.control_task = None
        self.console_task = None

        self.connection_lock = asyncio.Lock()
        self.send_lock = asyncio.Lock()

        self.file_manager = ClientFileManager()

        self.outgoing_file = None
        self.pending_request_id = None
        self.active_transfer_id = None
        self.transfer_status = "Idle"

    async def connect(self):
        self.console_task = asyncio.create_task(self._local_console())

        try:
            while self.running:
                try:
                    logger.info("Connecting to PRAS server...")

                    await self._establish_connection()

                    logger.info(
                        "Connected successfully as %s",
                        AGENT_ID,
                    )

                    await self._run_connection()

                except asyncio.CancelledError:
                    raise

                except Exception as error:
                    logger.warning(
                        "Connection error: %s",
                        error,
                    )

                finally:
                    await self._close_connection()
                    self._reset_transfer_state()

                if self.running:
                    logger.info(
                        "Reconnecting in %s seconds...",
                        RECONNECT_DELAY,
                    )

                    await asyncio.sleep(RECONNECT_DELAY)

        finally:
            if self.console_task and not self.console_task.done():
                self.console_task.cancel()

                await asyncio.gather(
                    self.console_task,
                    return_exceptions=True,
                )

    async def _establish_connection(self):
        self.reader, self.writer = await connect_to_server()

        await send_message(
            self.writer,
            {
                "type": "HELLO",
                "agent_id": AGENT_ID,
                "token": SHARED_TOKEN,
                "system_info": get_system_info(),
                "network_info": get_network_info(),
            },
        )

        response = await asyncio.wait_for(
            receive_message(self.reader),
            timeout=10,
        )

        if response.get("type") != "WELCOME":
            raise ConnectionError("Server authentication was rejected.")

        self.heartbeat_queue = asyncio.Queue(maxsize=QUEUE_LIMIT)

        self.control_queue = asyncio.Queue(maxsize=QUEUE_LIMIT)

        self.connected = True

    async def _send(self, message):
        if not self.connected or self.writer is None:
            raise ConnectionError("Client is not connected.")

        async with self.send_lock:
            await send_message(
                self.writer,
                message,
            )

    async def _run_connection(self):
        self.reader_task = asyncio.create_task(self._message_reader())

        self.heartbeat_task = asyncio.create_task(self._heartbeat_loop())

        self.control_task = asyncio.create_task(self._control_message_loop())

        tasks = {
            self.reader_task,
            self.heartbeat_task,
            self.control_task,
        }

        done, pending = await asyncio.wait(
            tasks,
            return_when=asyncio.FIRST_COMPLETED,
        )

        for task in pending:
            task.cancel()

        await asyncio.gather(
            *pending,
            return_exceptions=True,
        )

        for task in done:
            if task.cancelled():
                continue

            exception = task.exception()

            if exception:
                raise exception

        if self.running:
            raise ConnectionError("A connection task stopped unexpectedly.")

    async def _message_reader(self):
        while self.running and self.connected:
            message = await receive_message(self.reader)

            if not isinstance(message, dict):
                raise ValueError("Invalid server message.")

            message_type = message.get("type")

            if not isinstance(message_type, str):
                raise ValueError("Missing message type.")

            if message_type == MESSAGE_HEARTBEAT_ACK:
                if self.heartbeat_queue.full():
                    raise RuntimeError("Heartbeat queue overflow.")

                self.heartbeat_queue.put_nowait(message)

            elif message_type in CONTROL_MESSAGES:
                if self.control_queue.full():
                    raise RuntimeError("Control queue overflow.")

                self.control_queue.put_nowait(message)

            elif message_type == MESSAGE_GOODBYE:
                raise ConnectionError("Server closed the session.")

            else:
                logger.warning(
                    "Unknown server message: %s",
                    message_type,
                )

    async def _heartbeat_loop(self):
        while self.running and self.connected:
            await self._send(
                {
                    "type": MESSAGE_HEARTBEAT,
                    "agent_id": AGENT_ID,
                }
            )

            try:
                response = await asyncio.wait_for(
                    self.heartbeat_queue.get(),
                    timeout=HEARTBEAT_TIMEOUT,
                )

            except TimeoutError as err:
                raise ConnectionError("Heartbeat response timeout.") from err

            if response.get("type") != MESSAGE_HEARTBEAT_ACK:
                raise ConnectionError("Invalid heartbeat acknowledgement.")

            logger.info("Heartbeat acknowledged.")

            await asyncio.sleep(HEARTBEAT_INTERVAL)

    async def _control_message_loop(self):
        while self.running and self.connected:
            message = await self.control_queue.get()

            try:
                await self._handle_control_message(message)

            except Exception:
                logger.exception("Error while processing a control message.")

            finally:
                self.control_queue.task_done()

    async def _handle_control_message(self, message):
        message_type = message.get("type")

        if message_type == "TRANSFER_REQUESTED":
            request_id = message.get("request_id")

            if not isinstance(request_id, str) or not request_id:
                raise ValueError("Invalid request ID.")

            if self.transfer_status != "Requesting":
                logger.warning("Unexpected transfer request acknowledgement.")
                return

            self.pending_request_id = request_id
            self.transfer_status = "Pending"

            print("\n[TRANSFER] Demande enregistrée par le serveur.")

            print(f"Request ID : {self.pending_request_id}")

            print("En attente de la décision de l'opérateur.")

        elif message_type == MESSAGE_TRANSFER_DECISION:
            request_id = message.get("request_id")

            if request_id != self.pending_request_id:
                logger.warning("Decision received for an unknown request.")
                return

            if self.transfer_status == "Cancelling":
                logger.info("Decision ignored because cancellation is pending.")
                return

            if message.get("approved") is not True:
                print("\n[TRANSFER] Demande refusée par l'opérateur.")

                self._reset_transfer_state()
                return

            if self.transfer_status != "Pending":
                logger.warning("Unexpected approval received.")
                return

            self.transfer_status = "AwaitingLocalConfirmation"

            print("\n[TRANSFER] Demande approuvée par l'opérateur.")

            print("Tapez 'confirm' dans la console locale pour autoriser l'envoi.")

        elif message_type == MESSAGE_TRANSFER_READY:
            if self.transfer_status != "Confirmed":
                raise PermissionError(
                    "Transfer readiness received without local confirmation."
                )

            if message.get("request_id") != self.pending_request_id:
                raise ValueError("Unexpected transfer request ID.")

            transfer_id = message.get("transfer_id")

            if not isinstance(transfer_id, str) or not transfer_id:
                raise ValueError("Invalid transfer ID.")

            self.active_transfer_id = transfer_id
            self.transfer_status = "Sending"

            await self._send_file_chunks()

        elif message_type == MESSAGE_TRANSFER_RESULT:
            request_id = message.get("request_id")
            transfer_id = message.get("transfer_id")

            # Un résultat doit correspondre à la demande
            # ou au transfert actuellement suivi.
            matches_request = (
                request_id is not None and request_id == self.pending_request_id
            )

            matches_transfer = (
                transfer_id is not None and transfer_id == self.active_transfer_id
            )

            # Le serveur peut utiliser transfer_id comme
            # identifiant de résultat en cas d'erreur sur un bloc.
            matches_transfer_result = (
                request_id is not None and request_id == self.active_transfer_id
            )

            is_request_creation_error = (
                request_id is None and self.transfer_status == "Requesting"
            )

            if not (
                matches_request
                or matches_transfer
                or matches_transfer_result
                or is_request_creation_error
            ):
                logger.warning("Ignoring result for an unknown transfer.")
                return

            success = message.get("success") is True

            if success:
                print("\n[TRANSFER] Transfert terminé avec succès.")

                print(f"Fichier : {message.get('filename')}")

                print(f"Taille : {message.get('size')} octets")

                print(f"SHA-256 : {message.get('sha256')}")

            else:
                error_message = message.get(
                    "message",
                    message.get("error", "Erreur inconnue."),
                )

                print(f"\n[TRANSFER] {error_message}")

            self._reset_transfer_state()

        else:
            logger.info(
                "Control message received: %s",
                message_type,
            )

    async def _request_file(self, filename):
        if not self.connected:
            print("[!] Client non connecté.")
            return

        if self.transfer_status != "Idle":
            print("[!] Une demande de transfert est déjà en cours.")
            return

        try:
            metadata = await asyncio.to_thread(
                self.file_manager.confirm_and_prepare_transfer,
                filename,
            )

            self.outgoing_file = metadata
            self.transfer_status = "Requesting"

            await self._send(
                {
                    "type": MESSAGE_TRANSFER_REQUEST,
                    "filename": metadata["filename"],
                    "size": metadata["size"],
                    "sha256": metadata["sha256"],
                }
            )

            print("\n[TRANSFER] Demande envoyée au serveur.")

        except (
            ValueError,
            PermissionError,
            FileNotFoundError,
        ) as error:
            self._reset_transfer_state()
            print(f"[!] {error}")

        except Exception:
            self._reset_transfer_state()

            logger.exception("Unable to request file transfer.")

    async def _confirm_transfer(self):
        if self.transfer_status != "AwaitingLocalConfirmation":
            print("[!] Aucune demande approuvée à confirmer.")
            return

        if not self.outgoing_file or not self.pending_request_id:
            print("[!] Informations de transfert manquantes.")
            return

        try:
            current = await asyncio.to_thread(
                self.file_manager.prepare_transfer,
                self.outgoing_file["filename"],
                True,
            )

            if (
                current["size"] != self.outgoing_file["size"]
                or current["sha256"] != self.outgoing_file["sha256"]
            ):
                raise RuntimeError("Le fichier a changé depuis la demande initiale.")

            await self._send(
                {
                    "type": MESSAGE_TRANSFER_CONFIRMATION,
                    "request_id": self.pending_request_id,
                    "filename": current["filename"],
                    "size": current["size"],
                    "sha256": current["sha256"],
                }
            )

            self.transfer_status = "Confirmed"

            print("[TRANSFER] Confirmation locale envoyée. En attente du serveur.")

        except Exception as error:
            print(f"[!] Confirmation impossible : {error}")

            await self._cancel_transfer()

    async def _send_file_chunks(self):
        if not self.outgoing_file or not self.active_transfer_id:
            raise RuntimeError("Transfer metadata is missing.")

        filename = self.outgoing_file["filename"]

        try:
            total_sent = 0

            for chunk in self.file_manager.read_chunks(filename):
                # Arrêt immédiat si l'utilisateur annule.
                if self.transfer_status == "Cancelling":
                    print("\n[TRANSFER] Envoi interrompu : annulation demandée.")
                    return

                if len(chunk) > TRANSFER_CHUNK_SIZE:
                    raise ValueError("Transfer chunk exceeds configured limit.")

                encoded_chunk = base64.b64encode(chunk).decode("ascii")

                await self._send(
                    {
                        "type": MESSAGE_TRANSFER_DATA,
                        "transfer_id": self.active_transfer_id,
                        "data": encoded_chunk,
                    }
                )

                total_sent += len(chunk)

            # Ne jamais envoyer COMPLETE après une annulation.
            if self.transfer_status == "Cancelling":
                print("\n[TRANSFER] Envoi interrompu : annulation demandée.")
                return

            if total_sent != self.outgoing_file["size"]:
                raise RuntimeError("Transferred size does not match.")

            await self._send(
                {
                    "type": MESSAGE_TRANSFER_COMPLETE,
                    "transfer_id": self.active_transfer_id,
                }
            )

            self.transfer_status = "Finalizing"

            print(
                "\n[TRANSFER] Tous les blocs ont été envoyés. "
                "Vérification serveur en cours."
            )

        except Exception:
            logger.exception("File transfer failed.")

            try:
                await self._send(
                    {
                        "type": MESSAGE_TRANSFER_CANCEL,
                        "transfer_id": self.active_transfer_id,
                    }
                )

            except Exception:
                pass

            self._reset_transfer_state()
            raise

    async def _cancel_transfer(self):
        """
        Annule une demande ou un transfert actif.
        """

        if not self.connected:
            print("[!] Client non connecté.")
            return False

        if self.transfer_status == "Idle":
            print("[!] Aucun transfert à annuler.")
            return False

        if self.transfer_status == "Cancelling":
            print("[!] Une annulation est déjà en cours.")
            return False

        # L'autorisation a déjà été consommée côté serveur,
        # mais le serveur n'a pas encore communiqué le transfer_id.
        if self.transfer_status == "Confirmed" and not self.active_transfer_id:
            print(
                "[!] Le serveur prépare le transfert. "
                "Attendez TRANSFER_READY avant de l'annuler."
            )
            return False

        try:
            if self.active_transfer_id:
                # Marquer l'état avant l'envoi pour arrêter
                # immédiatement la boucle d'envoi.
                self.transfer_status = "Cancelling"

                await self._send(
                    {
                        "type": MESSAGE_TRANSFER_CANCEL,
                        "transfer_id": self.active_transfer_id,
                    }
                )

            elif self.pending_request_id:
                self.transfer_status = "Cancelling"

                await self._send(
                    {
                        "type": MESSAGE_TRANSFER_CANCEL,
                        "request_id": self.pending_request_id,
                    }
                )

            else:
                print(
                    "[!] Le serveur n'a pas encore enregistré "
                    "la demande. Réessayez dans quelques instants."
                )
                return False

            print(
                "[TRANSFER] Annulation envoyée. "
                "En attente de la confirmation du serveur."
            )

            return True

        except Exception as error:
            print(f"[!] Impossible d'envoyer l'annulation : {error}")

            # Ne pas laisser le client bloqué en état Cancelling
            # si l'envoi de l'annulation a échoué.
            if self.connected:
                self.transfer_status = (
                    "Sending" if self.active_transfer_id else "Pending"
                )

            return False

    def _reset_transfer_state(self):
        self.outgoing_file = None
        self.pending_request_id = None
        self.active_transfer_id = None
        self.transfer_status = "Idle"

    async def _local_console(self):
        print("\n========== PRAS CLIENT CONSOLE ==========")

        print("Commandes disponibles :")
        print("  help             Afficher l'aide")
        print("  send <fichier>   Demander un transfert")
        print("  confirm          Confirmer un transfert approuvé")
        print("  cancel           Annuler une demande ou un transfert")
        print("  status           Afficher l'état du client")
        print("  exit             Quitter le client")

        print("=========================================")

        print(
            "\nRépertoire autorisé :",
            self.file_manager.root,
        )

        while self.running:
            try:
                command = await asyncio.to_thread(
                    input,
                    "\npras-client > ",
                )

            except EOFError:
                await self.stop()
                break

            except asyncio.CancelledError:
                raise

            command = command.strip()

            if not command:
                continue

            parts = command.split(maxsplit=1)
            action = parts[0].lower()

            if action == "help":
                print("help | send <fichier> | confirm | cancel | status | exit")

            elif action == "send":
                if len(parts) != 2:
                    print("Usage : send <nom_du_fichier>")
                    continue

                await self._request_file(parts[1])

            elif action == "confirm":
                await self._confirm_transfer()

            elif action == "cancel":
                await self._cancel_transfer()

            elif action == "status":
                print("Connecté :", self.connected)
                print("État du transfert :", self.transfer_status)
                print("Request ID :", self.pending_request_id)
                print("Transfer ID :", self.active_transfer_id)

            elif action == "exit":
                await self.stop()
                break

            else:
                print("[!] Commande inconnue. Tapez help.")

    async def _close_connection(self):
        async with self.connection_lock:
            self.connected = False

            current_task = asyncio.current_task()

            tasks = [
                self.reader_task,
                self.heartbeat_task,
                self.control_task,
            ]

            for task in tasks:
                if task and task is not current_task and not task.done():
                    task.cancel()

            await asyncio.gather(
                *[task for task in tasks if task and task is not current_task],
                return_exceptions=True,
            )

            self.reader_task = None
            self.heartbeat_task = None
            self.control_task = None

            if self.writer:
                self.writer.close()

                try:
                    await self.writer.wait_closed()
                except Exception:
                    pass

            self.reader = None
            self.writer = None

            logger.info("Connection closed.")

    async def stop(self):
        if not self.running:
            return

        logger.info("Stopping PRAS client...")

        self.running = False

        await self._close_connection()

        logger.info("PRAS client stopped.")
