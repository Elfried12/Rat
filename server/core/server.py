import asyncio
import base64
import binascii
import hmac
import ipaddress
import re
import ssl
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime

from server.config.settings import (
    AUDIT_ROOT,
    CAPTURE_ROOT,
    CERTIFICATE_FILE,
    DISCONNECT_GRACE_PERIOD,
    HEARTBEAT_TIMEOUT,
    HOST,
    MAX_AGENTS,
    MAX_CAPTURES_PER_AGENT,
    MAX_TRANSFER_SIZE,
    OUTGOING_ROOT,
    PORT,
    PRIVATE_KEY_FILE,
    SHARED_TOKEN,
)
from server.core.connection_manager import ConnectionManager
from server.interface.formatter import (
    show_audit_report,
    show_network_info,
    show_search_results,
)
from server.services.agent_storage import AgentStorage
from server.services.audit_logger import display, logger
from server.services.audit_reports import AuditReportStore
from server.services.events import ServerEvents
from server.services.outgoing_files import OutgoingFileManager
from server.services.permission_manager import PermissionManager
from server.services.remote_operations import RemoteOperations
from server.services.transfer_authorization import TransferAuthorization
from server.services.transfer_manager import TransferManager
from shared.protocol import (
    MAX_TRANSFER_CHUNK_SIZE,
    MESSAGE_CAMERA_SNAPSHOT_RESULT,
    MESSAGE_CONSENT_RESPONSE,
    MESSAGE_CONSENT_REVOKED,
    MESSAGE_DIAGNOSTIC_RESULT,
    MESSAGE_FILE_PUSH_ACK,
    MESSAGE_FILE_SEARCH_RESULT,
    MESSAGE_GOODBYE,
    MESSAGE_HEARTBEAT,
    MESSAGE_HEARTBEAT_ACK,
    MESSAGE_NETWORK_INFO_RESULT,
    MESSAGE_SCREEN_CAPTURE_RESULT,
    MESSAGE_SECURITY_AUDIT_RESULT,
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
from shared.validators import is_valid_filename, sanitize_text


@dataclass
class AgentSession:
    agent_id: str
    reader: asyncio.StreamReader
    writer: asyncio.StreamWriter
    connected_at: str
    address: str
    system_info: dict
    network_info: dict
    last_seen: str
    last_activity: str
    last_heartbeat: str
    session_id: str
    send_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    status: str = "Connected"
    network_info_at: str | None = None


class PRASServer:
    def __init__(self):
        self.sessions = ConnectionManager(MAX_AGENTS)
        self.permission_manager = PermissionManager()
        self.transfer_authorization = TransferAuthorization()
        self.transfer_manager = TransferManager()
        self.outgoing_files = OutgoingFileManager(OUTGOING_ROOT, MAX_TRANSFER_SIZE)
        self.events = ServerEvents()
        self.audit_reports = AuditReportStore(AUDIT_ROOT)
        self.captures = AgentStorage(
            CAPTURE_ROOT, "capture", "jpg", MAX_CAPTURES_PER_AGENT
        )
        self.photos = AgentStorage(CAPTURE_ROOT, "photo", "jpg", MAX_CAPTURES_PER_AGENT)
        self.remote_operations = RemoteOperations(
            permission_manager=self.permission_manager,
            sessions=self.sessions,
            send=self._send_session_message,
            validate_network_info=self.validate_network_info,
            display_network_info=show_network_info,
            display_audit_report=show_audit_report,
            audit_reports=self.audit_reports,
            captures=self.captures,
            photos=self.photos,
            display_search_results=show_search_results,
            outgoing_files=self.outgoing_files,
            notify=self._notify_operator,
        )

        self.server = None
        self.loop = None

        self.ssl_context = self._create_ssl_context()

    def _create_ssl_context(self):
        if not SHARED_TOKEN:
            raise RuntimeError("PRAS_SHARED_TOKEN environment variable is missing.")

        if not CERTIFICATE_FILE.exists() or not PRIVATE_KEY_FILE.exists():
            raise FileNotFoundError("TLS certificate or private key not found.")

        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2

        context.load_cert_chain(
            certfile=str(CERTIFICATE_FILE),
            keyfile=str(PRIVATE_KEY_FILE),
        )

        return context

    @staticmethod
    def validate_system_info(data):
        allowed_string_fields = {
            "hostname",
            "platform",
            "platform_version",
            "architecture",
            "processor",
        }

        allowed_integer_fields = {
            "cpu_cores",
            "logical_processors",
        }

        allowed_numeric_fields = {
            "ram_total_gb",
            "ram_available_gb",
            "disk_total_gb",
            "disk_free_gb",
        }

        if not isinstance(data, dict):
            return {}

        result = {}

        for field_name in allowed_string_fields:
            result[field_name] = sanitize_text(data.get(field_name))

        for field_name in allowed_integer_fields:
            value = data.get(field_name)

            result[field_name] = (
                value
                if isinstance(value, int) and not isinstance(value, bool) and value >= 0
                else None
            )

        for field_name in allowed_numeric_fields:
            value = data.get(field_name)

            result[field_name] = (
                round(value, 2)
                if isinstance(value, (int, float))
                and not isinstance(value, bool)
                and 0 <= value <= 1000000
                else None
            )

        return result

    @staticmethod
    def validate_network_info(data):
        if not isinstance(data, dict):
            return {}

        result = {
            "hostname": sanitize_text(data.get("hostname")),
            "interfaces": [],
        }

        interfaces = data.get("interfaces", [])

        if not isinstance(interfaces, list):
            return result

        for interface in interfaces[:32]:
            if not isinstance(interface, dict):
                continue

            name = interface.get("name", "Unknown")

            if not isinstance(name, str):
                continue

            is_up = interface.get("is_up")
            if not isinstance(is_up, bool):
                is_up = False

            mtu = interface.get("mtu")
            if not isinstance(mtu, int) or isinstance(mtu, bool):
                mtu = None
            elif not 0 <= mtu <= 65535:
                mtu = None

            speed = interface.get("speed_mbps")
            if not isinstance(speed, int) or isinstance(speed, bool):
                speed = None
            elif not 0 <= speed <= 10000000:
                speed = None

            def valid_counter(value):
                return (
                    value
                    if isinstance(value, int)
                    and not isinstance(value, bool)
                    and 0 <= value <= 2**63 - 1
                    else 0
                )

            addresses = interface.get("addresses", [])
            valid_addresses = []
            has_valid_ipv4 = False

            if isinstance(addresses, list):
                for address in addresses[:16]:
                    if not isinstance(address, dict):
                        continue

                    address_type = address.get("type")
                    address_value = address.get("address")
                    netmask = address.get("netmask")

                    if address_type not in {"IPv4", "IPv6", "MAC"}:
                        continue

                    if not isinstance(address_value, str):
                        continue

                    if len(address_value) > 64:
                        continue

                    if address_type in {"IPv4", "IPv6"}:
                        try:
                            parsed = ipaddress.ip_address(address_value.split("%")[0])
                        except ValueError:
                            continue

                        if (address_type == "IPv4" and parsed.version != 4) or (
                            address_type == "IPv6" and parsed.version != 6
                        ):
                            continue

                        if (
                            address_type == "IPv4"
                            and not parsed.is_unspecified
                            and not parsed.is_loopback
                            and not parsed.is_link_local
                        ):
                            has_valid_ipv4 = True

                    elif not re.fullmatch(
                        r"[0-9A-Fa-f]{2}(-[0-9A-Fa-f]{2}){5}",
                        address_value,
                    ):
                        continue

                    if netmask is not None:
                        netmask = (
                            sanitize_text(netmask, max_length=64)
                            if isinstance(netmask, str)
                            else None
                        )

                    valid_addresses.append(
                        {
                            "type": address_type,
                            # Le suffixe de zone IPv6 ("%eth0") est libre.
                            "address": sanitize_text(address_value, max_length=64),
                            "netmask": netmask,
                        }
                    )

            is_primary = interface.get("is_primary")
            if not isinstance(is_primary, bool):
                is_primary = False

            is_primary = is_primary and is_up and has_valid_ipv4

            result["interfaces"].append(
                {
                    "name": sanitize_text(name),
                    "is_up": is_up,
                    "mtu": mtu,
                    "speed_mbps": speed,
                    "is_primary": is_primary,
                    "has_valid_ipv4": has_valid_ipv4,
                    "addresses": valid_addresses,
                    "bytes_sent": valid_counter(interface.get("bytes_sent")),
                    "bytes_received": valid_counter(interface.get("bytes_received")),
                }
            )

        return result

    async def _send_session_message(self, session, message):
        if session.writer.is_closing():
            raise ConnectionError("Session writer is closing.")

        async with session.send_lock:
            await send_message(session.writer, message)

    def schedule_transfer_decision(self, request, approved):
        """
        Appelée depuis la console, potentiellement dans un thread différent.
        Programme l'envoi dans la boucle asyncio du serveur.
        """

        if self.loop is None or self.loop.is_closed():
            return False

        session = self.sessions.get_session(request.agent_id)

        if session is None or session.session_id != request.session_id:
            return False

        try:
            self.loop.call_soon_threadsafe(
                lambda: asyncio.create_task(
                    self._send_transfer_decision(
                        session,
                        request,
                        approved,
                    )
                )
            )
            return True

        except RuntimeError:
            return False

    async def _send_transfer_decision(self, session, request, approved):
        try:
            if self.sessions.get_session(session.agent_id) is not session:
                return

            expected_status = "Approved" if approved else "Denied"

            if request.status != expected_status:
                logger.info(
                    "Transfer decision skipped: request %s is now %s",
                    request.request_id,
                    request.status,
                )
                return

            await self._send_session_message(
                session,
                {
                    "type": MESSAGE_TRANSFER_DECISION,
                    "request_id": request.request_id,
                    "approved": approved,
                    "filename": request.filename,
                    "size": request.expected_size,
                    "sha256": request.expected_sha256,
                },
            )

            logger.info(
                "Transfer decision sent: %s (%s)",
                request.request_id,
                approved,
            )

        except Exception:
            logger.exception(
                "Could not send transfer decision: %s",
                request.request_id,
            )

    async def _send_transfer_result(self, session, request_id, success, message):
        await self._send_session_message(
            session,
            {
                "type": MESSAGE_TRANSFER_RESULT,
                "request_id": request_id,
                "success": success,
                "message": message,
            },
        )

    def _notify_operator(self, text):
        """Affiche un évènement sur la console et l'ajoute au flux web."""

        display(text)
        self.events.emit(text)

    async def start(self):
        self.loop = asyncio.get_running_loop()

        self.server = await asyncio.start_server(
            self.handle_client,
            host=HOST,
            port=PORT,
            ssl=self.ssl_context,
            limit=1024 * 1024 + 4,
        )

        logger.info("PRAS server initialized.")
        logger.info("Listening on %s:%s", HOST, PORT)

        async with self.server:
            await self.server.serve_forever()

    async def handle_client(self, reader, writer):
        address = writer.get_extra_info("peername")
        agent_id = None
        session = None
        registered = False

        try:
            hello = await asyncio.wait_for(
                receive_message(reader),
                timeout=15,
            )

            if hello.get("type") != "HELLO":
                raise ValueError("Expected HELLO message.")

            agent_id = hello.get("agent_id")
            token = hello.get("token")

            if not isinstance(agent_id, str):
                raise ValueError("Invalid agent ID.")

            if not re.fullmatch(r"[A-Za-z0-9_-]{3,64}", agent_id):
                raise ValueError("Invalid agent ID format.")

            # L'identifiant nomme des dossiers : "NUL" est réservé par Windows.
            if not is_valid_filename(agent_id):
                raise ValueError("Reserved agent ID.")

            if not isinstance(token, str):
                raise ValueError("Invalid authentication token.")

            if not hmac.compare_digest(token, SHARED_TOKEN):
                raise PermissionError("Authentication failed.")

            if self.sessions.get_session(agent_id):
                raise ValueError("Agent ID already connected.")

            now = datetime.now(UTC).isoformat()

            session = AgentSession(
                agent_id=agent_id,
                reader=reader,
                writer=writer,
                connected_at=now,
                address=str(address),
                system_info=self.validate_system_info(hello.get("system_info", {})),
                # Jamais lu à la connexion : exige l'accord local.
                network_info={},
                last_seen=now,
                last_activity=now,
                last_heartbeat=now,
                session_id=uuid.uuid4().hex,
            )

            if not self.sessions.add_session(agent_id, session):
                raise ConnectionError("Maximum number of agents reached.")

            registered = True
            self.loop = asyncio.get_running_loop()

            await self._send_session_message(
                session,
                {
                    "type": "WELCOME",
                    "status": "success",
                    "agent_id": agent_id,
                    "session_id": session.session_id,
                },
            )

            logger.info("Agent connected: %s (%s)", agent_id, address)

            await self.handle_agent_messages(session)

        except asyncio.IncompleteReadError:
            logger.info("Connection closed by peer: %s", address)

        except (TimeoutError, ValueError, PermissionError, ConnectionError) as error:
            logger.warning("Connection rejected from %s: %s", address, error)

        except Exception:
            logger.exception("Unexpected error while handling %s", address)

        finally:
            if session is not None:
                self.transfer_manager.abort_session(session.session_id)
                self.remote_operations.close_session(session)

                self.permission_manager.revoke_session(
                    session.agent_id,
                    session.session_id,
                )

            if registered:
                self.sessions.remove_session(agent_id)

            writer.close()

            try:
                await writer.wait_closed()
            except Exception:
                pass

            # Une connexion rejetée n'est pas la déconnexion d'un agent.
            if registered:
                logger.info("Agent disconnected: %s", agent_id)

    async def handle_agent_messages(self, session):
        receive_task = asyncio.create_task(receive_message(session.reader))

        try:
            while True:
                done, _ = await asyncio.wait(
                    {receive_task},
                    timeout=5,
                    return_when=asyncio.FIRST_COMPLETED,
                )

                if not done:
                    last_heartbeat = datetime.fromisoformat(session.last_heartbeat)

                    elapsed = (datetime.now(UTC) - last_heartbeat).total_seconds()

                    if elapsed >= HEARTBEAT_TIMEOUT:
                        if session.status == "Connected":
                            self.sessions.update_status(
                                session.agent_id,
                                "Unresponsive",
                            )
                            logger.warning(
                                "Agent unresponsive: %s",
                                session.agent_id,
                            )

                    if elapsed >= HEARTBEAT_TIMEOUT + DISCONNECT_GRACE_PERIOD:
                        self.sessions.update_status(
                            session.agent_id,
                            "Disconnected",
                        )
                        logger.warning(
                            "Agent disconnected after timeout: %s",
                            session.agent_id,
                        )
                        return

                    continue

                message = receive_task.result()

                if not isinstance(message, dict):
                    raise ValueError("Invalid agent message.")

                message_type = message.get("type")

                if message_type == MESSAGE_HEARTBEAT:
                    self.sessions.update_activity(
                        session.agent_id,
                        heartbeat=True,
                    )

                    await self._send_session_message(
                        session,
                        {
                            "type": MESSAGE_HEARTBEAT_ACK,
                            "agent_id": session.agent_id,
                        },
                    )

                elif message_type == MESSAGE_TRANSFER_REQUEST:
                    await self._handle_transfer_request(session, message)

                elif message_type == MESSAGE_TRANSFER_CONFIRMATION:
                    await self._handle_transfer_confirmation(session, message)

                elif message_type == MESSAGE_TRANSFER_DATA:
                    await self._handle_transfer_data(session, message)

                elif message_type == MESSAGE_TRANSFER_COMPLETE:
                    await self._handle_transfer_complete(session, message)

                elif message_type == MESSAGE_TRANSFER_CANCEL:
                    await self._handle_transfer_cancel(session, message)

                elif message_type in {
                    MESSAGE_CONSENT_RESPONSE,
                    MESSAGE_DIAGNOSTIC_RESULT,
                    MESSAGE_FILE_PUSH_ACK,
                    MESSAGE_FILE_SEARCH_RESULT,
                    MESSAGE_NETWORK_INFO_RESULT,
                    MESSAGE_CAMERA_SNAPSHOT_RESULT,
                    MESSAGE_SCREEN_CAPTURE_RESULT,
                    MESSAGE_SECURITY_AUDIT_RESULT,
                }:
                    self.remote_operations.handle_reply(session, message)

                elif message_type == MESSAGE_CONSENT_REVOKED:
                    self.remote_operations.handle_consent_revoked(session, message)

                elif message_type == MESSAGE_GOODBYE:
                    logger.info("Agent sent GOODBYE: %s", session.agent_id)
                    break

                else:
                    logger.warning(
                        "Unsupported message from agent %s: %s",
                        session.agent_id,
                        sanitize_text(message_type, max_length=64),
                    )
                    raise ValueError("Unsupported message type.")

                receive_task = asyncio.create_task(receive_message(session.reader))

        finally:
            if not receive_task.done():
                receive_task.cancel()

                try:
                    await receive_task
                except asyncio.CancelledError:
                    pass

    async def _handle_transfer_request(self, session, message):
        request_id = None

        try:
            filename = message.get("filename")
            expected_size = message.get("size")
            expected_sha256 = message.get("sha256")

            request = self.transfer_authorization.create_request(
                agent_id=session.agent_id,
                session_id=session.session_id,
                filename=filename,
                expected_size=expected_size,
                expected_sha256=expected_sha256,
            )

            request_id = request.request_id

            await self._send_session_message(
                session,
                {
                    "type": "TRANSFER_REQUESTED",
                    "request_id": request_id,
                    "status": "Pending",
                    "filename": request.filename,
                },
            )

            logger.info(
                "Transfer request created: %s from %s",
                request_id,
                session.agent_id,
            )

        except (ValueError, PermissionError) as error:
            await self._send_transfer_result(
                session,
                request_id,
                False,
                str(error),
            )

    async def _handle_transfer_confirmation(self, session, message):
        request_id = message.get("request_id")
        request = None
        transfer_id = None

        try:
            request = self.transfer_authorization.get_request(request_id)

            if request is None:
                raise ValueError("Unknown transfer request.")

            if request.agent_id != session.agent_id:
                raise PermissionError("Wrong agent.")

            if request.session_id != session.session_id:
                raise PermissionError("Wrong session.")

            self.transfer_authorization.consume(
                request_id=request_id,
                agent_id=session.agent_id,
                session_id=session.session_id,
                filename=message.get("filename"),
                expected_size=message.get("size"),
                expected_sha256=message.get("sha256"),
                client_confirmed=True,
            )

            transfer_id = self.transfer_manager.start_upload(request)

        except (
            ValueError,
            PermissionError,
            TimeoutError,
            OSError,
            RuntimeError,
        ) as error:
            # Nettoyage éventuel si un transfert a été créé.
            if transfer_id is not None:
                self.transfer_manager.abort_upload(transfer_id)

            # Une autorisation consommée qui n'a pas pu
            # initialiser son transfert devient Failed.
            if request is not None and request.status == "Consumed":
                try:
                    self.transfer_authorization.fail(
                        request_id=request.request_id,
                        agent_id=session.agent_id,
                        session_id=session.session_id,
                    )
                except ValueError, PermissionError:
                    logger.exception(
                        "Could not mark transfer request as failed: %s",
                        request_id,
                    )

            await self._send_transfer_result(
                session,
                request_id,
                False,
                str(error),
            )
            return

        await self._send_session_message(
            session,
            {
                "type": MESSAGE_TRANSFER_READY,
                "request_id": request_id,
                "transfer_id": transfer_id,
                "chunk_size": MAX_TRANSFER_CHUNK_SIZE,
            },
        )

        logger.info(
            "Transfer authorized and ready: %s",
            transfer_id,
        )

    def _get_owned_transfer(self, session, transfer_id):
        if not isinstance(transfer_id, str):
            raise ValueError("Invalid transfer ID.")

        transfer = self.transfer_manager.active_transfers.get(transfer_id)

        if transfer is None:
            raise ValueError("Unknown transfer.")

        if (
            transfer.agent_id != session.agent_id
            or transfer.session_id != session.session_id
        ):
            raise PermissionError("Transfer does not belong to this session.")

        return transfer

    async def _handle_transfer_data(self, session, message):
        transfer_id = message.get("transfer_id")
        owned_transfer = None

        try:
            # On vérifie d'abord que le transfert appartient
            # réellement à cette session.
            owned_transfer = self._get_owned_transfer(
                session,
                transfer_id,
            )

            encoded_data = message.get("data")

            if not isinstance(encoded_data, str):
                raise ValueError("Invalid transfer data.")

            try:
                chunk = base64.b64decode(
                    encoded_data.encode("ascii"),
                    validate=True,
                )
            except (
                ValueError,
                UnicodeEncodeError,
                binascii.Error,
            ) as error:
                raise ValueError("Invalid Base64 data.") from error

            if not chunk or len(chunk) > MAX_TRANSFER_CHUNK_SIZE:
                raise ValueError("Invalid chunk size.")

            self.transfer_manager.write_chunk(
                transfer_id,
                chunk,
            )

        except (ValueError, PermissionError) as error:
            # On ne supprime jamais un transfert dont
            # la propriété n'a pas été vérifiée.
            if owned_transfer is not None:
                self.transfer_manager.abort_upload(transfer_id)

            response_id = (
                owned_transfer.request_id
                if owned_transfer is not None
                else transfer_id
                if isinstance(transfer_id, str)
                else None
            )

            await self._send_transfer_result(
                session,
                response_id,
                False,
                str(error),
            )

    async def _handle_transfer_complete(self, session, message):
        transfer_id = message.get("transfer_id")
        transfer = None

        try:
            transfer = self._get_owned_transfer(
                session,
                transfer_id,
            )

            result = self.transfer_manager.finalize_upload(transfer_id)

            await self._send_session_message(
                session,
                {
                    "type": MESSAGE_TRANSFER_RESULT,
                    "request_id": result["request_id"],
                    "transfer_id": result["transfer_id"],
                    "success": True,
                    "filename": result["filename"],
                    "size": result["size"],
                    "sha256": result["sha256"],
                },
            )

            logger.info(
                "Transfer completed: %s (%s bytes)",
                result["filename"],
                result["size"],
            )

        except (ValueError, PermissionError, OSError, RuntimeError) as error:
            response_id = (
                transfer.request_id
                if transfer is not None
                else transfer_id
                if isinstance(transfer_id, str)
                else None
            )

            await self._send_transfer_result(
                session,
                response_id,
                False,
                str(error),
            )

    async def _handle_transfer_cancel(self, session, message):
        request_id = message.get("request_id")
        transfer_id = message.get("transfer_id")

        # Cas 1 : annulation d'une demande Pending ou Approved.
        if request_id is not None and transfer_id is None:
            try:
                if not isinstance(request_id, str):
                    raise ValueError("Invalid request ID.")

                self.transfer_authorization.cancel(
                    request_id=request_id,
                    agent_id=session.agent_id,
                    session_id=session.session_id,
                )

                await self._send_transfer_result(
                    session,
                    request_id,
                    False,
                    "Transfer request cancelled.",
                )

                logger.info(
                    "Transfer request cancelled: %s (%s)",
                    request_id,
                    session.agent_id,
                )

            except (ValueError, PermissionError, TimeoutError) as error:
                await self._send_transfer_result(
                    session,
                    request_id if isinstance(request_id, str) else None,
                    False,
                    str(error),
                )

            return

        # Cas 2 : annulation d'un transfert déjà commencé.
        if transfer_id is not None and request_id is None:
            try:
                transfer = self._get_owned_transfer(
                    session,
                    transfer_id,
                )

                original_request_id = transfer.request_id

                self.transfer_manager.abort_upload(transfer_id)

                await self._send_transfer_result(
                    session,
                    original_request_id,
                    False,
                    "Transfer cancelled.",
                )

                logger.info(
                    "Active transfer cancelled: %s",
                    transfer_id,
                )

            except (ValueError, PermissionError) as error:
                await self._send_transfer_result(
                    session,
                    transfer_id if isinstance(transfer_id, str) else None,
                    False,
                    str(error),
                )

            return

        # Cas 3 : message ambigu ou incomplet.
        await self._send_transfer_result(
            session,
            None,
            False,
            "Cancellation requires exactly one valid identifier.",
        )

        logger.warning(
            "Invalid transfer cancellation message from %s",
            session.agent_id,
        )

    async def stop(self):
        if self.server:
            self.server.close()
            await self.server.wait_closed()

        self.transfer_manager.abort_all()

        for agent_id, session in list(self.sessions.list_sessions().items()):
            session.writer.close()

            self.transfer_manager.abort_session(session.session_id)
            self.remote_operations.close_session(session)

            self.permission_manager.revoke_session(
                session.agent_id,
                session.session_id,
            )

            self.sessions.remove_session(agent_id)

        logger.info("PRAS server stopped.")
