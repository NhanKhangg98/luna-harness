"""Req 15: the Event_Bus keeps async subscriber tasks referenced and logs their failures (D21)."""

from __future__ import annotations

import asyncio
import gc
import logging

import pytest

from luna.core.events import BaseEvent, EventBus, EventType


def _event() -> BaseEvent:
    return BaseEvent(session_id="bus-1", event_type=EventType.TASK_STARTED, payload={})


async def test_scheduled_task_is_referenced_until_done() -> None:
    bus = EventBus()
    release = asyncio.Event()

    async def slow(_: BaseEvent) -> None:
        await release.wait()

    bus.subscribe(slow)
    bus.publish_sync(_event())
    assert len(bus._pending_tasks) == 1, "a scheduled task must be held by the bus"
    release.set()
    await asyncio.sleep(0.05)
    assert bus._pending_tasks == set(), "a finished task must be released"


async def test_all_async_subscribers_run_despite_gc() -> None:
    bus = EventBus()
    ran: list[int] = []

    def make(i: int):
        async def subscriber(_: BaseEvent) -> None:
            await asyncio.sleep(0)
            ran.append(i)

        return subscriber

    for i in range(25):
        bus.subscribe(make(i))
    bus.publish_sync(_event())
    for _ in range(3):
        gc.collect()  # between scheduling and execution
    await asyncio.sleep(0.1)
    assert sorted(ran) == list(range(25))


async def test_failing_async_subscriber_is_logged_with_event_type_and_name(caplog) -> None:
    async def explode(_: BaseEvent) -> None:
        raise RuntimeError("boom-sync")

    bus = EventBus()
    bus.subscribe(explode)
    with caplog.at_level(logging.WARNING, logger="luna.core.events"):
        bus.publish_sync(_event())
        await asyncio.sleep(0.05)
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert "explode" in text and EventType.TASK_STARTED.value in text and "boom-sync" in text
    assert bus._pending_tasks == set()

    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="luna.core.events"):
        await bus.publish(_event())
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert "explode" in text and EventType.TASK_STARTED.value in text and "boom-sync" in text


@pytest.mark.parametrize("mode", ["publish_sync", "publish"])
async def test_other_subscribers_still_receive_event(mode: str) -> None:
    bus = EventBus()
    seen: list[str] = []

    async def bad(_: BaseEvent) -> None:
        raise RuntimeError("x")

    async def good(_: BaseEvent) -> None:
        seen.append("good-async")

    def plain(_: BaseEvent) -> None:
        seen.append("good-sync")

    for subscriber in (plain, bad, good):
        bus.subscribe(subscriber)
    if mode == "publish_sync":
        bus.publish_sync(_event())
        await asyncio.sleep(0.05)
    else:
        await bus.publish(_event())
    assert sorted(seen) == ["good-async", "good-sync"]
