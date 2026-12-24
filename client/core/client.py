import asyncio
import base64
import binascii

from client.config.settings import (
    AGENT_ID,
    CAPTURE_PREVIEW_ROOT,
    DIAGNOSTIC_DESTINATIONS,
    HEARTBEAT_INTERVAL,
    MAX_TRANSFER_SIZE,
    RECEIVED_ROOT,
    RECONNECT_DELAY,
    SEARCH_DIRECTORIES,
    SHARED_TOKEN,
    TRANSFER_CHUNK_SIZE,
)
from client.core.connection import connect_to_server
from client.modules.camera import CameraUnavailableError
from client.modules.diagnostics import (
    DestinationNotAllowedError,
    DiagnosticRunner,
)
from client.modules.file_manager import ClientFileManager
from client.modules.file_receiver import FileReceiver, ReceptionError
from client.modules.file_search import FileSearcher
from client.modules.image_capture import (
    IMAGE_SOURCES,
    CaptureDeclinedError,
    ImageCapturer,
)
from client.modules.network_info import get_network_info
from client.modules.security_audit import run_audit
from client.modules.system_info import get_system_info
from client.services.consent_manager import LocalConsentManager
from client.services.logger import display, logger
from shared.diagnostics import describe_operation
from shared.file_search import describe_criteria
from shared.protocol import (
    CAPTURE_DECISION_TIMEOUT,
    CONSENT_REQUEST_TIMEOUT,
    ERROR_CAMERA_UNAVAILABLE,
    ERROR_CAPTURE_DECLINED,
    ERROR_CONSENT_MISSING,
    ERROR_DESTINATION_NOT_ALLOWED,
    ERROR_OPERATION_FAILED,
    ERROR_REQUEST_REJECTED,
    ERROR_TRANSFER_CANCELLED,
    MESSAGE_CONSENT_REQUEST,
    MESSAGE_CONSENT_RESPONSE,
    MESSAGE_CONSENT_REVOKED,
    MESSAGE_DIAGNOSTIC_REQUEST,
    MESSAGE_DIAGNOSTIC_RESULT,
    MESSAGE_FILE_PUSH_ACK,
    MESSAGE_FILE_PUSH_CANCEL,
    MESSAGE_FILE_PUSH_COMPLETE,
    MESSAGE_FILE_PUSH_DATA,
    MESSAGE_FILE_SEARCH_REQUEST,
    MESSAGE_FILE_SEARCH_RESULT,
    MESSAGE_GOODBYE,
    MESSAGE_HEARTBEAT,
    MESSAGE_HEARTBEAT_ACK,
    MESSAGE_NETWORK_INFO_REQUEST,
    MESSAGE_NETWORK_INFO_RESULT,
    MESSAGE_SECURITY_AUDIT_REQUEST,
    MESSAGE_SECURITY_AUDIT_RESULT,
    MESSAGE_TRANSFER_CANCEL,
    MESSAGE_TRANSFER_COMPLETE,
    MESSAGE_TRANSFER_CONFIRMATION,
    MESSAGE_TRANSFER_DATA,
    MESSAGE_TRANSFER_DECISION,
    MESSAGE_TRANSFER_READY,
    MESSAGE_TRANSFER_REQUEST,
    MESSAGE_TRANSFER_RESULT,
    PERMISSION_DURATION,
    receive_message,
    send_message,
)

QUEUE_LIMIT = 100
HEARTBEAT_TIMEOUT = 10

