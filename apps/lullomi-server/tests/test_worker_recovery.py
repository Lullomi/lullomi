"""常驻 Worker 数据库短时中断，不重放已经领取的节点。"""

from threading import Event
from unittest.mock import Mock, call

import pytest
from django.db import InterfaceError, OperationalError

from domains.management.commands import worker


@pytest.mark.parametrize("error", [OperationalError, InterfaceError])
def test_queue_reconnects_with_bounded_wait_and_resets(monkeypatch, caplog, error):
    stop = Event()
    waits = []
    sequence = [error("private-endpoint")] * 7 + [None, error("private-endpoint")]

    def wait(delay):
        waits.append(delay)
        if not sequence:
            stop.set()

    def claim(**kwargs):
        step = sequence.pop(0)
        if step:
            raise step

    close = Mock()
    monkeypatch.setattr(stop, "wait", wait)
    monkeypatch.setattr(worker, "claim", claim)
    monkeypatch.setattr(worker, "close_old_connections", lambda: None)
    monkeypatch.setattr(worker, "connections", Mock(close_all=close))
    monkeypatch.setattr(worker, "maintain", lambda: None)
    worker.serve(stop)
    assert waits == [1, 2, 4, 8, 16, 30, 30, 0.5, 1]
    assert close.call_count == 8
    assert error.__name__ in caplog.text and "private-endpoint" not in caplog.text


def test_lost_database_in_node_never_replays_or_stops_next_node(monkeypatch, caplog):
    stop = Event()
    nodes = iter(["first", "second"])
    execute = Mock(side_effect=[OperationalError("private-endpoint"), None])
    monkeypatch.setattr(worker, "run_claimed", execute)
    monkeypatch.setattr(worker, "connections", Mock())
    monkeypatch.setattr(worker, "close_old_connections", lambda: None)
    monkeypatch.setattr(worker, "maintain", lambda: None)

    def claim(*, can_start):
        if not can_start:
            return None
        node = next(nodes, None)
        if node is None:
            stop.set()
        return node

    monkeypatch.setattr(worker, "claim", claim)
    monkeypatch.setattr(worker, "WORKER_SLOTS", 1)
    worker.serve(stop)
    assert execute.call_args_list == [call("first"), call("second")]
    assert "OperationalError" in caplog.text and "private-endpoint" not in caplog.text


def test_unrelated_errors_and_single_poll_are_not_hidden(monkeypatch):
    monkeypatch.setattr(worker, "close_old_connections", lambda: None)
    monkeypatch.setattr(worker, "maintain", lambda: None)
    monkeypatch.setattr(worker, "claim", Mock(side_effect=ValueError))
    with pytest.raises(ValueError):
        worker.serve(Event())
    monkeypatch.setattr(worker, "tick", Mock(side_effect=OperationalError))
    with pytest.raises(OperationalError):
        worker.Command().handle(once=True)
