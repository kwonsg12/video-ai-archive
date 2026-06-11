"""하이브리드 검색.

모드 4종:
- keyword : FTS5 전문검색만
- vector  : ChromaDB 의미검색만
- hybrid  : 두 점수를 정규화 후 가중 합산
- filter  : NL 쿼리 분해로 얻은 메타데이터 필터 + 키워드/의미 검색

핵심 차별점:
  각 결과에 source(keyword|vector|both)와 'why'(왜 나왔는지) 설명을 함께 반환.
"""
import json
import re

from . import database as db
from .clients import openai_client
from .config import get_settings
from .embeddings import query_vectors

KW_WEIGHT = 0.5
VEC_WEIGHT = 0.5


# ── NL 쿼리 분해 (GPT-5.5) ─────────────────────────────────
def decompose_query(nl_query: str) -> dict:
    """자연어 → {keywords, semantic_query, filters}. 실패 시 안전한 기본값."""
    prompt = (
        "사용자의 자연어 검색 질의를 분해하라. "
        "FTS5 키워드 검색에 쓸 핵심 키워드 목록, 의미검색용 재서술 질의, "
        "그리고 필터 조건을 추출하라. "
        "필터는 video_id(정수, 없으면 null), only_prohibited(bool), "
        "kind('segment'|'scene'|null) 만 지원한다. "
        'JSON 으로만 응답: {"keywords": ["..."], "semantic_query": "...", '
        '"filters": {"video_id": null, "only_prohibited": false, "kind": null}}\n\n'
        f"질의: {nl_query}"
    )
    try:
        resp = openai_client().chat.completions.create(
            model=get_settings().gpt_model,
            messages=[{"role": "user", "content": prompt}],
            response_format={"type": "json_object"},
        )
        data = json.loads(resp.choices[0].message.content or "{}")
    except Exception:
        data = {}
    return {
        "keywords": data.get("keywords") or _fallback_keywords(nl_query),
        "semantic_query": data.get("semantic_query") or nl_query,
        "filters": data.get("filters") or {},
    }


def _fallback_keywords(q: str) -> list[str]:
    return [w for w in re.findall(r"[\w가-힣]+", q) if len(w) > 1]


def _fts_match_expr(keywords: list[str]) -> str:
    """FTS5 OR 매칭식 생성.

    한국어는 조사가 토큰에 붙으므로(예: '컬러바와') 접두 매칭('컬러바'*)을 쓴다.
    다어절 키워드('테스트 패턴')는 토큰별로 분할해 재현율을 높인다.
    """
    toks = []
    for k in keywords:
        for part in re.split(r"\s+", k or ""):
            part = re.sub(r'["\^\*:()]', "", part).strip()
            if part:
                toks.append(f'"{part}"*')
    return " OR ".join(toks)


def _norm(values: dict[str, float], invert: bool) -> dict[str, float]:
    """점수 정규화 → [0,1]. invert=True 면 작을수록 좋은 점수(거리/bm25)."""
    if not values:
        return {}
    vals = list(values.values())
    lo, hi = min(vals), max(vals)
    out = {}
    for k, v in values.items():
        if hi == lo:
            out[k] = 1.0
        elif invert:
            out[k] = (hi - v) / (hi - lo)
        else:
            out[k] = (v - lo) / (hi - lo)
    return out


def _key(kind: str, ref_id: int) -> str:
    return f"{kind}:{ref_id}"


# ── 개별 소스 검색 ─────────────────────────────────────────
def _keyword_hits(keywords: list[str], limit: int) -> dict[str, dict]:
    match = _fts_match_expr(keywords)
    hits: dict[str, dict] = {}
    if not match:
        return hits
    for r in db.fts_segments(match, limit):
        hits[_key("segment", r["id"])] = {
            "kind": "segment", "ref_id": r["id"], "video_id": r["video_id"],
            "text": r["text"], "start": r["start"], "end": r["end"],
            "kw_raw": r["score"],
        }
    for r in db.fts_scenes(match, limit):
        hits[_key("scene", r["id"])] = {
            "kind": "scene", "ref_id": r["id"], "video_id": r["video_id"],
            "text": r["description"], "ts": r["ts"], "tags": r["tags"],
            "kw_raw": r["score"],
        }
    return hits


def _vector_hits(semantic_query: str, limit: int, where: dict | None) -> dict[str, dict]:
    res = query_vectors(semantic_query, limit, where)
    hits: dict[str, dict] = {}
    ids = (res.get("ids") or [[]])[0]
    docs = (res.get("documents") or [[]])[0]
    metas = (res.get("metadatas") or [[]])[0]
    dists = (res.get("distances") or [[]])[0]
    for cid, doc, meta, dist in zip(ids, docs, metas, dists):
        kind = meta.get("kind")
        ref_id = int(meta.get("ref_id"))
        hits[_key(kind, ref_id)] = {
            "kind": kind, "ref_id": ref_id, "video_id": meta.get("video_id"),
            "text": doc, "ts": meta.get("ts"), "start": meta.get("start"),
            "end": meta.get("end"), "vec_raw": dist,
        }
    return hits


