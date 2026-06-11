"""FastAPI 진입점.

라우트:
  GET  /                     업로드 + 검색 UI
  POST /api/upload           영상 업로드 → 백그라운드 색인 시작 (job_id 반환)
  GET  /api/jobs/{job_id}    색인 진행 상황 폴링
  GET  /api/search           하이브리드 검색 (mode, q, limit)
  GET  /api/videos           아카이브된 영상 목록
  GET  /api/manual/{vid}     운영 절차서(.md) 원문
"""
import os
import threading
import uuid
from datetime import datetime

from fastapi import FastAPI, File, Query, UploadFile
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from . import database as db, pipeline, progress, search
from .config import get_settings

app = FastAPI(title="영상 아카이브 검색 서비스")
settings = get_settings()

db.init_db()

STATIC_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "static")


@app.get("/")
def index():
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))


@app.post("/api/upload")
async def upload(file: UploadFile = File(...)):
    job_id = uuid.uuid4().hex
    progress.new_job(job_id, file.filename)

    # 업로드 파일 저장 (영속)
    safe_name = f"{job_id}_{os.path.basename(file.filename)}"
    stored_path = os.path.join(settings.upload_dir, safe_name)
    with open(stored_path, "wb") as out:
        while chunk := await file.read(1024 * 1024):
            out.write(chunk)

    created_at = datetime.now().isoformat(timespec="seconds")
    video_id = db.create_video(file.filename, stored_path, created_at)
    progress.update(job_id, video_id=video_id)

    # 무거운 처리는 별도 스레드 (한 단계 실패해도 멈추지 않게 파이프라인 내부에서 처리)
    threading.Thread(
        target=pipeline.run_pipeline,
        args=(job_id, video_id, stored_path),
        daemon=True,
    ).start()

    return {"job_id": job_id, "video_id": video_id}


@app.get("/api/jobs/{job_id}")
def job_status(job_id: str):
    job = progress.get(job_id)
    if not job:
        return JSONResponse({"error": "unknown job"}, status_code=404)
    return job


@app.get("/api/search")
def api_search(
    q: str = Query(..., min_length=1),
    mode: str = Query("hybrid", pattern="^(hybrid|keyword|vector|filter)$"),
    limit: int = Query(10, ge=1, le=50),
):
    return search.search(q, mode=mode, limit=limit)


@app.get("/api/videos")
def api_videos():
    rows = db.list_videos()
    return [
        {
            "id": r["id"],
            "filename": r["filename"],
            "duration": r["duration"],
            "status": r["status"],
            "prohibited": bool(r["prohibited"]),
            "prohibited_reason": r["prohibited_reason"],
            "created_at": r["created_at"],
            "has_manual": bool(r["manual_path"]),
        }
        for r in rows
    ]


@app.get("/api/frame/{scene_id}")
def api_frame(scene_id: int):
    """해당 장면(scene)을 분석할 때 캡쳐해 둔 프레임 이미지를 반환."""
    sc = db.get_scene(scene_id)
    if not sc or not sc["frame_path"] or not os.path.exists(sc["frame_path"]):
        return JSONResponse({"error": "frame not found"}, status_code=404)
    return FileResponse(sc["frame_path"], media_type="image/jpeg")


@app.get("/api/manual/{video_id}")
def api_manual(video_id: int):
    v = db.get_video(video_id)
    if not v or not v["manual_path"] or not os.path.exists(v["manual_path"]):
        return JSONResponse({"error": "manual not found"}, status_code=404)
    with open(v["manual_path"], encoding="utf-8") as fh:
        return PlainTextResponse(fh.read())


# 정적 파일 (필요 시 확장)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
