"""text-embedding-3-small 임베딩 + ChromaDB 영속 색인."""
from .clients import chroma_collection, openai_client
from .config import get_settings


def embed_texts(texts: list[str]) -> list[list[float]]:
    if not texts:
        return []
    settings = get_settings()
    resp = openai_client().embeddings.create(
        model=settings.embedding_model,
        input=texts,
    )
    return [d.embedding for d in resp.data]


def index_documents(items: list[dict]) -> int:
    """items: [{id, text, metadata}] 를 임베딩하여 Chroma 에 영속 색인.

    metadata 에는 최소한 video_id, kind('segment'|'scene'), ref_id 가 포함된다.
    """
    items = [it for it in items if (it.get("text") or "").strip()]
    if not items:
        return 0
    vectors = embed_texts([it["text"] for it in items])
    chroma_collection().add(
        ids=[it["id"] for it in items],
        embeddings=vectors,
        documents=[it["text"] for it in items],
        metadatas=[it["metadata"] for it in items],
    )
    return len(items)


def query_vectors(query: str, n_results: int, where: dict | None = None) -> dict:
    vec = embed_texts([query])[0]
    return chroma_collection().query(
        query_embeddings=[vec],
        n_results=n_results,
        where=where or None,
        include=["documents", "metadatas", "distances"],
    )
