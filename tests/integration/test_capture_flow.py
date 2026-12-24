"""Capture d'écran et photo de bout en bout : vrai serveur, vrai client, TLS."""

import pytest
from PIL import Image

from client.modules import camera, image_capture, screenshot


@pytest.fixture(params=["screenshot", "photo"])
def command(request):
    """Chaque scénario est joué pour l'écran, puis pour la caméra."""

    return request.param


@pytest.fixture
def request_type(command):
    return {
        "screenshot": "SCREEN_CAPTURE_REQUEST",
        "photo": "CAMERA_SNAPSHOT_REQUEST",
    }[command]


@pytest.fixture
def grabbed(monkeypatch):
    """Remplace l'écran et la caméra ; compte les images prises."""

    images = []

    def grab():
        images.append(1)
        return Image.new("RGB", (640, 480), "navy")

    monkeypatch.setattr(image_capture, "CAPTURE_DELAY", 0)
    monkeypatch.setattr(image_capture, "open_preview", lambda path: False)
    monkeypatch.setattr(screenshot, "grab_screen", grab)
    monkeypatch.setattr(camera, "take_photo", grab)
    return images


@pytest.fixture
def image_request(lab, wait_until, command):
    _, client, _, handler = lab

    async def run(approved):
        await handler.execute(f"{command} message d'erreur")
        await wait_until(client.consents.pending_requests)
        request = client.consents.pending_requests()[0]
        assert request.reason == "message d'erreur"
        await client._answer_consent(str(request.number), approved=approved)

    return run


@pytest.fixture
def wait_done(lab, wait_until):
    async def run():
        await wait_until(lambda: not lab[0].remote_operations._running)

    return run


def saved(server):
    return list(server.remote_operations._captures.root.rglob("*.*"))


async def test_image_is_sent_only_after_share(
    command, lab, grabbed, image_request, wait_until, wait_done
):
    server, client, _, _ = lab

    await image_request(approved=True)
    await wait_until(lambda: client.capturer.awaiting_decision)
    (preview,) = client.capturer.root.iterdir()
    content = preview.read_bytes()
    assert saved(server) == []

    client._decide_capture(share=True)
    await wait_done()

    (path,) = saved(server)
    assert path.read_bytes() == content
    assert path.name.startswith("photo-" if command == "photo" else "capture-")
    assert list(client.capturer.root.iterdir()) == []
    assert client.consents.active_permissions() == {}


async def test_discarded_image_never_leaves_the_client(
    lab, grabbed, image_request, wait_until, wait_done, capsys
):
    server, client, _, _ = lab

    await image_request(approved=True)
    await wait_until(lambda: client.capturer.awaiting_decision)
    client._decide_capture(share=False)
    await wait_done()

    assert saved(server) == []
    assert "image non partagée" in capsys.readouterr().out


async def test_refusal_captures_nothing(lab, grabbed, image_request, wait_done):
    await image_request(approved=False)
    await wait_done()

    assert grabbed == []


async def test_heartbeats_continue_while_user_decides(
    lab, grabbed, image_request, wait_until, wait_done
):
    """Les autres messages du serveur restent traités pendant la décision."""

    _, client, _, _ = lab

    await image_request(approved=True)
    await wait_until(lambda: client.capturer.awaiting_decision)
    await client.control_queue.join()

    client._decide_capture(share=False)
    await wait_done()


async def test_second_capture_is_rejected_meanwhile(
    request_type, lab, grabbed, image_request, wait_until, wait_done
):
    _, client, _, _ = lab

    await image_request(approved=True)
    await wait_until(lambda: client.capturer.awaiting_decision)
    await client._start_image_capture(
        {"type": request_type, "request_id": "R2", "operation_id": "OP2"}
    )
    assert len(grabbed) == 1

    client._decide_capture(share=False)
    await wait_done()


async def test_server_cannot_capture_without_consent(request_type, lab, grabbed):
    _, client, _, _ = lab

    await client._start_image_capture(
        {"type": request_type, "request_id": "R1", "operation_id": "OP1"}
    )
    await client.capture_task

    assert grabbed == []


async def test_disconnection_deletes_the_preview(
    lab, grabbed, image_request, wait_until, wait_done
):
    server, client, _, _ = lab

    await image_request(approved=True)
    await wait_until(lambda: client.capturer.awaiting_decision)
    await client._close_connection()
    await wait_done()

    assert list(client.capturer.root.iterdir()) == []
    assert saved(server) == []


async def test_unavailable_camera_is_explained(
    lab, grabbed, wait_until, wait_done, monkeypatch, capsys
):
    server, client, _, handler = lab

    def no_camera():
        raise camera.CameraUnavailableError("Aucune caméra utilisable.")

    monkeypatch.setattr(camera, "take_photo", no_camera)

    await handler.execute("photo")
    await wait_until(client.consents.pending_requests)
    request = client.consents.pending_requests()[0]
    assert "ACTIVER LA CAMÉRA" in request.description
    await client._answer_consent(str(request.number), approved=True)
    await wait_done()

    assert saved(server) == []
    assert "aucune caméra utilisable sur le poste" in capsys.readouterr().out


async def test_screen_consent_does_not_open_the_camera(
    lab, grabbed, wait_until, wait_done
):
    """Un accord pour l'écran ne vaut pas pour la caméra."""

    _, client, _, handler = lab

    await handler.execute("screenshot")
    await wait_until(client.consents.pending_requests)
    request = client.consents.pending_requests()[0]
    client.consents.accept(request.number)

    await client._start_image_capture(
        {
            "type": "CAMERA_SNAPSHOT_REQUEST",
            "request_id": "R1",
            "operation_id": request.operation_id,
        }
    )
    await client.capture_task

    assert grabbed == []
