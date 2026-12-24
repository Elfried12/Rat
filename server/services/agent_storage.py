"""Enregistrement borné de fichiers reçus d'un agent."""

import uuid
from datetime import UTC, datetime
from pathlib import Path


class AgentStorage:
    """Conserve les fichiers les plus récents de chaque agent."""

    def __init__(self, root, prefix, extension, keep):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self._prefix = prefix
        self._extension = extension
        self._keep = keep

    def save(self, agent_id, content):
        """Enregistre `content` (octets) et supprime les plus anciens."""

        directory = self.root / agent_id

        if directory.resolve().parent != self.root:
            raise ValueError("Répertoire d'agent invalide.")

        directory.mkdir(exist_ok=True)

        # Le nom commence par la date : l'ordre alphabétique est chronologique.
        now = datetime.now(UTC)
        name = f"{self._prefix}-{now:%Y%m%dT%H%M%S%f}Z-{uuid.uuid4().hex[:8]}"
        temporary = directory / f"{name}.tmp"
        path = directory / f"{name}.{self._extension}"

        # Un arrêt brutal ne laisse jamais de fichier tronqué.
        temporary.write_bytes(content)
        temporary.replace(path)

        pattern = f"{self._prefix}-*.{self._extension}"

        for old in sorted(directory.glob(pattern))[: -self._keep]:
            old.unlink(missing_ok=True)

        return path
