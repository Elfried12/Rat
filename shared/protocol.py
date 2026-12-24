import json
import struct

MAX_MESSAGE_SIZE = 1024 * 1024  # 1 Mo

# Authentification
MESSAGE_HELLO = "HELLO"
MESSAGE_WELCOME = "WELCOME"

# Gestion des sessions
MESSAGE_HEARTBEAT = "HEARTBEAT"
MESSAGE_HEARTBEAT_ACK = "HEARTBEAT_ACK"
MESSAGE_GOODBYE = "GOODBYE"

# Gestion des transferts
MESSAGE_TRANSFER_REQUEST = "TRANSFER_REQUEST"
MESSAGE_TRANSFER_DECISION = "TRANSFER_DECISION"
MESSAGE_TRANSFER_CONFIRMATION = "TRANSFER_CONFIRMATION"
MESSAGE_TRANSFER_READY = "TRANSFER_READY"
MESSAGE_TRANSFER_DATA = "TRANSFER_DATA"
MESSAGE_TRANSFER_COMPLETE = "TRANSFER_COMPLETE"
MESSAGE_TRANSFER_RESULT = "TRANSFER_RESULT"
MESSAGE_TRANSFER_CANCEL = "TRANSFER_CANCEL"

# Consentement local et opérations à la demande
MESSAGE_CONSENT_REQUEST = "CONSENT_REQUEST"
MESSAGE_CONSENT_RESPONSE = "CONSENT_RESPONSE"
MESSAGE_CONSENT_REVOKED = "CONSENT_REVOKED"
MESSAGE_NETWORK_INFO_REQUEST = "NETWORK_INFO_REQUEST"
MESSAGE_NETWORK_INFO_RESULT = "NETWORK_INFO_RESULT"
MESSAGE_DIAGNOSTIC_REQUEST = "DIAGNOSTIC_REQUEST"
MESSAGE_DIAGNOSTIC_RESULT = "DIAGNOSTIC_RESULT"

# Motifs de refus automatique du client
ERROR_DESTINATION_NOT_ALLOWED = "destination_not_allowed"
ERROR_CONSENT_MISSING = "consent_missing"
ERROR_OPERATION_FAILED = "operation_failed"

# Durées en secondes, identiques des deux côtés
CONSENT_REQUEST_TIMEOUT = 60
PERMISSION_DURATION = 300

# Limites des transferts
MAX_TRANSFER_CHUNK_SIZE = 64 * 1024
MAX_TRANSFER_FILENAME_LENGTH = 180


async def receive_message(reader):
    """Reçoit un message JSON encadré par sa taille."""

    header = await reader.readexactly(4)

    message_size = struct.unpack("!I", header)[0]

    if message_size <= 0 or message_size > MAX_MESSAGE_SIZE:
        raise ValueError("Invalid message size.")

    payload = await reader.readexactly(message_size)

    try:
        message = json.loads(payload.decode("utf-8"))

    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError("Invalid JSON message.") from error

    if not isinstance(message, dict):
        raise ValueError("Message must be a JSON object.")

    return message


async def send_message(writer, message):
    """Envoie un message JSON encadré par sa taille."""

    if not isinstance(message, dict):
        raise ValueError("Message must be a dictionary.")

    payload = json.dumps(
        message,
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")

    if not payload or len(payload) > MAX_MESSAGE_SIZE:
        raise ValueError("Message too large or empty.")

    header = struct.pack("!I", len(payload))

    writer.write(header + payload)

    await writer.drain()
