import pytest

from client.services.consent_manager import LocalConsentManager
from shared.protocol import CONSENT_REQUEST_TIMEOUT, PERMISSION_DURATION

PERMISSION = "network.read"


@pytest.fixture
def clock():
    return [1000.0]


@pytest.fixture
def consents(clock):
    return LocalConsentManager(clock=lambda: clock[0])


def add_request(consents, request_id="REQ_1", **overrides):
    return consents.add_request(
        {"request_id": request_id, "permission": PERMISSION, "reason": "", **overrides}
    )


def test_a_request_alone_allows_nothing(consents):
    add_request(consents)

    assert consents.is_allowed(PERMISSION) is False


def test_acceptance_allows_until_expiration(consents, clock):
    consents.accept(add_request(consents).number)
    assert consents.is_allowed(PERMISSION) is True

    clock[0] += PERMISSION_DURATION
    assert consents.is_allowed(PERMISSION) is False


def test_refusal_allows_nothing_and_is_final(consents):
    number = add_request(consents).number
    consents.refuse(number)

    with pytest.raises(ValueError):
        consents.accept(number)

    assert consents.is_allowed(PERMISSION) is False


def test_expired_request_cannot_be_accepted(consents, clock):
    number = add_request(consents).number
    clock[0] += CONSENT_REQUEST_TIMEOUT

    with pytest.raises(ValueError):
        consents.accept(number)


def test_numbers_are_never_reused(consents):
    first = add_request(consents)
    consents.clear()

    assert add_request(consents, "REQ_2").number > first.number


@pytest.mark.parametrize("permission", ["camera.snapshot", "inconnue", None, ["x"]])
def test_unsupported_permission_is_never_presented(consents, permission):
    with pytest.raises(PermissionError):
        add_request(consents, permission=permission)

    assert consents.pending_requests() == []


def test_duplicate_request_is_rejected(consents):
    add_request(consents)

    with pytest.raises(PermissionError):
        add_request(consents, "REQ_2")


def test_operator_reason_is_safe_to_display(consents):
    request = add_request(consents, reason="panne\x1b[2J" + "A" * 500)

    assert request.reason.isprintable()
    assert len(request.reason) == 200


def test_revoke_and_clear_remove_consent(consents):
    consents.accept(add_request(consents).number)
    assert consents.revoke(PERMISSION) is True
    assert consents.revoke(PERMISSION) is False

    consents.accept(add_request(consents, "REQ_2").number)
    consents.clear()
    assert consents.is_allowed(PERMISSION) is False
