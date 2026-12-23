import json

import httpx
import pytest

from app.memory.embeddings import EmbeddingError, VoyageEmbedder, cosine


def embedder(handler, batch=None) -> VoyageEmbedder:
    e = VoyageEmbedder("voy-key", client=httpx.Client(transport=httpx.MockTransport(handler)))
    if batch:
        e.BATCH = batch
    return e


def answer(vectors):
    # Out of order on purpose: the API gives an index, the order is ours to restore.
    data = [{"object": "embedding", "embedding": v, "index": i} for i, v in enumerate(vectors)]
    return {"object": "list", "data": data[::-1], "model": "voyage-3.5"}


def test_texts_are_sent_with_their_kind_and_come_back_in_order():
    sent = []

    def handler(request):
        sent.append((request.headers["authorization"], json.loads(request.content)))
        return httpx.Response(200, json=answer([[1.0, 0.0], [0.0, 1.0]]))

    vectors = embedder(handler).embed(["first", "second"], "query")

    assert vectors == [[1.0, 0.0], [0.0, 1.0]]
    assert sent == [
        (
            "Bearer voy-key",
            {"input": ["first", "second"], "model": "voyage-3.5", "input_type": "query"},
        )
    ]


def test_large_inputs_go_in_batches():
    sizes = []

    def handler(request):
        texts = json.loads(request.content)["input"]
        sizes.append(len(texts))
        return httpx.Response(200, json=answer([[1.0]] * len(texts)))

    assert len(embedder(handler, batch=2).embed(["a", "b", "c", "d", "e"], "document")) == 5
    assert sizes == [2, 2, 1]


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(401, json={"detail": "bad key"}),
        httpx.Response(200, text="not json"),
        httpx.Response(200, json={"data": [{"embedding": [1.0], "index": 0}]}),  # one for two
    ],
)
def test_bad_answers_raise_an_embedding_error(response):
    with pytest.raises(EmbeddingError):
        embedder(lambda request: response).embed(["a", "b"], "document")


def test_a_network_failure_raises_an_embedding_error():
    def handler(request):
        raise httpx.ConnectError("down")

    with pytest.raises(EmbeddingError, match="unreachable"):
        embedder(handler).embed(["a"], "document")


def test_cosine():
    assert cosine([1, 0], [2, 0]) == pytest.approx(1.0)
    assert cosine([1, 0], [0, 3]) == pytest.approx(0.0)
    assert cosine([1, 0], [-1, 0]) == pytest.approx(-1.0)
    assert cosine([0, 0], [1, 1]) == 0.0


def test_an_embedder_only_with_a_key():
    from app.config import Settings
    from app.memory.embeddings import from_settings

    assert from_settings(Settings(voyage_api_key=None)) is None
    found = from_settings(Settings(voyage_api_key="k", embedding_model="voyage-3.5-lite"))
    assert isinstance(found, VoyageEmbedder) and found.model == "voyage-3.5-lite"
