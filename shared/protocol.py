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
MESSAGE_FILE_SEARCH_REQUEST = "FILE_SEARCH_REQUEST"
MESSAGE_FILE_SEARCH_RESULT = "FILE_SEARCH_RESULT"
MESSAGE_SECURITY_AUDIT_REQUEST = "SECURITY_AUDIT_REQUEST"
MESSAGE_SECURITY_AUDIT_RESULT = "SECURITY_AUDIT_RESULT"
MESSAGE_SCREEN_CAPTURE_REQUEST = "SCREEN_CAPTURE_REQUEST"
MESSAGE_SCREEN_CAPTURE_RESULT = "SCREEN_CAPTURE_RESULT"
MESSAGE_CAMERA_SNAPSHOT_REQUEST = "CAMERA_SNAPSHOT_REQUEST"
MESSAGE_CAMERA_SNAPSHOT_RESULT = "CAMERA_SNAPSHOT_RESULT"

# Envoi d'un fichier du serveur vers le client
MESSAGE_FILE_PUSH_DATA = "FILE_PUSH_DATA"
MESSAGE_FILE_PUSH_COMPLETE = "FILE_PUSH_COMPLETE"
MESSAGE_FILE_PUSH_ACK = "FILE_PUSH_ACK"
MESSAGE_FILE_PUSH_CANCEL = "FILE_PUSH_CANCEL"

# Motifs d'échec transmis par le client
ERROR_DESTINATION_NOT_ALLOWED = "destination_not_allowed"
ERROR_CONSENT_MISSING = "consent_missing"
ERROR_OPERATION_FAILED = "operation_failed"
ERROR_REQUEST_REJECTED = "request_rejected"
ERROR_TRANSFER_CANCELLED = "transfer_cancelled"
ERROR_INTEGRITY = "integrity_failed"
ERROR_CAPTURE_DECLINED = "capture_declined"
ERROR_CAMERA_UNAVAILABLE = "camera_unavailable"

# Durées en secondes, identiques des deux côtés
CONSENT_REQUEST_TIMEOUT = 60
PERMISSION_DURATION = 300
CAPTURE_DECISION_TIMEOUT = 120

# Une capture tient dans un message : le Base64 ajoute un tiers à sa taille.
MAX_CAPTURE_SIZE = 700 * 1024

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
