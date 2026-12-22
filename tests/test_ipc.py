import threading

import pytest

from hyprposture.ipc import Server, ask, is_served


@pytest.fixture
def server(tmp_path):
    calls = []

    def handle(command):
        calls.append(command)
        return {"state": "good", "command": command}

    srv = Server(tmp_path / "run" / "test.sock", handle)
    srv.calls = calls
    yield srv
    srv.close()


def test_command_round_trip(server):
    assert next(ask(server.path, "pause")) == {"state": "good", "command": "pause"}
    assert server.calls == ["pause"]


def test_unknown_command_is_refused_without_reaching_the_handler(server):
    assert "error" in next(ask(server.path, "rm -rf"))
    assert server.calls == []


def test_watch_sends_current_status_then_every_update(server):
    stream = ask(server.path, "watch")
    assert next(stream)["command"] == "status"
    server.subscribers.publish({"state": "slouching"})
    assert next(stream) == {"state": "slouching"}
    stream.close()


def test_slow_watchers_do_not_block_publishing(server):
    stream = ask(server.path, "watch")
    next(stream)
    done = threading.Event()

    def flood():
        for i in range(500):
            server.subscribers.publish({"n": i, "pad": "x" * 4096})
        done.set()

    threading.Thread(target=flood, daemon=True).start()
    assert done.wait(5)
    stream.close()


def test_is_served_and_cleanup(tmp_path):
    path = tmp_path / "test.sock"
    assert not is_served(path)
    srv = Server(path, lambda command: {})
    assert is_served(path)
    srv.close()
    assert not is_served(path) and not path.exists()
