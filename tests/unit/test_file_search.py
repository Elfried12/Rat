import os
from datetime import datetime

import pytest

from client.modules import file_search as module
from client.modules.file_search import FileSearcher
from client.services.consent_manager import LocalConsentManager
from shared.file_search import MAX_SEARCH_RESULTS, parse_search, validate_criteria


def create(path, size=10, modified="2026-06-15"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    timestamp = datetime.fromisoformat(f"{modified}T12:00").timestamp()
    os.utime(path, (timestamp, timestamp))


@pytest.fixture
def documents(tmp_path):
    root = tmp_path / "documents"
    create(root / "Rapport annuel.pdf", size=5000, modified="2026-03-10")
    create(root / "projets" / "rapport.txt", size=20)
    create(root / "projets" / "photo.PNG", size=90_000)
    return root


@pytest.fixture
def searcher(documents):
    return FileSearcher([documents])


def paths(searcher, **criteria):
    results, _ = searcher.search(searcher.check(criteria))
    return sorted(result["path"] for result in results)


# --- Critères


def test_console_syntax():
    assert parse_search('nom="mon été" ext=.PDF min=10ko max=5Mo apres=2026-01-01') == {
        "name": "mon été",
        "extension": "pdf",
        "min_size": 10 * 1024,
        "max_size": 5 * 1024**2,
        "modified_after": "2026-01-01",
    }


@pytest.mark.parametrize(
    "text",
    [
        "",
        "rapport",
        "nom=",
        "nom=*",
        "nom=../secret",
        "nom=a nom=b",
        "dossier=C:",
        "ext=p*f",
        "min=-1",
        "min=10xo",
        "min=5mo max=1ko",
        "apres=01/02/2026",
        "apres=2026-02-30",
        "apres=1960-01-01",
        "avant=9999-01-01",
        "apres=2026-02-01 avant=2026-02-01",
        "nom=l'été",
    ],
)
def test_invalid_console_searches(text):
    with pytest.raises(ValueError):
        parse_search(text)


@pytest.mark.parametrize(
    "criteria",
    [
        None,
        [],
        {},
        {"path": "C:/"},
        {"name": None},
        {"name": "x" * 101},
        {"name": "a\x1b[2J"},
        {"min_size": True},
        {"min_size": "10"},
        {"modified_after": 20260101},
        {"modified_after": "20260101"},
    ],
)
def test_client_rejects_invalid_criteria(criteria):
    with pytest.raises(ValueError):
        validate_criteria(criteria)


# --- Filtres


def test_search_by_name_ignores_case(searcher):
    assert paths(searcher, name="RAPPORT") == [
        "documents/Rapport annuel.pdf",
        "documents/projets/rapport.txt",
    ]


def test_criteria_are_combined(searcher):
    assert paths(searcher, name="rapport", extension="pdf") == [
        "documents/Rapport annuel.pdf"
    ]


def test_search_by_extension_and_size(searcher):
    assert paths(searcher, extension="png") == ["documents/projets/photo.PNG"]
    assert paths(searcher, max_size=20) == ["documents/projets/rapport.txt"]
    assert paths(searcher, min_size=5000, max_size=5000) == [
        "documents/Rapport annuel.pdf"
    ]


def test_search_by_date_includes_start_and_excludes_end(searcher):
    march = ["documents/Rapport annuel.pdf"]

    assert paths(searcher, modified_before="2026-03-11") == march
    assert paths(searcher, modified_before="2026-03-10") == []
    assert (
        paths(searcher, modified_after="2026-03-10", modified_before="2026-04-01")
        == march
    )


def test_result_contains_references_only(searcher, documents):
    results, incomplete = searcher.search({"extension": "pdf"})

    assert results == [
        {
            "path": "documents/Rapport annuel.pdf",
            "size": 5000,
            "modified": "2026-03-10 12:00",
        }
    ]
    assert incomplete is False
    # L'emplacement réel du dossier n'est pas révélé.
    assert str(documents.parent) not in str(results)


# --- Protections


def test_sensitive_locations_are_skipped(searcher, documents):
    for name in (
        ".ssh/rapport.txt",
        "AppData/rapport.txt",
        "certificates/rapport.txt",
        ".rapport",
        "rapport.key",
        "rapport.KDBX",
    ):
        create(documents / name)

    assert len(paths(searcher, name="rapport")) == 2


def test_links_are_not_followed(searcher, documents, tmp_path):
    create(tmp_path / "prive" / "rapport secret.txt")

    try:
        (documents / "lien").symlink_to(tmp_path / "prive", target_is_directory=True)
        (documents / "rapport lien.txt").symlink_to(
            tmp_path / "prive" / "rapport secret.txt"
        )
    except OSError:
        pytest.skip("Windows exige un privilège pour créer un lien symbolique.")

    assert len(paths(searcher, name="rapport")) == 2


def test_results_are_limited(searcher, documents):
    for number in range(MAX_SEARCH_RESULTS + 1):
        create(documents / "lot" / f"note{number}.md")

    results, incomplete = searcher.search({"extension": "md"})

    assert len(results) == MAX_SEARCH_RESULTS
    assert incomplete is True


def test_exact_limit_is_complete(searcher, documents):
    for number in range(MAX_SEARCH_RESULTS):
        create(documents / "lot" / f"note{number}.md")

    results, incomplete = searcher.search({"extension": "md"})

    assert len(results) == MAX_SEARCH_RESULTS
    assert incomplete is False


def test_search_stops_when_too_long(documents):
    clock = iter([0, 1, module.MAX_DURATION])
    searcher = FileSearcher([documents], clock=lambda: next(clock))

    assert searcher.search({"min_size": 0})[1] is True


def test_number_of_visited_entries_is_limited(searcher, monkeypatch):
    monkeypatch.setattr(module, "MAX_ENTRIES", 1)

    assert searcher.search({"min_size": 0})[1] is True


def test_depth_is_limited(searcher, documents, monkeypatch):
    monkeypatch.setattr(module, "MAX_DEPTH", 0)

    results, incomplete = searcher.search({"name": "rapport"})

    assert [result["path"] for result in results] == ["documents/Rapport annuel.pdf"]
    assert incomplete is True


def test_corrupted_date_does_not_stop_the_search():
    assert FileSearcher._display_date(1e300) == "date inconnue"


def test_nested_directories_do_not_duplicate_results(documents):
    searcher = FileSearcher([documents, documents / "projets", documents])

    assert len(paths(searcher, name="rapport")) == 2


@pytest.mark.parametrize("name", ["absent", ".ssh", "AppData", "certificates"])
def test_invalid_directory_is_reported_at_startup(tmp_path, name):
    if name != "absent":
        (tmp_path / name).mkdir()

    with pytest.raises(ValueError):
        FileSearcher([tmp_path / name])


def test_whole_drive_is_refused(tmp_path):
    with pytest.raises(ValueError):
        FileSearcher([tmp_path.anchor])


def test_consent_shows_the_full_scope(searcher, documents):
    request = LocalConsentManager(searcher=searcher).add_request(
        {
            "request_id": "REQ_1",
            "permission": "files.search",
            "parameters": {"name": "rapport"},
        }
    )

    assert "nom contenant « rapport »" in request.description
    assert str(documents) in request.description
    assert "jamais le contenu" in request.description
