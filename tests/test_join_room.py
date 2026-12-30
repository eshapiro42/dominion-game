from types import SimpleNamespace
import pytest

import app as app_module


@pytest.fixture(autouse=True)
def reset_server_state(monkeypatch):
    """Reset global Socket.IO server state before and after each test."""
    monkeypatch.setattr(app_module.socketio, "sleep", lambda _seconds: None)
    app_module.games.clear()
    app_module.sids.clear()
    app_module.connected_players.clear()
    app_module.disconnected_players.clear()
    yield
    app_module.games.clear()
    app_module.sids.clear()
    app_module.connected_players.clear()
    app_module.disconnected_players.clear()


def _create_started_game(username="alice"):
    """Create a room with a single player and mark the game as started."""
    creator = app_module.socketio.test_client(app_module.app)
    room = creator.emit(
        "create room",
        {"username": username, "client_type": "browser"},
        callback=True,
    )
    game = app_module.games[room]
    game.add_expansion(app_module.DominionExpansion)
    game.start(debug=True)
    game.current_turn = SimpleNamespace(player=game.players[0])
    creator.get_received()
    return creator, room, game


def test_join_started_game_with_different_username():
    """Joining a started game with a new username reports game started, not duplicate username."""
    creator, room, _ = _create_started_game("alice")
    outsider = app_module.socketio.test_client(app_module.app)

    for _ in range(2):
        joined = outsider.emit(
            "join room",
            {"username": "bob", "room": room, "client_type": "browser"},
            callback=True,
        )
        assert joined is False
        received = outsider.get_received()
        messages = [event["args"] for event in received if event["name"] == "message"]
        assert messages == ["The game has already started.\n"]
        assert "bob" not in app_module.connected_players[room]
        assert app_module.connected_players[room] == ["alice"]

    outsider.disconnect()
    assert "bob" not in app_module.disconnected_players[room]
    creator.disconnect()


def test_join_unstarted_game_succeeds_and_makes_startable():
    """A second player joining an unstarted game succeeds and makes the game startable."""
    creator = app_module.socketio.test_client(app_module.app)
    room = creator.emit(
        "create room",
        {"username": "alice", "client_type": "browser"},
        callback=True,
    )
    creator.get_received()

    joiner = app_module.socketio.test_client(app_module.app)
    joined = joiner.emit(
        "join room",
        {"username": "bob", "room": room, "client_type": "browser"},
        callback=True,
    )
    assert joined is True
    assert app_module.connected_players[room] == ["alice", "bob"]
    assert app_module.games[room].startable is True
    creator_events = [event["name"] for event in creator.get_received()]
    assert "game startable" in creator_events

    joiner.disconnect()
    creator.disconnect()


def test_join_started_game_with_connected_username():
    """Joining a started game with an already-connected player's username is rejected as duplicate."""
    creator, room, _ = _create_started_game("alice")
    duplicate = app_module.socketio.test_client(app_module.app)

    joined = duplicate.emit(
        "join room",
        {"username": "alice", "room": room, "client_type": "browser"},
        callback=True,
    )
    assert joined is False
    received = duplicate.get_received()
    messages = [event["args"] for event in received if event["name"] == "message"]
    assert messages == ["A player with that username has already joined the game."]
    assert app_module.connected_players[room] == ["alice"]

    duplicate.disconnect()
    creator.disconnect()


def test_rejoin_started_game_after_disconnect(monkeypatch):
    """A disconnected player can still rejoin a started game with the same username."""
    creator, room, _ = _create_started_game("alice")
    # Disconnect creator without killing the room so we can verify rejoin
    monkeypatch.setattr(app_module, "kill_game", lambda _room: None)
    creator.disconnect()

    assert "alice" not in app_module.connected_players[room]
    assert "alice" in app_module.disconnected_players[room]

    rejoiner = app_module.socketio.test_client(app_module.app)
    joined = rejoiner.emit(
        "join room",
        {"username": "alice", "room": room, "client_type": "browser"},
        callback=True,
    )
    assert joined is True
    assert "alice" in app_module.connected_players[room]
    assert "alice" not in app_module.disconnected_players[room]
    received_names = [event["name"] for event in rejoiner.get_received()]
    assert "game started" in received_names
    assert "current player" in received_names

    rejoiner.disconnect()


def test_join_nonexistent_room_does_not_pollute_state():
    """Attempting to join a nonexistent room returns False and leaves no state behind."""
    client = app_module.socketio.test_client(app_module.app)
    joined = client.emit(
        "join room",
        {"username": "bob", "room": "NOPE", "client_type": "browser"},
        callback=True,
    )
    assert joined is False
    assert "NOPE" not in app_module.connected_players
    assert len(app_module.sids) == 0

    client.disconnect()
