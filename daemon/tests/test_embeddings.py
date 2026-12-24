import pytest
import asyncio
import inspect
import aiosqlite
from unittest.mock import AsyncMock, MagicMock
from brn_daemon.embeddings import EmbeddingService, ChromaStore
from brn_daemon.search_model import MODEL_ID

@pytest.fixture
def chroma_store(tmp_home):
    return ChromaStore(persist_dir=str(tmp_home / "chroma"))

@pytest.fixture
def mock_gateway():
    gw = MagicMock()
    gw.embed = AsyncMock(return_value=[0.1] * 384)
    return gw

def test_chroma_store_initialises(chroma_store):
    col = chroma_store.collection
    assert col is not None
    assert col.name == f"activity_memories-{MODEL_ID}"

async def test_chroma_store_add_and_query(chroma_store):
    await chroma_store.add(
        doc_id="test-1",
        text="writing Python code in VS Code",
        metadata={"timestamp": "2026-04-12T10:00:00", "app_name": "Code",
                  "tags": "coding,python", "date": "2026-04-12",
                  "task_category": "work", "productivity_state": "focused"},
        embedding=[0.1] * 384,
    )
    results = await chroma_store.query(embedding=[0.1] * 384, n_results=1)
    assert len(results["ids"][0]) == 1
    assert results["ids"][0][0] == "test-1"

async def test_embedding_service_writes_chroma_id_to_db(tmp_home, mock_gateway):
    from brn_daemon.db import init_db, get_db_path
    await init_db()
    async with aiosqlite.connect(get_db_path()) as conn:
        await conn.execute(
            "INSERT INTO captures (captured_at, trigger) VALUES (datetime('now'), 'heartbeat')"
        )
        await conn.commit()
        cur = await conn.execute("SELECT last_insert_rowid()")
        cap_id = (await cur.fetchone())[0]
        await conn.execute(
            "INSERT INTO activities (capture_id, started_at, summary, tags, task_category, "
            "task_category_confidence, productivity_state, productivity_confidence) "
            "VALUES (?, datetime('now'), 'coding', '[]', 'work', 0.9, 'focused', 0.8)",
            (cap_id,)
        )
        await conn.commit()
        cur = await conn.execute("SELECT last_insert_rowid()")
        act_id = (await cur.fetchone())[0]

    store = ChromaStore(persist_dir=str(tmp_home / "chroma"))
    mock_embed_client = MagicMock()
    mock_embed_client.embed = AsyncMock(return_value=[0.1] * 384)
    service = EmbeddingService(embed_client=mock_embed_client, chroma_store=store)
    await service.embed_activity(
        activity_id=act_id,
        summary="coding in VS Code",
        metadata={"timestamp": "2026-04-12T10:00:00", "app_name": "Code",
                  "tags": "coding", "date": "2026-04-12",
                  "task_category": "work", "productivity_state": "focused"},
    )

    async with aiosqlite.connect(get_db_path()) as conn:
        cur = await conn.execute("SELECT chroma_id FROM activities WHERE id = ?", (act_id,))
        row = await cur.fetchone()
    assert row is not None
    assert row[0] == f"activity-{act_id}"
    assert store.collection.count() == 1


async def test_chroma_store_add_is_awaitable(tmp_home):
    from brn_daemon.embeddings import ChromaStore
    store = ChromaStore()
    assert inspect.iscoroutinefunction(store.add), "ChromaStore.add must be async"


async def test_chroma_store_query_is_awaitable(tmp_home):
    from brn_daemon.embeddings import ChromaStore
    store = ChromaStore()
    assert inspect.iscoroutinefunction(store.query), "ChromaStore.query must be async"


async def test_chroma_store_query_works_after_restart(tmp_home):
    """Regression for F-RAG-1: a fresh ChromaStore (as after a daemon restart)
    must see documents persisted by a previous run. query() reads the live
    collection count rather than an in-process counter that reset to 0 on every
    start — the cached counter silently returned empty activity RAG results
    (and capped n_results to the in-session count) until new activities embedded.
    """
    persist = str(tmp_home / "chroma")
    store1 = ChromaStore(persist_dir=persist)
    await store1.add(
        doc_id="act-1",
        text="reviewing a pull request on GitHub",
        metadata={"date": "2026-05-28", "source": "activity"},
        embedding=[0.1] * 384,
    )

    # Simulate a daemon restart: a brand-new store over the same persisted dir.
    store2 = ChromaStore(persist_dir=persist)
    results = await store2.query(embedding=[0.1] * 384, n_results=5)
    assert results["ids"][0], "query after restart must return persisted docs"
    assert results["ids"][0][0] == "act-1"


