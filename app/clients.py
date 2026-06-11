"""외부 클라이언트 지연 초기화.

GPT/임베딩/Chroma 클라이언트는 모두 '사용 시점'에 처음 생성되며 캐시된다.
키가 없으면 그 단계에서만 실패하고, 다른 단계는 진행될 수 있도록 한다.
"""
import os
from functools import lru_cache


@lru_cache
def openai_client():
    from openai import OpenAI

    key = os.getenv("OPENAI_API_KEY")
    if not key:
        raise RuntimeError("OPENAI_API_KEY 가 설정되지 않았습니다 (.env 확인).")
    return OpenAI(api_key=key)


@lru_cache
def chroma_collection():
    import chromadb

    from .config import get_settings

    settings = get_settings()
    client = chromadb.PersistentClient(path=settings.chroma_dir)
    return client.get_or_create_collection(
        name="archive",
        metadata={"hnsw:space": "cosine"},
    )
