import os
from pathlib import Path

# Répertoire principal du serveur
BASE_DIR = Path(__file__).resolve().parent.parent

# Configuration réseau
HOST = os.getenv("PRAS_HOST", "0.0.0.0")
PORT = int(os.getenv("PRAS_PORT", "8888"))

# Sécurité
SHARED_TOKEN = os.getenv("PRAS_SHARED_TOKEN")

# Configuration TLS
CERTIFICATE_FILE = BASE_DIR.parent / "certificates" / "server.crt"
PRIVATE_KEY_FILE = BASE_DIR.parent / "certificates" / "server.key"

# Configuration des sessions
MAX_AGENTS = 10
CONNECTION_TIMEOUT = 30
HEARTBEAT_TIMEOUT = 45
DISCONNECT_GRACE_PERIOD = 30
# Journalisation
LOG_DIR = BASE_DIR / "logs"
LOG_FILE = LOG_DIR / "server.log"

# Gestion des transferts de fichiers
TRANSFER_ROOT = BASE_DIR.parent / "storage" / "transfers"

# Fichiers que l'opérateur peut envoyer aux agents
OUTGOING_ROOT = BASE_DIR.parent / "storage" / "outgoing"

# Rapports d'audit de sécurité
AUDIT_ROOT = BASE_DIR.parent / "storage" / "audits"

# Captures d'écran partagées par les utilisateurs
CAPTURE_ROOT = BASE_DIR.parent / "storage" / "captures"
MAX_CAPTURES_PER_AGENT = 10

# Interface web de l'opérateur (désactivée tant que PRAS_WEB_TOKEN est absent)
WEB_HOST = os.getenv("PRAS_WEB_HOST", "127.0.0.1")
WEB_PORT = int(os.getenv("PRAS_WEB_PORT", "8080"))
WEB_TOKEN = os.getenv("PRAS_WEB_TOKEN")
WEB_TLS = os.getenv("PRAS_WEB_TLS", "") not in ("", "0", "false", "False")

MAX_TRANSFER_SIZE = 10 * 1024 * 1024  # 10 Mo
TRANSFER_CHUNK_SIZE = 64 * 1024  # 64 Ko

TRANSFER_ROOT.mkdir(parents=True, exist_ok=True)
LOG_DIR.mkdir(parents=True, exist_ok=True)