async def test_embed_activity_reports_whether_it_embedded(tmp_home):
    from unittest.mock import AsyncMock, MagicMock

    from brn_daemon.db import init_db
    from brn_daemon.embeddings import EmbeddingService

    await init_db()
    failing = MagicMock()
    failing.embed = AsyncMock(side_effect=RuntimeError("401 Unauthorized"))
    store = MagicMock()
    store.add = AsyncMock()
    assert await EmbeddingService(failing, store).embed_activity(1, "s", {}) is False
    assert await EmbeddingService(failing, None).embed_activity(1, "s", {}) is False

    working = MagicMock()
    working.embed = AsyncMock(return_value=[0.1, 0.2])
    assert await EmbeddingService(working, store).embed_activity(1, "s", {}) is True


# ── Rebuilding an index filled by another search model ───────────────────────

OLD = "activity_memories"  # the name before indexes were named after their model


def _embedder(dim: int = 4) -> MagicMock:
    client = MagicMock()
    client.embed_batch = AsyncMock(side_effect=lambda texts: [[0.1] * dim for _ in texts])
    return client


def _fill_old(store: ChromaStore, name: str, n: int) -> None:
    store._client.get_or_create_collection(name).add(
        ids=[f"activity-{i}" for i in range(n)], documents=[f"text {i}" for i in range(n)],
        metadatas=[{"date": "2026-12-01", "n": i} for i in range(n)], embeddings=[[0.5] * 7] * n,
    )


def _names(store: ChromaStore) -> set[str]:
    return {c.name for c in store._client.list_collections()}


async def test_rebuild_moves_every_entry_and_drops_the_old_index(tmp_path):
    store = ChromaStore(str(tmp_path))
    _fill_old(store, OLD, 300)  # more than one batch, and vectors of another size
    _fill_old(store, "note_memories-some-older-model", 3)

    assert await store.rebuild(_embedder()) == 303

    assert store.collection.count() == 300
    assert store.note_collection.count() == 3
    moved = store.collection.get(ids=["activity-299"], include=["documents", "metadatas"])
    assert moved["documents"] == ["text 299"]
    assert moved["metadatas"] == [{"date": "2026-12-01", "n": 299}]
    assert _names(store) == {store.collection.name, store.note_collection.name}
    assert (await store.query([0.1] * 4, 1))["documents"][0]  # searchable at the new size


async def test_interrupted_rebuild_keeps_the_old_index_and_resumes(tmp_path):
    store = ChromaStore(str(tmp_path))
    _fill_old(store, OLD, 300)
    failing = _embedder()
    failing.embed_batch = AsyncMock(side_effect=[[[0.1] * 4] * 256, RuntimeError("stopped")])
    with pytest.raises(RuntimeError):
        await store.rebuild(failing)
    assert OLD in _names(store)

    assert await store.rebuild(_embedder()) == 44  # only what was left
    assert store.collection.count() == 300
    assert OLD not in _names(store)


async def test_rebuild_keeps_newer_entries_and_deletions(tmp_path):
    store = ChromaStore(str(tmp_path))
    _fill_old(store, OLD, 3)
    await store.add("activity-0", "newer text", {"date": "2026-12-02"}, [0.1] * 4)
    store.delete_activities(["activity-1"])

    await store.rebuild(_embedder())

    kept = store.collection.get(include=["documents"])
    assert dict(zip(kept["ids"], kept["documents"])) == {"activity-0": "newer text", "activity-2": "text 2"}


async def test_rebuild_does_nothing_when_the_index_is_current(tmp_path):
    store = ChromaStore(str(tmp_path))
    await store.add("activity-0", "text", {"a": 1}, [0.1] * 4)
    embedder = _embedder()
    assert await store.rebuild(embedder) == 0
    embedder.embed_batch.assert_not_called()


async def test_changed_labels_are_used_by_the_filter(tmp_path):
    store = ChromaStore(str(tmp_path))
    await store.add("activity-5", "text", {"date": "2026-12-01", "task_category": "play"}, [0.1] * 4)
    await store.set_activity_labels("activity-5", "work", "focused")
    found = await store.query([0.1] * 4, 5, where={"task_category": "work"})
    assert found["ids"] == [["activity-5"]]
    assert found["metadatas"][0][0]["date"] == "2026-12-01"  # the rest is kept
