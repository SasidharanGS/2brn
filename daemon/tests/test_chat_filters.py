"""Chat's activity filter, run against a real (in-memory) ChromaDB so the test proves
Chroma accepts it: a day and a category together used to be rejected (two top-level
keys), and chat then answered that nothing was recorded."""
import chromadb
import pytest
from chromadb.config import Settings

from brn_daemon.chat import activity_filter


@pytest.fixture
def collection():
    client = chromadb.EphemeralClient(settings=Settings(anonymized_telemetry=False))
    col = client.get_or_create_collection("chat-filter-test")
    col.add(
        ids=["coding-8th", "email-8th", "coding-9th", "own-9th"],
        embeddings=[[1.0, 0.0], [0.9, 0.1], [0.8, 0.2], [1.0, 0.0]],
        documents=["wrote code", "answered email", "wrote more code", "read the 2brn dashboard"],
        metadatas=[
            {"date": "2026-06-08", "task_category": "coding", "app_name": "Code"},
            {"date": "2026-06-08", "task_category": "email", "app_name": ""},
            {"date": "2026-06-09", "task_category": "coding", "app_name": "Code"},
            {"date": "2026-06-09", "task_category": "coding", "app_name": "2brn"},
        ],
    )
    yield col
    client.delete_collection("chat-filter-test")


def _ids(collection, where):
    return sorted(collection.query(query_embeddings=[[1.0, 0.0]], n_results=4, where=where)["ids"][0])


@pytest.mark.parametrize("days,categories,expected", [
    (None, None, ["coding-8th", "coding-9th", "email-8th"]),
    (["2026-06-08"], None, ["coding-8th", "email-8th"]),
    (["2026-06-08", "2026-06-09"], None, ["coding-8th", "coding-9th", "email-8th"]),
    (None, ["coding"], ["coding-8th", "coding-9th"]),
    (["2026-06-08"], ["coding"], ["coding-8th"]),
    (["2026-06-08"], ["coding", "email"], ["coding-8th", "email-8th"]),
])
def test_filter_finds_the_right_activities_and_never_2brn_itself(collection, days, categories, expected):
    assert _ids(collection, activity_filter(days, categories)) == expected
