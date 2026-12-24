import os
import platform
import socket
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
CLIENT_LOG_DIR = BASE_DIR / "logs"
CLIENT_LOG_FILE = CLIENT_LOG_DIR / "client.log"
SERVER_HOST = os.getenv("PRAS_SERVER_HOST", "127.0.0.1")
SERVER_PORT = int(os.getenv("PRAS_SERVER_PORT", "8888"))

AGENT_ID = os.getenv("PRAS_AGENT_ID", "AGENT_001")

SHARED_TOKEN = os.getenv("PRAS_SHARED_TOKEN")

# Destinations que les diagnostics réseau peuvent viser depuis ce poste.
# Liste fixée ici, côté client : le serveur ne peut pas l'élargir.
DIAGNOSTIC_DESTINATIONS = [
    "127.0.0.1",
    SERVER_HOST,
    *(
        destination.strip()
        for destination in os.getenv("PRAS_DIAGNOSTIC_DESTINATIONS", "").split(",")
        if destination.strip()
    ),
]

CERTIFICATE_FILE = BASE_DIR.parent / "certificates" / "server.crt"

HEARTBEAT_INTERVAL = 20
RECONNECT_DELAY = 5
HOSTNAME = socket.gethostname()
OPERATING_SYSTEM = platform.system()
OS_VERSION = platform.version()
ARCHITECTURE = platform.machine()

CLIENT_TRANSFER_ROOT = (
    Path(__file__).resolve().parents[2] / "storage" / "client_transfers"
)

# Fichiers reçus de l'opérateur, séparés de ceux que le client peut envoyer
RECEIVED_ROOT = Path(__file__).resolve().parents[2] / "storage" / "client_received"

MAX_TRANSFER_SIZE = 10 * 1024 * 1024
TRANSFER_CHUNK_SIZE = 64 * 1024

CLIENT_TRANSFER_ROOT.mkdir(parents=True, exist_ok=True)
RECEIVED_ROOT.mkdir(parents=True, exist_ok=True)

# Aperçus de capture d'écran, supprimés après la décision de l'utilisateur
CAPTURE_PREVIEW_ROOT = (
    Path(__file__).resolve().parents[2] / "storage" / "capture_previews"
)

# Dossiers où l'opérateur peut chercher des fichiers, avec accord local.
# Liste fixée ici, côté client. Séparateur : ";" sous Windows, ":" ailleurs.
SEARCH_DIRECTORIES = [
    CLIENT_TRANSFER_ROOT,
    RECEIVED_ROOT,
    *(
        directory.strip()
        for directory in os.getenv("PRAS_SEARCH_DIRECTORIES", "").split(os.pathsep)
        if directory.strip()
    ),
]
