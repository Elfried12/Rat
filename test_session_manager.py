from types import SimpleNamespace

from server.core.session_manager import SessionManager

manager = SessionManager(max_agents=2)

agent = SimpleNamespace(
    status="", last_seen=None, last_activity=None, last_heartbeat=None
)

assert manager.add_session("AGENT_001", agent)
assert not manager.add_session("AGENT_001", agent)

assert manager.update_activity("AGENT_001", heartbeat=True)
assert agent.status == "Connected"
assert agent.last_heartbeat is not None

assert manager.update_status("AGENT_001", "Unresponsive")
assert agent.status == "Unresponsive"

assert manager.remove_session("AGENT_001") is agent
assert manager.count() == 0

print("Tous les tests SessionManager sont réussis.")
