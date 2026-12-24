"""Conservation des rapports d'audit de sécurité."""

import json
import uuid
from datetime import UTC, datetime
from pathlib import Path

MAX_REPORTS_PER_AGENT = 10


class AuditReportStore:
    def __init__(self, root, keep=MAX_REPORTS_PER_AGENT):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self._keep = keep

    def save(self, session, checks):
        """Enregistre un rapport validé et supprime les plus anciens."""

        created_at = datetime.now(UTC)
        directory = self.root / session.agent_id

        if directory.resolve().parent != self.root:
            raise ValueError("Répertoire de rapport invalide.")

        directory.mkdir(exist_ok=True)

        content = json.dumps(
            {
                "agent_id": session.agent_id,
                "session_id": session.session_id,
                "hostname": session.system_info.get("hostname", "Unknown"),
                "created_at": created_at.isoformat(),
                "checks": checks,
            },
            ensure_ascii=False,
            indent=2,
        )

        # Le nom commence par la date : l'ordre alphabétique est chronologique.
        name = f"audit-{created_at:%Y%m%dT%H%M%S%f}Z-{uuid.uuid4().hex[:8]}"
        temporary = directory / f"{name}.tmp"
        path = directory / f"{name}.json"

        # Un arrêt brutal ne laisse jamais de rapport tronqué.
        temporary.write_text(content, encoding="utf-8")
        temporary.replace(path)

        for old in sorted(directory.glob("audit-*.json"))[: -self._keep]:
            old.unlink(missing_ok=True)

        return path
