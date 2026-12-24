import asyncio
import logging

import chromadb
from chromadb.config import Settings

from brn_daemon.db import get_brn_home, get_conn
from brn_daemon.search_model import MODEL_ID

logger = logging.getLogger(__name__)

# The index's two kinds of entry. Each is a collection named after the search model that
# filled it, because vectors from different models can't be compared.
ACTIVITIES = "activity_memories"
NOTES = "note_memories"
REBUILD_BATCH = 256


class ChromaStore:
    def __init__(self, persist_dir: str | None = None):
        dir_path = persist_dir or str(get_brn_home() / "chroma")
        self._client = chromadb.PersistentClient(
            path=dir_path,
            settings=Settings(anonymized_telemetry=False),
        )
        self._collection = self._current(ACTIVITIES)
        self._note_collection = self._current(NOTES)

    def _current(self, kind: str):
        """The collection of `kind` for the search model in use."""
        return self._client.get_or_create_collection(
            name=f"{kind}-{MODEL_ID}", metadata={"hnsw:space": "cosine"},
        )

    def _older(self, kind: str) -> list:
        """Collections of `kind` filled by another model, which this one can't search."""
        return [
            c for c in self._client.list_collections()
            if (c.name == kind or c.name.startswith(f"{kind}-")) and c.name != f"{kind}-{MODEL_ID}"
        ]

    @property
    def collection(self):
        return self._collection

    @property
    def note_collection(self):
        return self._note_collection

    def delete_activities(self, ids: list[str]) -> None:
        self._delete(ACTIVITIES, ids)

    def delete_notes(self, ids: list[str]) -> None:
        self._delete(NOTES, ids)

    def _delete(self, kind: str, ids: list[str]) -> None:
        # Older collections too, or an unfinished rebuild would bring the entries back.
        for collection in [self._current(kind), *self._older(kind)]:
            collection.delete(ids=ids)

    async def set_activity_labels(self, doc_id: str, category: str, state: str) -> None:
        """Keep the index's copy of an activity's labels, which chat filters on, up to date."""
        await asyncio.get_running_loop().run_in_executor(None, lambda: self._collection.update(
            ids=[doc_id], metadatas=[{"task_category": category, "productivity_state": state}],
        ))

    async def rebuild(self, embed_client) -> int:
        """Move entries stored by another search model into this one's index, then drop the
        old collections. Returns how many moved.

        The text is stored beside each vector, so nothing is asked of the chat model. An
        interrupted rebuild resumes: entries already moved are skipped, and an old
        collection goes only once everything in it has moved.
        """
        loop = asyncio.get_running_loop()
        moved = 0
        for kind in (ACTIVITIES, NOTES):
            target = self._current(kind)
            for old in await loop.run_in_executor(None, self._older, kind):
                logger.info("Search index: rebuilding from %s", old.name)
                every_id = (await loop.run_in_executor(None, lambda: old.get(include=[])))["ids"]
                for i in range(0, len(every_id), REBUILD_BATCH):
                    batch = every_id[i : i + REBUILD_BATCH]
                    page = await loop.run_in_executor(
                        None, lambda: old.get(ids=batch, include=["documents", "metadatas"]),
                    )
                    done = set((await loop.run_in_executor(
                        None, lambda: target.get(ids=batch, include=[]),
                    ))["ids"])
                    rows = [
                        row for row in zip(page["ids"], page["documents"] or [], page["metadatas"] or [])
                        if row[0] not in done and row[1]
                    ]
                    if not rows:
                        continue
                    ids, documents, metadatas = (list(column) for column in zip(*rows))
                    vectors = await embed_client.embed_batch(documents)
                    await loop.run_in_executor(None, lambda: target.upsert(
                        ids=ids, documents=documents, metadatas=metadatas, embeddings=vectors,
                    ))
                    moved += len(rows)
                await loop.run_in_executor(None, self._client.delete_collection, old.name)
        if moved:
            logger.info("Search index: rebuilt %d entries", moved)
        return moved

    async def add(self, doc_id: str, text: str, metadata: dict, embedding: list[float]) -> None:
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(
            None,
            lambda: self._collection.upsert(
                ids=[doc_id],
                documents=[text],
                metadatas=[metadata],
                embeddings=[embedding],
            ),
        )

    async def add_note(self, doc_id: str, text: str, metadata: dict, embedding: list[float]) -> None:
        """Upsert a document into the note_memories collection (off the event loop).

        Used for externally-ingested notes (Joplin, and the mobile share-sheet),
        which live alongside Joplin notes so chat RAG can retrieve them.
        """
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(
            None,
            lambda: self._note_collection.upsert(
                ids=[doc_id],
                documents=[text],
                metadatas=[metadata],
                embeddings=[embedding],
            ),
        )

    async def query(self, embedding: list[float], n_results: int = 10,
              where: dict | None = None) -> dict:
        loop = asyncio.get_running_loop()
        try:
            # Read the count live from the collection rather than an in-process
            # cache: it must reflect documents persisted by previous daemon runs,
            # not just adds made since this process started. (A cached counter
            # reset to 0 on every restart, silently emptying activity RAG.)
            count = await loop.run_in_executor(None, self._collection.count)
            if count == 0:
                return {"documents": [[]], "metadatas": [[]], "distances": [[]]}
            actual_n = min(n_results, count)
            kwargs: dict = {
                "query_embeddings": [embedding],
                "n_results": actual_n,
                "include": ["documents", "metadatas", "distances"],
            }
            if where:
                kwargs["where"] = where
            return await loop.run_in_executor(  # type: ignore[return-value]
                None, lambda: self._collection.query(**kwargs)
            )
        except Exception:
            logger.exception("Activity collection query failed")
            return {"documents": [[]], "metadatas": [[]], "distances": [[]]}

    async def query_notes(self, embedding: list[float], n_results: int = 5) -> dict:
        """Query the note_memories collection."""
        loop = asyncio.get_running_loop()
        try:
            count = await loop.run_in_executor(None, self._note_collection.count)
            if count == 0:
                return {"documents": [[]], "metadatas": [[]], "distances": [[]]}
            actual_n = min(n_results, count)
            return await loop.run_in_executor(  # type: ignore[return-value]
                None,
                lambda: self._note_collection.query(
                    query_embeddings=[embedding],
                    n_results=actual_n,
                    include=["documents", "metadatas", "distances"],
                ),
            )
        except Exception:
            logger.exception("Note collection query failed")
            return {"documents": [[]], "metadatas": [[]], "distances": [[]]}