# ── 설명 생성 (왜 나왔는가) ────────────────────────────────
def _matched_terms(text: str, keywords: list[str]) -> list[str]:
    text_l = (text or "").lower()
    return [k for k in keywords if k and k.lower() in text_l]


def _explain(source: str, item: dict, keywords: list[str],
             kw_norm: float | None, vec_norm: float | None) -> str:
    parts = []
    if source in ("keyword", "both"):
        terms = _matched_terms(item.get("text", ""), keywords)
        if terms:
            parts.append(f"키워드 일치: {', '.join(terms)}")
        else:
            parts.append("FTS5 전문검색 매칭")
    if source in ("vector", "both"):
        sim = f"{vec_norm:.2f}" if vec_norm is not None else "-"
        parts.append(f"의미 유사도 {sim}")
    if source == "both":
        parts.insert(0, "키워드·의미 양쪽에서 검색됨")
    return " · ".join(parts)


# ── 통합 검색 ──────────────────────────────────────────────
def search(query: str, mode: str = "hybrid", limit: int = 10) -> dict:
    decomposed = decompose_query(query) if mode in ("hybrid", "filter") else {
        "keywords": _fallback_keywords(query),
        "semantic_query": query,
        "filters": {},
    }
    keywords = decomposed["keywords"]
    semantic_query = decomposed["semantic_query"]
    filters = decomposed["filters"]

    # filter 모드: 메타데이터 where 구성
    where = None
    if mode == "filter":
        conds = []
        if filters.get("video_id"):
            conds.append({"video_id": int(filters["video_id"])})
        if filters.get("kind"):
            conds.append({"kind": filters["kind"]})
        if len(conds) == 1:
            where = conds[0]
        elif len(conds) > 1:
            where = {"$and": conds}

    pool = max(limit * 3, 20)
    kw_hits = {} if mode == "vector" else _keyword_hits(keywords, pool)
    vec_hits = {} if mode == "keyword" else _vector_hits(semantic_query, pool, where)

    kw_norm = _norm({k: v["kw_raw"] for k, v in kw_hits.items()}, invert=True)
    vec_norm = _norm({k: v["vec_raw"] for k, v in vec_hits.items()}, invert=True)

    keys = set(kw_hits) | set(vec_hits)
    results = []
    for key in keys:
        item = dict(vec_hits.get(key) or {})
        item.update({k: v for k, v in (kw_hits.get(key) or {}).items() if k not in item})
        in_kw, in_vec = key in kw_hits, key in vec_hits

        if in_kw and in_vec:
            source = "both"
        elif in_kw:
            source = "keyword"
        else:
            source = "vector"

        kn = kw_norm.get(key)
        vn = vec_norm.get(key)
        if mode == "keyword":
            score = kn or 0.0
        elif mode == "vector":
            score = vn or 0.0
        else:  # hybrid / filter
            score = KW_WEIGHT * (kn or 0.0) + VEC_WEIGHT * (vn or 0.0)

        # filter 모드 후처리 필터 (only_prohibited 등 — FTS 결과에도 적용)
        kind = item.get("kind")
        ref_id = item.get("ref_id")
        results.append({
            "kind": kind,
            "ref_id": ref_id,
            "video_id": item.get("video_id"),
            "text": item.get("text"),
            "timestamp": item.get("ts") if item.get("ts") is not None else item.get("start"),
            "source": source,
            "score": round(score, 4),
            "why": _explain(source, item, keywords, kn, vn),
            # 장면 결과는 분석 당시 캡쳐 프레임을 함께 노출
            "frame_url": f"/api/frame/{ref_id}" if kind == "scene" else None,
        })

    # only_prohibited 필터
    if mode == "filter" and filters.get("only_prohibited"):
        flagged_ids = {
            v["id"] for v in db.list_videos() if v["prohibited"]
        }
        results = [r for r in results if r["video_id"] in flagged_ids]

    results.sort(key=lambda r: r["score"], reverse=True)
    results = results[:limit]

    # 영상 파일명 부착
    vid_names = {v["id"]: v["filename"] for v in db.list_videos()}
    for r in results:
        r["video_filename"] = vid_names.get(r["video_id"], "?")

    return {
        "query": query,
        "mode": mode,
        "decomposed": {"keywords": keywords, "semantic_query": semantic_query,
                       "filters": filters},
        "count": len(results),
        "results": results,
    }
