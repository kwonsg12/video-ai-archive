"""ffmpeg/ffprobe 래퍼: 길이 측정, 오디오 추출, 프레임 추출."""
import os
import subprocess

from .config import get_settings


def _run(cmd: list[str]) -> str:
    proc = subprocess.run(
        cmd, capture_output=True, text=True
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"명령 실패: {' '.join(cmd[:2])} ...\n{proc.stderr.strip()[:500]}"
        )
    return proc.stdout


def probe_duration(path: str) -> float:
    out = _run(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            path,
        ]
    )
    try:
        return float(out.strip())
    except ValueError:
        return 0.0


def extract_audio(video_path: str, video_id: int) -> str:
    settings = get_settings()
    out_path = os.path.join(settings.audio_dir, f"{video_id}.mp3")
    _run(
        [
            "ffmpeg", "-y", "-i", video_path,
            "-vn", "-ac", "1", "-ar", "16000",
            "-b:a", "64k", out_path,
        ]
    )
    return out_path


def extract_frames(video_path: str, video_id: int) -> list[tuple[float, str]]:
    """interval 초마다 1장. (timestamp_sec, frame_path) 리스트 반환."""
    settings = get_settings()
    interval = max(1, settings.frame_interval)
    out_dir = os.path.join(settings.frame_dir, str(video_id))
    os.makedirs(out_dir, exist_ok=True)

    pattern = os.path.join(out_dir, "frame_%05d.jpg")
    _run(
        [
            "ffmpeg", "-y", "-i", video_path,
            "-vf", f"fps=1/{interval}",
            "-qscale:v", "3", pattern,
        ]
    )

    frames: list[tuple[float, str]] = []
    for name in sorted(os.listdir(out_dir)):
        if not name.startswith("frame_"):
            continue
        idx = int(name[len("frame_"):].split(".")[0])
        ts = (idx - 1) * interval
        frames.append((float(ts), os.path.join(out_dir, name)))
    return frames
