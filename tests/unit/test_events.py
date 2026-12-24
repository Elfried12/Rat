import pytest

from server.services.events import MAX_EVENTS, ServerEvents


@pytest.fixture
def events():
    return ServerEvents()


def test_emit_assigns_increasing_ids(events):
    assert events.latest_id == 0
    events.emit("un")
    events.emit("deux")
    assert events.latest_id == 2
    assert [e["id"] for e in events.since(0)] == [1, 2]


def test_since_returns_only_newer_events(events):
    for text in ("a", "b", "c"):
        events.emit(text)

    assert [e["text"] for e in events.since(2)] == ["c"]
    assert events.since(99) == []


@pytest.mark.parametrize("after", [None, "x", -5])
def test_since_tolerates_bad_cursor(events, after):
    events.emit("a")
    assert len(events.since(after)) == 1


@pytest.mark.parametrize(
    ("text", "level"),
    [("[+] fait", "ok"), ("[!] souci", "warn"), ("information", "info")],
)
def test_level_is_inferred(events, text, level):
    events.emit(text)
    assert events.since(0)[0]["level"] == level


def test_multiline_and_control_text_is_collapsed(events):
    events.emit("ligne\n\tsuite\x1b[2J")
    text = events.since(0)[0]["text"]
    assert "\n" not in text and "\x1b" not in text
    assert "ligne suite" in text


def test_capacity_is_bounded(events):
    for number in range(MAX_EVENTS + 50):
        events.emit(str(number))

    kept = events.since(0)
    assert len(kept) == MAX_EVENTS
    assert kept[-1]["id"] == MAX_EVENTS + 50
