"""Integration test for the chess server hosted on localhost."""

import pytest

from assignment.chess_sandbox import ChessSandbox, IllegalMove


def test_chess_app_is_playable_locally():
    # Port 0 avoids conflicts with a chess server the user already has running.
    with ChessSandbox(port=0) as sandbox:
        root = sandbox._testbed.root
        server = sandbox._server
        assert sandbox.is_alive()
        assert sandbox.server_url == f"http://127.0.0.1:{sandbox.port}"
        assert sandbox.client.get("/health").json() == {"status": "ok"}

        current = sandbox.state()
        assert current["turn"] == "white"
        assert current["history"] == []

        with pytest.raises(IllegalMove):
            sandbox.play("e2e5")

        played = sandbox.play("e2e4")
        assert played["human_move"] == "e2e4"
        assert played["engine_move"]
        assert sandbox.reset()["history"] == []

    assert not sandbox.is_alive()
    assert server is not None and server.poll() is not None
    assert not root.exists()
