"""색인 파이프라인 오케스트레이션.

제약 반영:
- 한 단계가 실패해도 가능한 범위까지 색인을 진행한다(단계별 try/except).
- 결과는 SQLite/Chroma 파일에 영속된다.
- 진행 상황은 progress 모듈로 보고한다.
"""
import traceback

from . import analysis, database as db, embeddings, manual, notify, progress, video


def _safe(job_id: str, step_name: str, fn, default=None):
    """단계 실행 헬퍼. 실패 시 경고를 남기고 default 반환(파이프라인 지속)."""
    try:
        return fn()
    except Exception as e:  # noqa: BLE001
        msg = f"[{step_name}] 실패: {e}"
        progress.add_warning(job_id, msg)
        traceback.print_exc()
        return default


def run_pipeline(job_id: str, video_id: int, video_path: str) -> None:
    progress.update(job_id, video_id=video_id, step="영상 분석 시작", progress=5)

    # 0) 길이
    duration = _safe(job_id, "길이측정", lambda: video.probe_duration(video_path), 0.0)
    db.update_video(video_id, duration=duration)

    docs_to_index: list[dict] = []

    # 1) 오디오 추출 → 전사 → 자막 교정
    progress.update(job_id, step="오디오 추출 / 전사", progress=15)
    audio_path = _safe(job_id, "오디오추출",
                       lambda: video.extract_audio(video_path, video_id))
    raw_segments = []
    if audio_path:
        raw_segments = _safe(job_id, "전사",
                             lambda: analysis.transcribe(audio_path), []) or []

    progress.update(job_id, step="자막 교정", progress=35)
    corrected = _safe(job_id, "자막교정",
                      lambda: analysis.correct_subtitles(raw_segments), None)
    if corrected is None:  # 교정 실패 시 원문 사용
        corrected = [s["text"] for s in raw_segments]

    for seg, text in zip(raw_segments, corrected):
        seg_id = _safe(job_id, "자막저장",
                       lambda s=seg, t=text: db.add_segment(
                           video_id, s["start"], s["end"], s["text"], t))
        if seg_id and (text or "").strip():
            docs_to_index.append({
                "id": f"segment:{seg_id}",
                "text": text,
                "metadata": {"video_id": video_id, "kind": "segment",
                             "ref_id": seg_id, "start": seg["start"],
                             "end": seg["end"]},
            })

    # 2) 프레임 추출
    progress.update(job_id, step="프레임 추출", progress=50)
    frames = _safe(job_id, "프레임추출",
                   lambda: video.extract_frames(video_path, video_id), []) or []

    # 3) 장면 분석 (Vision)
    progress.update(job_id, step="장면 분석 (Vision)", progress=60)
    from .config import get_settings
    s = get_settings()
    scene_frames = frames[: s.scene_max_frames]
    for ts, fpath in scene_frames:
        scene = _safe(job_id, f"장면분석@{int(ts)}s",
                      lambda f=fpath: analysis.analyze_scene(f))
        if not scene:
            continue
        tags = ", ".join(scene.get("tags") or [])
        scene_id = _safe(job_id, "장면저장",
                         lambda d=scene, t=tags, ts=ts, f=fpath: db.add_scene(
                             video_id, ts, f, d["description"], t))
        if scene_id and scene.get("description"):
            text = scene["description"] + (f" [태그: {tags}]" if tags else "")
            docs_to_index.append({
                "id": f"scene:{scene_id}",
                "text": text,
                "metadata": {"video_id": video_id, "kind": "scene",
                             "ref_id": scene_id, "ts": ts},
            })

    # 4) 금칙 검수 (Vision) — 대표 프레임 샘플
    progress.update(job_id, step="금칙 검수 (Vision)", progress=78)
    sample = [f for _, f in frames[:: max(1, len(frames) // max(1, s.prohibited_max_frames) or 1)]]
    sample = sample[: s.prohibited_max_frames]
    verdict = _safe(job_id, "금칙검수",
                    lambda: analysis.check_prohibited(sample),
                    {"flagged": False, "reason": ""})
    db.update_video(video_id,
                    prohibited=1 if verdict.get("flagged") else 0,
                    prohibited_reason=verdict.get("reason") or None)

    # 5) 벡터 색인 (Chroma)
    progress.update(job_id, step="벡터 색인 (ChromaDB)", progress=88)
    _safe(job_id, "벡터색인", lambda: embeddings.index_documents(docs_to_index), 0)

    # 6) 운영 절차서 생성
    progress.update(job_id, step="운영 절차서 생성", progress=94)
    db.update_video(video_id, status="done")
    manual_path = _safe(job_id, "절차서생성",
                        lambda: manual.generate_manual(video_id))
    if manual_path:
        db.update_video(video_id, manual_path=manual_path)

    # 7) 완료 처리 + 텔레그램 알림
    job = progress.get(job_id) or {}
    warnings = job.get("warnings", [])
    progress.update(job_id, status="done", progress=100,
                    step="완료" + (f" (경고 {len(warnings)}건)" if warnings else ""))

    v = db.get_video(video_id)
    flag = "⚠️ 금칙 감지" if v["prohibited"] else "✅ 정상"
    notify.send_telegram(
        f"<b>영상 색인 완료</b>\n"
        f"파일: {v['filename']}\n"
        f"세그먼트/장면 색인 완료, {flag}\n"
        + (f"경고 {len(warnings)}건 (부분 색인)" if warnings else "전 단계 정상")
    )
