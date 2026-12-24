"""Consultation réseau de bout en bout : vrai serveur, vrai client, TLS."""


async def ask_and_wait(client, handler, wait_until):
    await handler.execute("network panne wifi")
    await wait_until(client.consents.pending_requests)

    return client.consents.pending_requests()[0].number


async def test_nothing_is_shared_at_connection(lab):
    server, _, session, _ = lab

    assert session.network_info == {}
    assert session.system_info["hostname"]
    assert server.permission_manager.list_active() == []


async def test_accepted_request_shares_network_info(lab, wait_until, capsys):
    server, client, session, handler = lab

    number = await ask_and_wait(client, handler, wait_until)
    assert "panne wifi" in capsys.readouterr().out
    assert session.network_info == {}

    await client._answer_consent(str(number), approved=True)
    await wait_until(lambda: session.network_info_at)

    address = session.network_info["interfaces"][0]["addresses"][0]["address"]
    assert address == "192.168.1.10"
    assert len(server.permission_manager.list_active()) == 1


async def test_refused_request_shares_nothing(lab, wait_until):
    server, client, session, handler = lab

    number = await ask_and_wait(client, handler, wait_until)
    await client._answer_consent(str(number), approved=False)
    await wait_until(lambda: not server.remote_operations._running)

    assert session.network_info == {}
    assert server.permission_manager.list_active() == []


async def test_client_blocks_a_server_that_skips_consent(lab, wait_until):
    """Même si le serveur se croit autorisé, le client garde le dernier mot."""

    server, client, session, handler = lab
    server.permission_manager.grant(
        session.agent_id,
        session.session_id,
        "network.read",
        operator_confirmed=True,
        client_confirmed=True,
    )

    await handler.execute("network")
    await wait_until(lambda: not server.remote_operations._running)

    assert client.consents.pending_requests() == []
    assert session.network_info == {}


async def test_local_withdrawal_revokes_server_grant(lab, wait_until):
    server, client, session, handler = lab

    number = await ask_and_wait(client, handler, wait_until)
    await client._answer_consent(str(number), approved=True)
    await wait_until(lambda: session.network_info_at)

    await client._revoke_consent("network.read")
    await wait_until(lambda: not server.permission_manager.list_active())

    # Une nouvelle consultation exige un nouvel accord.
    assert await ask_and_wait(client, handler, wait_until) > number


async def test_disconnection_clears_consent_on_both_sides(lab, wait_until):
    server, client, session, handler = lab

    number = await ask_and_wait(client, handler, wait_until)
    await client._answer_consent(str(number), approved=True)
    await wait_until(lambda: session.network_info_at)

    await client._close_connection()
    await wait_until(lambda: server.sessions.count() == 0)

    assert client.consents.active_permissions() == {}
    assert server.permission_manager.list_active() == []
