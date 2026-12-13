"""PERF-GC-01 : les objets du démarrage sortent des collectes, ceux des requêtes restent collectés."""
import asyncio
import gc
import weakref

import pytest

from app.core.gc_tuning import freeze_startup_heap, unfreeze_startup_heap
from app.main import app, lifespan


@pytest.fixture(autouse=True)
def _thaw():
    yield
    gc.unfreeze()


class _Node:
    pass


def _cycle():
    node = _Node()
    node.myself = node
    return weakref.ref(node)


def test_startup_objects_leave_the_collected_heap():
    before = len(gc.get_objects())
    frozen = freeze_startup_heap()
    assert frozen > before / 2
    assert len(gc.get_objects()) < before / 10


def test_cycles_created_afterwards_are_still_collected():
    freeze_startup_heap()
    assert gc.isenabled()
    ref = _cycle()
    gc.collect()
    assert ref() is None


def test_garbage_present_at_startup_is_not_frozen():
    ref = _cycle()
    freeze_startup_heap()
    assert ref() is None


def test_application_lifespan_freezes_then_restores():
    # `lifespan` appelé directement : conftest.get_test_client() remplace celui de l'application
    # par un démarrage vide pour toute la session de tests.
    async def _run():
        unfreeze_startup_heap()
        async with lifespan(app):
            assert gc.get_freeze_count() > 0
        assert gc.get_freeze_count() == 0

    asyncio.run(_run())
