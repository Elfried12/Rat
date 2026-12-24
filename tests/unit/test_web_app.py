from types import SimpleNamespace

import pytest

from server.web import app

# --- Sûreté des chemins (lecture de fichiers enregistrés)


@pytest.fixture
def store(tmp_path):
    root = tmp_path / "captures"
    agent = root / "AGENT_001"
    agent.mkdir(parents=True)
    (agent / "capture-1.jpg").write_bytes(b"image")
    return root


def test_stored_file_accepts_a_real_file(store):
    path = app._stored_file(store, "AGENT_001", "capture-1.jpg", ".jpg")
    assert path is not None and path.read_bytes() == b"image"


@pytest.mark.parametrize(
    ("agent_id", "name"),
    [
        ("AGENT_001", "../AGENT_001/capture-1.jpg"),
        ("AGENT_001", "capture-1.png"),
        ("AGENT_001", "absent.jpg"),
        ("..", "capture-1.jpg"),
        ("AGENT_001", "sub/capture-1.jpg"),
        ("AGENT_001", "capture-1.jpg\x00"),
    ],
)
def test_stored_file_refuses_anything_else(store, agent_id, name):
    assert app._stored_file(store, agent_id, name, ".jpg") is None


# --- Aiguillage des opérations


@pytest.fixture
def operations():
    calls = []

    def record(name, result=True):
        def method(*args):
            calls.append((name, args))
            return result

        return method

    return SimpleNamespace(
        calls=calls,
        start_network_read=record("network"),
        start_audit=record("audit"),
        start_capture=record("screenshot"),
        start_photo=record("photo"),
        start_diagnostic=record("diagnostic"),
        start_search=record("search"),
        start_push=record("push"),
        busy=record("busy", result=False),
    )


@pytest.fixture
def fake_server(operations):
    return SimpleNamespace(remote_operations=operations)


SESSION = object()


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ({"op": "network", "reason": "r"}, "network"),
        ({"op": "audit"}, "audit"),
        ({"op": "screenshot"}, "screenshot"),
        ({"op": "photo"}, "photo"),
        ({"op": "diagnostic", "diagnostic": "disk", "parameters": {}}, "diagnostic"),
        ({"op": "search", "criteria": {"name": "x"}}, "search"),
        ({"op": "push", "filename": "a.txt"}, "push"),
    ],
)
def test_operation_routes_to_the_right_method(fake_server, body, expected):
    assert app.start_operation(fake_server, SESSION, body) is True
    assert fake_server.remote_operations.calls[-1][0] == expected


@pytest.mark.parametrize(
    "body",
    [
        {"op": "unknown"},
        {},
        {"op": "diagnostic", "diagnostic": "shell", "parameters": {}},
        {"op": "diagnostic", "diagnostic": "ping", "parameters": {"destination": "*"}},
        {"op": "search", "criteria": {}},
        {"op": "push"},
    ],
)
def test_invalid_operation_raises(fake_server, body):
    with pytest.raises(ValueError):
        app.start_operation(fake_server, SESSION, body)


# --- Décision de transfert


class FakeAuthorization:
    def __init__(self, request):
        self.request = request
        self.approved = None

    def get_request(self, request_id):
        return self.request if request_id == "REQ" else None

    def approve(self, request_id, operator_confirmed):
        self.approved = True
        self.request.status = "Approved"

    def deny(self, request_id, operator_confirmed):
        self.approved = False
        self.request.status = "Denied"


def make_server(status="Pending", session_present=True, schedule=True):
    request = SimpleNamespace(
        request_id="REQ", agent_id="A", session_id="S", status=status
    )
    session = SimpleNamespace(session_id="S") if session_present else None
    return SimpleNamespace(
        transfer_authorization=FakeAuthorization(request),
        sessions=SimpleNamespace(get_session=lambda agent_id: session),
        schedule_transfer_decision=lambda req, approved: schedule,
    ), request


def test_decision_approves_and_schedules():
    server, request = make_server()
    app.apply_decision(server, "REQ", True)
    assert request.status == "Approved"


def test_decision_unknown_request():
    server, _ = make_server()
    with pytest.raises(LookupError):
        app.apply_decision(server, "AUTRE", True)


def test_decision_refuses_non_pending():
    server, _ = make_server(status="Approved")
    with pytest.raises(ValueError):
        app.apply_decision(server, "REQ", True)


def test_decision_refuses_disconnected_agent():
    server, _ = make_server(session_present=False)
    with pytest.raises(ValueError):
        app.apply_decision(server, "REQ", True)


def test_failed_schedule_resets_approval():
    server, request = make_server(schedule=False)
    with pytest.raises(RuntimeError):
        app.apply_decision(server, "REQ", True)
    assert request.status == "Pending"


# --- Robustesse du démarrage


async def test_start_web_reraises_and_cleans_up_on_bind_failure():
    import socket

    from server.web.app import start_web

    busy = socket.socket()
    busy.bind(("127.0.0.1", 0))
    busy.listen()
    port = busy.getsockname()[1]

    try:
        with pytest.raises(OSError):
            await start_web(object(), "127.0.0.1", port, "jeton")
    finally:
        busy.close()

    # Après un échec, un démarrage sur un port libre fonctionne toujours.
    runner = await start_web(object(), "127.0.0.1", 0, "jeton")
    await runner.cleanup()