CONTROL_MESSAGES = {
    *IMAGE_SOURCES,
    MESSAGE_CONSENT_REQUEST,
    MESSAGE_DIAGNOSTIC_REQUEST,
    MESSAGE_FILE_PUSH_CANCEL,
    MESSAGE_FILE_PUSH_COMPLETE,
    MESSAGE_FILE_PUSH_DATA,
    MESSAGE_FILE_SEARCH_REQUEST,
    MESSAGE_NETWORK_INFO_REQUEST,
    MESSAGE_SECURITY_AUDIT_REQUEST,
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
        self.diagnostics = DiagnosticRunner(DIAGNOSTIC_DESTINATIONS)
        self.receiver = FileReceiver(RECEIVED_ROOT, MAX_TRANSFER_SIZE)
        self.searcher = FileSearcher(SEARCH_DIRECTORIES)
        self.capturer = ImageCapturer(CAPTURE_PREVIEW_ROOT, CAPTURE_DECISION_TIMEOUT)
        self.capture_task = None
        self.consents = LocalConsentManager(
            diagnostics=self.diagnostics,
            receiver=self.receiver,
            searcher=self.searcher,
        )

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

        if message_type == MESSAGE_CONSENT_REQUEST:
            await self._handle_consent_request(message)

        elif message_type == MESSAGE_NETWORK_INFO_REQUEST:
            await self._handle_network_info_request(message)

        elif message_type == MESSAGE_DIAGNOSTIC_REQUEST:
            await self._handle_diagnostic_request(message)

        elif message_type == MESSAGE_SECURITY_AUDIT_REQUEST:
            await self._handle_security_audit_request(message)

        elif message_type in IMAGE_SOURCES:
            await self._start_image_capture(message)

        elif message_type == MESSAGE_FILE_SEARCH_REQUEST:
            await self._handle_file_search_request(message)

        elif message_type in {MESSAGE_FILE_PUSH_DATA, MESSAGE_FILE_PUSH_COMPLETE}:
            await self._handle_file_push(message)

        elif message_type == MESSAGE_FILE_PUSH_CANCEL:
            self._handle_file_push_cancel(message)

        elif message_type == "TRANSFER_REQUESTED":
            request_id = message.get("request_id")

            if not isinstance(request_id, str) or not request_id:
                raise ValueError("Invalid request ID.")

            if self.transfer_status != "Requesting":
                logger.warning("Unexpected transfer request acknowledgement.")
                return

            self.pending_request_id = request_id
            self.transfer_status = "Pending"

            display("\n[TRANSFER] Demande enregistrée par le serveur.")

            display(f"Request ID : {self.pending_request_id}")

            display("En attente de la décision de l'opérateur.")

        elif message_type == MESSAGE_TRANSFER_DECISION:
            request_id = message.get("request_id")

            if request_id != self.pending_request_id:
                logger.warning("Decision received for an unknown request.")
                return

            if self.transfer_status == "Cancelling":
                logger.info("Decision ignored because cancellation is pending.")
                return

            if message.get("approved") is not True:
                display("\n[TRANSFER] Demande refusée par l'opérateur.")

                self._reset_transfer_state()
                return

            if self.transfer_status != "Pending":
                logger.warning("Unexpected approval received.")
                return

            self.transfer_status = "AwaitingLocalConfirmation"

            display("\n[TRANSFER] Demande approuvée par l'opérateur.")

            display("Tapez 'confirm' dans la console locale pour autoriser l'envoi.")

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
                display("\n[TRANSFER] Transfert terminé avec succès.")

                display(f"Fichier : {message.get('filename')}")

                display(f"Taille : {message.get('size')} octets")

                display(f"SHA-256 : {message.get('sha256')}")

            else:
                error_message = message.get(
                    "message",
                    message.get("error", "Erreur inconnue."),
                )

                display(f"\n[TRANSFER] {error_message}")

            self._reset_transfer_state()

        else:
            logger.info(
                "Control message received: %s",
                message_type,
            )

    async def _handle_consent_request(self, message):
        """Présente la demande. Rien n'est exécuté avant `accept`."""

        try:
            request = self.consents.add_request(message)

        except (ValueError, PermissionError) as error:
            logger.warning("Consent request rejected: %s", error)
            await self._send_consent_response(
                message.get("request_id"),
                False,
                error=(
                    ERROR_DESTINATION_NOT_ALLOWED
                    if isinstance(error, DestinationNotAllowedError)
                    else ERROR_REQUEST_REJECTED
                ),
            )
            return

        logger.info("Consent requested by operator: %s", request.permission)

        display("\n========== DEMANDE DE L'OPÉRATEUR ==========")
        display(f"Action    : {request.description}")
        display(f"Motif     : {request.reason or 'non précisé'}")
        display(
            "Durée     : "
            + (
                "pour cette seule opération"
                if request.single_use
                else f"accord valable {PERMISSION_DURATION} s"
            )
        )
        display(f"Accepter  : accept {request.number}")
        display(f"Refuser   : refuse {request.number}")
        display(
            f"Sans réponse sous {CONSENT_REQUEST_TIMEOUT} s, la demande est refusée."
        )
        display("============================================")

    async def _send_consent_response(self, request_id, approved, error=None):
        await self._send(
            {
                "type": MESSAGE_CONSENT_RESPONSE,
                "request_id": request_id,
                "approved": approved,
                "error": error,
            }
        )

    async def _answer_consent(self, argument, approved):
        try:
            number = int(argument)
        except ValueError:
            display("Usage : accept <numéro> ou refuse <numéro>")
            return

        try:
            # L'accord local précède la réponse : le serveur peut demander
            # la lecture dès qu'il la reçoit.
            if approved:
                request = self.consents.accept(number)

                if request.offer:
                    # Un serveur muet ne garde pas la réception ouverte.
                    asyncio.get_running_loop().call_later(
                        PERMISSION_DURATION,
                        self._expire_reception,
                        request.offer.transfer_id,
                    )
            else:
                request = self.consents.refuse(number)

            await self._send_consent_response(request.request_id, approved)

        except (ValueError, OSError) as error:
            display(f"[!] {error}")
            return

        logger.info(
            "Consent %s by local user: %s",
            "accepted" if approved else "refused",
            request.permission,
        )
        display("[+] Demande acceptée." if approved else "[+] Demande refusée.")

    async def _revoke_consent(self, permission):
        if not self.consents.revoke(permission):
            display("[!] Aucun accord actif pour cette permission.")
            return

        logger.info("Consent revoked by local user: %s", permission)
        display(f"[+] Accord retiré : {permission}")

        # Le retrait local suffit à bloquer l'opération, même si l'envoi échoue.
        try:
            await self._send(
                {"type": MESSAGE_CONSENT_REVOKED, "permission": permission}
            )
        except OSError as error:
            logger.warning("Server not notified of revocation: %s", error)

    def _show_consents(self):
        pending = self.consents.pending_requests()
        active = self.consents.active_permissions()

        if not pending and not active and not self.receiver.active_offer:
            display("[*] Aucune demande en attente, aucun accord actif.")

        for request in pending:
            display(f"En attente : {request.number} - {request.permission}")

        if offer := self.receiver.active_offer:
            display(f"Réception en cours : {offer.filename} (cancel pour l'arrêter)")

        for (permission, operation_id), remaining in active.items():
            label = f"{permission} [{operation_id}]" if operation_id else permission
            display(f"Accord actif : {label} (encore {remaining:.0f} s)")

    async def _run_with_consent(
        self, message, result_type, permission, operation_id, announcement, collect
    ):
        """Exécute `collect` si, et seulement si, l'accord local est actif.

        `collect` retourne les champs à envoyer au serveur.
        """

        result = {"type": result_type, "request_id": message.get("request_id")}

        if self.consents.is_allowed(permission, operation_id):
            display(f"\n[OPÉRATEUR] {announcement}")
            logger.info("Operation started: %s", announcement)

            try:
                fields = await collect()
            except Exception:
                logger.exception("Operation failed: %s", announcement)
                self.consents.consume(permission, operation_id)
                await self._send({**result, "error": ERROR_OPERATION_FAILED})
                return

            # L'accord a pu être retiré ou expirer pendant l'exécution.
            still_allowed = self.consents.is_allowed(permission, operation_id)
            self.consents.consume(permission, operation_id)

            if still_allowed:
                await self._send({**result, **fields})
                logger.info("Operation result sent: %s", announcement)
                return

        logger.warning("Operation blocked, no active consent: %s", announcement)
        await self._send({**result, "error": ERROR_CONSENT_MISSING})

    async def _handle_network_info_request(self, message):
        async def collect():
            # Des appels PowerShell peuvent durer plusieurs secondes.
            return {"network_info": await asyncio.to_thread(get_network_info)}

        await self._run_with_consent(
            message,
            MESSAGE_NETWORK_INFO_RESULT,
            "network.read",
            None,
            "Consultation de la configuration réseau.",
            collect,
        )

    async def _handle_security_audit_request(self, message):
        async def collect():
            return {"report": await run_audit()}

        await self._run_with_consent(
            message,
            MESSAGE_SECURITY_AUDIT_RESULT,
            "security.audit",
            message.get("operation_id"),
            "Audit de sécurité en cours, jusqu'à une minute.",
            collect,
        )

    async def _start_image_capture(self, message):
        """Capture en tâche de fond.

        L'utilisateur peut réfléchir deux minutes : les autres messages du
        serveur doivent continuer d'être traités pendant ce temps.
        """

        source = IMAGE_SOURCES[message["type"]]

        if self.capture_task and not self.capture_task.done():
            await self._send(
                {
                    "type": source.result_type,
                    "request_id": message.get("request_id"),
                    "error": ERROR_REQUEST_REJECTED,
                }
            )
            return

        self.capture_task = asyncio.create_task(self._capture_image(message, source))

    async def _capture_image(self, message, source):
        async def collect():
            try:
                content = await self.capturer.capture(source)
            except CaptureDeclinedError:
                return {"error": ERROR_CAPTURE_DECLINED}
            except CameraUnavailableError as error:
                logger.warning("Camera unavailable.")
                display(f"[CAPTURE] {error}")
                return {"error": ERROR_CAMERA_UNAVAILABLE}

            return {"image": base64.b64encode(content).decode("ascii")}

        try:
            await self._run_with_consent(
                message,
                source.result_type,
                source.permission,
                message.get("operation_id"),
                source.label,
                collect,
            )
        except OSError as error:
            logger.warning("%s not sent: %s", source.label, error)

    def _decide_capture(self, share):
        if not self.capturer.decide(share):
            display("[!] Aucune capture en attente de décision.")
            return

        logger.info("Image %s by local user.", "shared" if share else "deleted")
        display("[CAPTURE] " + ("Envoi de l'image." if share else "Image supprimée."))

    async def _handle_file_search_request(self, message):
        try:
            criteria = self.searcher.check(message.get("criteria"))
        except ValueError as error:
            logger.warning("File search rejected: %s", error)
            await self._send(
                {
                    "type": MESSAGE_FILE_SEARCH_RESULT,
                    "request_id": message.get("request_id"),
                    "error": ERROR_REQUEST_REJECTED,
                }
            )
            return

        async def collect():
            results, incomplete = await asyncio.to_thread(
                self.searcher.search, criteria
            )
            display(f"[OPÉRATEUR] Recherche terminée : {len(results)} résultat(s).")
            return {"results": results, "incomplete": incomplete}

        await self._run_with_consent(
            message,
            MESSAGE_FILE_SEARCH_RESULT,
            "files.search",
            None,
            f"Recherche de fichiers : {describe_criteria(criteria)}",
            collect,
        )

    async def _handle_file_push(self, message):
        """Enregistre un bloc ou termine la réception, puis accuse réception."""

        result = {
            "type": MESSAGE_FILE_PUSH_ACK,
            "request_id": message.get("request_id"),
        }
        transfer_id = message.get("transfer_id")

        try:
            if message["type"] == MESSAGE_FILE_PUSH_DATA:
                self.receiver.write(transfer_id, self._decode_chunk(message))
            else:
                path = self.receiver.complete(transfer_id)
                logger.info("File received and verified: %s", path.name)
                display(f"\n[RÉCEPTION] Fichier vérifié et enregistré : {path}")

        except (ReceptionError, ValueError) as error:
            self.receiver.abort(transfer_id)
            code = getattr(error, "code", ERROR_OPERATION_FAILED)
            logger.warning("File reception failed: %s", error)

            # Une annulation ou une expiration a déjà été annoncée.
            if code != ERROR_TRANSFER_CANCELLED:
                display(f"\n[RÉCEPTION] Échec : {error}")

            await self._send({**result, "ok": False, "error": code})
            return

        await self._send({**result, "ok": True})

    @staticmethod
    def _decode_chunk(message):
        data = message.get("data")

        if not isinstance(data, str):
            raise ValueError("Bloc invalide.")

        try:
            chunk = base64.b64decode(data, validate=True)
        except (ValueError, binascii.Error) as error:
            raise ValueError("Bloc invalide.") from error

        if not 0 < len(chunk) <= TRANSFER_CHUNK_SIZE:
            raise ValueError("Taille de bloc invalide.")

        return chunk

    def _handle_file_push_cancel(self, message):
        transfer_id = message.get("transfer_id")

        if not isinstance(transfer_id, str):
            return

        if self.receiver.abort(transfer_id) or self.consents.discard(transfer_id):
            logger.info("File reception cancelled by server.")
            display("\n[RÉCEPTION] Transfert annulé par le serveur.")

    def _expire_reception(self, transfer_id):
        if self.receiver.abort(transfer_id):
            logger.warning("File reception expired.")
            display("\n[RÉCEPTION] Délai dépassé, réception abandonnée.")

    async def _handle_diagnostic_request(self, message):
        try:
            # Validation complète à chaque exécution : l'accord porte sur le
            # diagnostic, les paramètres peuvent différer de la demande.
            diagnostic, parameters = self.diagnostics.check(
                message.get("diagnostic"), message.get("parameters")
            )
        except (ValueError, PermissionError) as error:
            logger.warning("Diagnostic rejected: %s", error)
            await self._send(
                {
                    "type": MESSAGE_DIAGNOSTIC_RESULT,
                    "request_id": message.get("request_id"),
                    "error": (
                        ERROR_DESTINATION_NOT_ALLOWED
                        if isinstance(error, DestinationNotAllowedError)
                        else ERROR_OPERATION_FAILED
                    ),
                }
            )
            return

        async def collect():
            success, output = await self.diagnostics.run(diagnostic, parameters)
            return {"success": success, "output": output}

        await self._run_with_consent(
            message,
            MESSAGE_DIAGNOSTIC_RESULT,
            diagnostic.permission,
            diagnostic.id,
            f"Diagnostic : {describe_operation(diagnostic, parameters)}",
            collect,
        )

    async def _request_file(self, filename):
        if not self.connected:
            display("[!] Client non connecté.")
            return

        if self.transfer_status != "Idle":
            display("[!] Une demande de transfert est déjà en cours.")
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

            display("\n[TRANSFER] Demande envoyée au serveur.")

        except (
            ValueError,
            PermissionError,
            FileNotFoundError,
        ) as error:
            self._reset_transfer_state()
            display(f"[!] {error}")

        except Exception:
            self._reset_transfer_state()

            logger.exception("Unable to request file transfer.")

    async def _confirm_transfer(self):
        if self.transfer_status != "AwaitingLocalConfirmation":
            display("[!] Aucune demande approuvée à confirmer.")
            return

        if not self.outgoing_file or not self.pending_request_id:
            display("[!] Informations de transfert manquantes.")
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

            display("[TRANSFER] Confirmation locale envoyée. En attente du serveur.")

        except Exception as error:
            display(f"[!] Confirmation impossible : {error}")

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
                    display("\n[TRANSFER] Envoi interrompu : annulation demandée.")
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
                display("\n[TRANSFER] Envoi interrompu : annulation demandée.")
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

            display(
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
            display("[!] Client non connecté.")
            return False

        # Le prochain bloc sera refusé, ce qui arrête aussi le serveur.
        if offer := self.receiver.abort():
            logger.info("File reception cancelled by local user.")
            display(f"[RÉCEPTION] Réception annulée : {offer.filename}")
            return True

        if self.transfer_status == "Idle":
            display("[!] Aucun transfert à annuler.")
            return False

        if self.transfer_status == "Cancelling":
            display("[!] Une annulation est déjà en cours.")
            return False

        # L'autorisation a déjà été consommée côté serveur,
        # mais le serveur n'a pas encore communiqué le transfer_id.
        if self.transfer_status == "Confirmed" and not self.active_transfer_id:
            display(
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
                display(
                    "[!] Le serveur n'a pas encore enregistré "
                    "la demande. Réessayez dans quelques instants."
                )
                return False

            display(
                "[TRANSFER] Annulation envoyée. "
                "En attente de la confirmation du serveur."
            )

            return True

        except Exception as error:
            display(f"[!] Impossible d'envoyer l'annulation : {error}")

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
        display("\n========== PRAS CLIENT CONSOLE ==========")

        display("Commandes disponibles :")
        display("  help             Afficher l'aide")
        display("  send <fichier>   Demander un transfert")
        display("  confirm          Confirmer un transfert approuvé")
        display("  cancel           Annuler un envoi ou une réception")
        display("  accept <numéro>  Accepter une demande de l'opérateur")
        display("  refuse <numéro>  Refuser une demande de l'opérateur")
        display("  share            Envoyer l'image affichée")
        display("  discard          Supprimer l'image affichée")
        display("  consents         Afficher les demandes et accords en cours")
        display("  revoke <perm.>   Retirer un accord, ex. diagnostics.ping")
        display("  status           Afficher l'état du client")
        display("  exit             Quitter le client")

        display("=========================================")

        display(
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
                display(
                    "help | send <fichier> | confirm | cancel | accept <numéro> | "
                    "refuse <numéro> | share | discard | consents | "
                    "revoke <permission> | status | exit"
                )

            elif action == "send":
                if len(parts) != 2:
                    display("Usage : send <nom_du_fichier>")
                    continue

                await self._request_file(parts[1])

            elif action == "confirm":
                await self._confirm_transfer()

            elif action == "cancel":
                await self._cancel_transfer()

            elif action in {"accept", "refuse"}:
                await self._answer_consent(
                    parts[1] if len(parts) == 2 else "",
                    approved=action == "accept",
                )

            elif action in {"share", "discard"}:
                self._decide_capture(share=action == "share")

            elif action == "consents":
                self._show_consents()

            elif action == "revoke":
                await self._revoke_consent(parts[1] if len(parts) == 2 else "")

            elif action == "status":
                display("Connecté :", self.connected)
                display("État du transfert :", self.transfer_status)
                display("Request ID :", self.pending_request_id)
                display("Transfer ID :", self.active_transfer_id)

            elif action == "exit":
                await self.stop()
                break

            else:
                display("[!] Commande inconnue. Tapez help.")

    async def _close_connection(self):
        async with self.connection_lock:
            self.connected = False
            self.consents.clear()
            self.receiver.abort()

            current_task = asyncio.current_task()

            tasks = [
                self.reader_task,
                self.heartbeat_task,
                self.control_task,
                # Supprime aussi l'aperçu en attente.
                self.capture_task,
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
            self.capture_task = None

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
