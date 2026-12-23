from server.core.session_manager import SessionManager


class ConnectionManager:
    def __init__(self, max_agents=10):
        self.manager = SessionManager(max_agents)

    def add_session(self, agent_id, session):
        return self.manager.add_session(agent_id, session)

    def remove_session(self, agent_id):
        return self.manager.remove_session(agent_id)

    def get_session(self, agent_id):
        return self.manager.get_session(agent_id)

    def list_sessions(self):
        return self.manager.list_sessions()

    def update_activity(self, agent_id, heartbeat=False):
        return self.manager.update_activity(agent_id, heartbeat)

    def update_status(self, agent_id, status):
        return self.manager.update_status(agent_id, status)

    def count(self):
        return self.manager.count()
