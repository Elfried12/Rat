from datetime import UTC, datetime


class SessionManager:
    def __init__(self, max_agents=10):
        self.sessions = {}
        self.max_agents = max_agents

    @staticmethod
    def _now():
        return datetime.now(UTC).isoformat()

    def add_session(self, agent_id, session):
        if len(self.sessions) >= self.max_agents:
            return False

        if agent_id in self.sessions:
            return False

        now = self._now()

        # Initialisation des informations de session
        if hasattr(session, "status"):
            session.status = "Connected"

        if hasattr(session, "last_seen"):
            session.last_seen = now

        if hasattr(session, "last_activity"):
            session.last_activity = now

        if hasattr(session, "last_heartbeat"):
            session.last_heartbeat = now

        self.sessions[agent_id] = session
        return True

    def remove_session(self, agent_id):
        session = self.sessions.pop(agent_id, None)

        if session is not None and hasattr(session, "status"):
            session.status = "Disconnected"

        return session

    def get_session(self, agent_id):
        return self.sessions.get(agent_id)

    def list_sessions(self):
        return self.sessions.copy()

    def update_activity(self, agent_id, heartbeat=False):
        session = self.get_session(agent_id)

        if session is None:
            return False

        now = self._now()

        if hasattr(session, "last_seen"):
            session.last_seen = now

        if hasattr(session, "last_activity"):
            session.last_activity = now

        if heartbeat and hasattr(session, "last_heartbeat"):
            session.last_heartbeat = now

        if hasattr(session, "status"):
            session.status = "Connected"

        return True

    def update_status(self, agent_id, status):
        session = self.get_session(agent_id)

        if session is None:
            return False

        allowed_statuses = {"Connected", "Unresponsive", "Disconnected"}

        if status not in allowed_statuses:
            return False

        if hasattr(session, "status"):
            session.status = status

        return True

    def count(self):
        return len(self.sessions)
