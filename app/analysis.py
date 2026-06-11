"""GPT-5.5 기반 분석.

- transcribe()           : 오디오 → 원본 자막 세그먼트
- correct_subtitles()    : 자막 교정
- analyze_scene()        : Vision 장면 분석
- check_prohibited()     : Vision 금칙 검수

각 함수는 독립적으로 try/except 되어, 한 단계가 실패해도 파이프라인이 멈추지 않는다.
클라이언트는 clients.openai_client() 로 사용 시점에 지연 초기화된다.
"""
import base64
import json

from .clients import openai_client
from .config import get_settings


def _chat(messages, *, json_mode: bool = False) -> str:
    settings = get_settings()
    kwargs = {"model": settings.gpt_model, "messages": messages}
    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}
    resp = openai_client().chat.completions.create(**kwargs)
    return resp.choices[0].message.content or ""


def _vision_chat(text: str, image_paths, *, json_mode: bool = False) -> str:
    settings = get_settings()
    content = [{"type": "text", "text": text}]
    for p in image_paths:
        with open(p, "rb") as fh:
            b64 = base64.b64encode(fh.read()).decode()
        content.append(
            {
                "type": "image_url",
                "image_url": {"url": f"data:image/jpeg;base64,{b64}"},
            }
        )
    kwargs = {
        "model": settings.vision_model,
        "messages": [{"role": "user", "content": content}],
    }
    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}
    resp = openai_client().chat.completions.create(**kwargs)
    return resp.choices[0].message.content or ""


# ── 1) 전사 ────────────────────────────────────────────────
def transcribe(audio_path: str) -> list[dict]:
    """오디오 → [{start, end, text}]. 타임스탬프 포함(verbose_json)."""
    settings = get_settings()
    with open(audio_path, "rb") as fh:
        resp = openai_client().audio.transcriptions.create(
            model=settings.transcribe_model,
            file=fh,
            response_format="verbose_json",
        )
    segments = getattr(resp, "segments", None) or []
    out = []
    for s in segments:
        out.append(
            {
                "start": float(getattr(s, "start", 0.0)),
                "end": float(getattr(s, "end", 0.0)),
                "text": (getattr(s, "text", "") or "").strip(),
            }
        )
    if not out and getattr(resp, "text", ""):
        out.append({"start": 0.0, "end": 0.0, "text": resp.text.strip()})
    return out


# ── 2) 자막 교정 ───────────────────────────────────────────
def correct_subtitles(segments: list[dict]) -> list[str]:
    """원본 세그먼트 텍스트를 받아 같은 개수의 교정 텍스트를 반환."""
    if not segments:
        return []
    numbered = "\n".join(f"{i}: {s['text']}" for i, s in enumerate(segments))
    prompt = (
        "다음은 영상에서 자동 전사된 자막이다. 각 줄의 의미는 보존하되 "
        "맞춤법·띄어쓰기·문장부호·명백한 인식 오류만 교정하라. "
        "줄 번호와 줄 개수를 절대 바꾸지 말고, JSON 으로만 응답하라.\n"
        'JSON 형식: {"lines": [{"i": 0, "text": "교정문"}, ...]}\n\n'
        f"{numbered}"
    )
    raw = _chat([{"role": "user", "content": prompt}], json_mode=True)
    data = json.loads(raw)
    corrected = {int(item["i"]): item["text"] for item in data.get("lines", [])}
    return [corrected.get(i, segments[i]["text"]) for i in range(len(segments))]


# ── 3) 장면 분석 ───────────────────────────────────────────
def analyze_scene(frame_path: str) -> dict:
    prompt = (
        "이 프레임을 장면 분석하라. 등장 인물/사물/행동/배경/분위기를 "
        "한국어로 2~3문장 설명하고, 검색에 쓸 핵심 태그 3~8개를 뽑아라. "
        'JSON 으로만 응답: {"description": "...", "tags": ["...", "..."]}'
    )
    raw = _vision_chat(prompt, [frame_path], json_mode=True)
    data = json.loads(raw)
    return {
        "description": (data.get("description") or "").strip(),
        "tags": data.get("tags") or [],
    }


# ── 4) 금칙 검수 ───────────────────────────────────────────
def check_prohibited(frame_paths: list[str]) -> dict:
    """대표 프레임들을 한 번에 검수. {flagged: bool, reason: str}"""
    if not frame_paths:
        return {"flagged": False, "reason": ""}
    prompt = (
        "다음 프레임들에 금칙 콘텐츠(폭력/유혈, 노출/선정성, 불법행위, "
        "혐오/차별 표현, 미성년 유해요소 등)가 있는지 검수하라. "
        "하나라도 의심되면 flagged=true 로 표시하고 사유를 한국어로 적어라. "
        'JSON 으로만 응답: {"flagged": true/false, "reason": "..."}'
    )
    raw = _vision_chat(prompt, frame_paths, json_mode=True)
    data = json.loads(raw)
    return {
        "flagged": bool(data.get("flagged")),
        "reason": (data.get("reason") or "").strip(),
    }
