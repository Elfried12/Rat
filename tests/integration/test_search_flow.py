"""Recherche de fichiers de bout en bout : vrai serveur, vrai client, TLS."""

import pytest


@pytest.fixture
def documents(lab):
    root = lab[1].searcher.roots[0]
    (root / "rapport.txt").write_text("contenu confidentiel")
    (root / "photo.png").write_bytes(b"x")
    return root


@pytest.fixture
def search(lab, wait_until):
    server, client, _, handler = lab

    async def run(text, approved=None):
        await handler.execute(f"search {text}")

        if approved is not None:
            await wait_until(client.consents.pending_requests)
            number = client.consents.pending_requests()[0].number
            await client._answer_consent(str(number), approved=approved)

        await wait_until(lambda: not server.remote_operations._running)

    return run


async def test_accepted_search_returns_references(documents, search, capsys):
    await search("nom=rapport", approved=True)

    output = capsys.readouterr().out
    assert "documents/rapport.txt" in output
    assert "photo.png" not in output
    assert "confidentiel" not in output


async def test_refused_search_reveals_nothing(documents, search, capsys):
    await search("nom=rapport", approved=False)

    output = capsys.readouterr().out
    assert "refus de l'utilisateur" in output
    assert "rapport.txt" not in output


async def test_consent_covers_later_searches(lab, documents, search, capsys):
    await search("nom=rapport", approved=True)
    await search("ext=png")

    output = capsys.readouterr().out
    assert "documents/photo.png" in output
    # Chaque recherche est annoncée à l'utilisateur.
    assert output.count("[OPÉRATEUR] Recherche de fichiers") == 2


async def test_client_blocks_a_server_that_skips_consent(
    lab, documents, search, capsys
):
    server, _, session, _ = lab
    server.permission_manager.grant(
        session.agent_id,
        session.session_id,
        "files.search",
        operator_confirmed=True,
        client_confirmed=True,
    )

    await search("nom=rapport")

    output = capsys.readouterr().out
    assert "aucun accord local actif" in output
    assert "rapport.txt" not in output


@pytest.mark.parametrize(
    "results",
    [
        None,
        "texte",
        [{}],
        ["texte"],
        [{"path": "a", "size": "1", "modified": ""}],
        [{"path": "a", "size": 1, "modified": ""}] * 51,
    ],
)
async def test_server_rejects_invalid_results(lab, results):
    assert lab[0].remote_operations._validate_search_results(results) is None


async def test_hostile_results_are_safe_to_display(lab):
    validated = lab[0].remote_operations._validate_search_results(
        [{"path": "a\x1b[2J", "size": 1, "modified": None}]
    )

    assert validated == [{"path": "a?[2J", "size": 1, "modified": "Unknown"}]