class EmbeddingService:
    def __init__(self, embed_client, chroma_store: ChromaStore | None):
        self._embed_client = embed_client
        self._store = chroma_store

    async def embed_activity(self, activity_id: int, summary: str, metadata: dict) -> bool:
        """Embed one activity into the search index. True if it was; failures are
        logged, not raised (callers that count progress must check the result)."""
        try:
            if self._store is None:
                return False
            embedding = await self._embed_client.embed(summary)
            doc_id = f"activity-{activity_id}"
            await self._store.add(doc_id=doc_id, text=summary, metadata=metadata, embedding=embedding)
            async with get_conn() as conn:
                await conn.execute(
                    "UPDATE activities SET chroma_id = ? WHERE id = ?",
                    (doc_id, activity_id),
                )
                await conn.commit()
            return True
        except Exception:
            logger.exception("Failed to embed activity %d", activity_id)
            return False

    async def embed_activities_batch(self, items: list[dict]) -> int:
        """Embed many activities in a single provider call, then upsert each into
        ChromaDB and set its chroma_id. ``items`` are dicts with keys
        ``activity_id``, ``summary``, ``metadata``. Returns the number embedded.

        Used by the manual re-sync so a large backlog isn't one network round-trip
        per row.
        """
        if self._store is None or not items:
            return 0
        summaries = [it["summary"] for it in items]
        try:
            embeddings = await self._embed_client.embed_batch(summaries)
        except Exception:
            logger.exception("Batch embed failed for %d activities", len(items))
            return 0
        async with get_conn() as conn:
            for it, emb in zip(items, embeddings):
                doc_id = f"activity-{it['activity_id']}"
                await self._store.add(
                    doc_id=doc_id, text=it["summary"], metadata=it["metadata"], embedding=emb,
                )
                await conn.execute(
                    "UPDATE activities SET chroma_id = ? WHERE id = ?",
                    (doc_id, it["activity_id"]),
                )
            await conn.commit()
        return len(items)
