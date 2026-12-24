"""The built-in search model, run for real: it ships with the daemon."""
import numpy as np
import pytest

from brn_daemon.search_index import DISTANCE_CUTOFF
from brn_daemon.search_model import SearchModel

NOTES = [
    "Reviewed a pull request that fixes a memory leak in the image cache.",
    "Booked a train from Chennai to Bengaluru for Friday evening.",
    "Watched a cooking video about making sourdough bread.",
]


@pytest.fixture(scope="module")
def model():
    return SearchModel()


async def _distances(model, question: str) -> np.ndarray:
    return 1 - np.array(await model.embed_batch(NOTES)) @ np.array(await model.embed_query(question))


@pytest.mark.parametrize(("question", "answer"), [
    ("which code change did I look at about memory?", 0),
    ("when am I travelling?", 1),
    ("what did I see about baking?", 2),
])
async def test_the_closest_text_answers_the_question(model, question, answer):
    distances = await _distances(model, question)
    assert distances.argmin() == answer
    assert distances[answer] <= DISTANCE_CUTOFF


async def test_unrelated_text_is_past_chats_cutoff(model):
    assert (await _distances(model, "history of the roman empire")).min() > DISTANCE_CUTOFF


async def test_vectors_are_unit_length_and_dont_depend_on_the_batch(model):
    alone = np.array(await model.embed(NOTES[0]))
    batched = np.array((await model.embed_batch([NOTES[0], "word " * 2000]))[0])
    assert np.linalg.norm(alone) == pytest.approx(1)
    assert alone @ batched > 0.98  # quantised: padding moves it slightly


async def test_no_text_is_no_vectors(model):
    assert await model.embed_batch([]) == []
