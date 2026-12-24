"""Conservation des rapports d'audit de sécurité."""

import json
from datetime import UTC, datetime

from server.services.agent_storage import AgentStorage

MAX_REPORTS_PER_AGENT = 10


class AuditReportStore:
    def __init__(self, root, keep=MAX_REPORTS_PER_AGENT):
        self._storage = AgentStorage(root, "audit", "json", keep)
        self.root = self._storage.root

    def save(self, session, checks):
        """Enregistre un rapport validé et supprime les plus anciens."""

        content = json.dumps(
            {
                "agent_id": session.agent_id,
                "session_id": session.session_id,
                "hostname": session.system_info.get("hostname", "Unknown"),
                "created_at": datetime.now(UTC).isoformat(),
                "checks": checks,
            },
            ensure_ascii=False,
            indent=2,
        )
        return self._storage.save(session.agent_id, content.encode("utf-8"))
