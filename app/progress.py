"""업로드/색인 진행 상황 추적(인메모리). 결과 자체는 DB/Chroma 에 영속된다."""
import threading

_jobs: dict[str, dict] = {}
_lock = threading.Lock()


def new_job(job_id: str, filename: str) -> None:
    with _lock:
        _jobs[job_id] = {
            "job_id": job_id,
            "filename": filename,
            "status": "processing",   # processing | done | error
            "progress": 0,            # 0~100
            "step": "대기 중",
            "video_id": None,
            "error": None,
            "warnings": [],
        }


def update(job_id: str, **fields) -> None:
    with _lock:
        if job_id in _jobs:
            _jobs[job_id].update(fields)


def add_warning(job_id: str, msg: str) -> None:
    with _lock:
        if job_id in _jobs:
            _jobs[job_id]["warnings"].append(msg)


def get(job_id: str) -> dict | None:
    with _lock:
        return dict(_jobs[job_id]) if job_id in _jobs else None
