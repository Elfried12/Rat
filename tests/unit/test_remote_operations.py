import asyncio
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from server.services import remote_operations
from server.services.permission_manager import PermissionManager
from server.services.remote_operations import RemoteOperations

NETWORK_INFO = {"hostname": "PC", "interfaces": []}


class Lab:
    """Serveur réduit aux opérations, face à un agent simulé."""

    def __init__(self):
        self.session = SimpleNamespace(
            agent_id="AGENT_001",
            session_id="SESSION_001",
            network_info={},
            network_info_at=None,
        )
        self.sent = []
        self.answers = {}
        self.permissions = PermissionManager()
        self.sessions = MagicMock()
        self.sessions.get_session.return_value = self.session
        self.operations = RemoteOperations(
            permission_manager=self.permissions,
            sessions=self.sessions,
            send=self.send,
            validate_network_info=lambda data: data,
            display_network_info=MagicMock(),
            notify=MagicMock(),
        )

    async def send(self, session, message):
        self.sent.append(message)
        answer = self.answers.get(message["type"])

        if answer is not None:
            answer(message)

    def reply(self, reply_type, session=None, **fields):
        def answer(message):
            self.operations.handle_reply(
                session or self.session,
                {"type": reply_type, "request_id": message["request_id"], **fields},
            )

        return answer

    def accept_everything(self):
        self.answers = {
            "CONSENT_REQUEST": self.reply("CONSENT_RESPONSE", approved=True),
            "NETWORK_INFO_REQUEST": self.reply(
                "NETWORK_INFO_RESULT", network_info=NETWORK_INFO
            ),
        }

    @property
    def sent_types(self):
        return [message["type"] for message in self.sent]


@pytest.fixture
def lab():
    return Lab()


@pytest.fixture
def short_timeouts(monkeypatch):
    monkeypatch.setattr(remote_operations, "CONSENT_REQUEST_TIMEOUT", 0.02)
    monkeypatch.setattr(remote_operations, "CONSENT_REPLY_MARGIN", 0)
    monkeypatch.setattr(remote_operations, "NETWORK_INFO_TIMEOUT", 0.02)


async def test_consent_then_read(lab):
    lab.accept_everything()

    assert await lab.operations.read_network(lab.session, "panne wifi") is True

    assert lab.sent_types == ["CONSENT_REQUEST", "NETWORK_INFO_REQUEST"]
    assert lab.sent[0]["reason"] == "panne wifi"
    assert lab.session.network_info == NETWORK_INFO
    assert lab.session.network_info_at is not None


async def test_active_grant_is_reused_without_new_request(lab):
    lab.accept_everything()

    await lab.operations.read_network(lab.session)
    await lab.operations.read_network(lab.session)

    assert lab.sent_types.count("CONSENT_REQUEST") == 1
    assert lab.sent_types.count("NETWORK_INFO_REQUEST") == 2


@pytest.mark.parametrize("approved", [False, None, "true", 1])
async def test_anything_but_true_is_a_refusal(lab, approved):
    lab.accept_everything()
    lab.answers["CONSENT_REQUEST"] = lab.reply("CONSENT_RESPONSE", approved=approved)

    assert await lab.operations.read_network(lab.session) is False

    assert lab.sent_types == ["CONSENT_REQUEST"]
    assert lab.permissions.list_active() == []


async def test_silence_is_a_refusal(lab, short_timeouts):
    assert await lab.operations.read_network(lab.session) is False

    assert lab.sent_types == ["CONSENT_REQUEST"]
    assert lab.permissions.list_active() == []


async def test_other_session_cannot_answer(lab, short_timeouts):
    intruder = SimpleNamespace(agent_id="AGENT_002", session_id="SESSION_002")
    lab.answers["CONSENT_REQUEST"] = lab.reply(
        "CONSENT_RESPONSE", session=intruder, approved=True
    )

    assert await lab.operations.read_network(lab.session) is False
    assert lab.permissions.list_active() == []


async def test_reply_of_wrong_type_is_ignored(lab, short_timeouts):
    lab.answers["CONSENT_REQUEST"] = lab.reply("NETWORK_INFO_RESULT", approved=True)

    assert await lab.operations.read_network(lab.session) is False
    assert lab.permissions.list_active() == []


async def test_replayed_consent_is_ignored(lab):
    lab.accept_everything()
    await lab.operations.read_network(lab.session)
    lab.permissions.revoke_session("AGENT_001", "SESSION_001")

    lab.reply("CONSENT_RESPONSE", approved=True)(lab.sent[0])

    assert lab.permissions.list_active() == []


async def test_disconnection_during_request_grants_nothing(lab):
    lab.answers["CONSENT_REQUEST"] = lambda _: lab.operations.close_session(lab.session)

    assert await lab.operations.read_network(lab.session) is False
    assert lab.permissions.list_active() == []


async def test_session_replaced_after_acceptance_grants_nothing(lab):
    lab.accept_everything()
    lab.sessions.get_session.return_value = object()

    assert await lab.operations.read_network(lab.session) is False
    assert lab.permissions.list_active() == []


async def test_data_is_discarded_if_consent_is_withdrawn_meanwhile(lab):
    lab.accept_everything()
    send_data = lab.answers["NETWORK_INFO_REQUEST"]

    def withdraw_then_send(message):
        lab.operations.handle_consent_revoked(
            lab.session, {"permission": "network.read"}
        )
        send_data(message)

    lab.answers["NETWORK_INFO_REQUEST"] = withdraw_then_send

    assert await lab.operations.read_network(lab.session) is False
    assert lab.session.network_info == {}


async def test_agent_error_is_reported(lab):
    lab.accept_everything()
    lab.answers["NETWORK_INFO_REQUEST"] = lab.reply(
        "NETWORK_INFO_RESULT", error="collection_failed"
    )

    assert await lab.operations.read_network(lab.session) is False
    assert lab.session.network_info_at is None


async def test_only_one_read_at_a_time(lab):
    assert lab.operations.start_network_read(lab.session) is True
    assert lab.operations.start_network_read(lab.session) is False

    await asyncio.sleep(0)
    task = lab.operations._running["SESSION_001"]
    lab.operations.close_session(lab.session)
    await task

    lab.accept_everything()
    assert lab.operations.start_network_read(lab.session) is True
    await lab.operations._running["SESSION_001"]


@pytest.mark.parametrize("permission", [None, "inconnue", ["x"]])
async def test_invalid_revocation_is_harmless(lab, permission):
    lab.operations.handle_consent_revoked(lab.session, {"permission": permission})


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        ("destination_not_allowed", "destination_not_allowed"),
        (None, "local user"),
        ("texte\x1b libre", "local user"),
    ],
)
async def test_log_tells_who_refused(lab, monkeypatch, error, expected):
    logger = MagicMock()
    monkeypatch.setattr(remote_operations, "logger", logger)
    lab.answers["CONSENT_REQUEST"] = lab.reply(
        "CONSENT_RESPONSE", approved=False, error=error
    )

    await lab.operations.read_network(lab.session)

    assert logger.warning.call_args.args[-1] == expected
