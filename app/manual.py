"""영상별 운영 절차서(.md) 생성. data/manuals/ 에 영속 저장."""
import os

from . import database as db
from .config import get_settings


def _fmt_ts(sec) -> str:
    if sec is None:
        return "-"
    sec = int(float(sec))
    return f"{sec // 60:02d}:{sec % 60:02d}"


def generate_manual(video_id: int) -> str:
    settings = get_settings()
    v = db.get_video(video_id)
    segments = db.segments_for(video_id)
    scenes = db.scenes_for(video_id)

    lines = []
    lines.append(f"# 운영 절차서 — {v['filename']}")
    lines.append("")
    lines.append("## 1. 개요")
    lines.append(f"- 영상 ID: `{video_id}`")
    lines.append(f"- 원본 파일: `{v['filename']}`")
    lines.append(f"- 길이: {_fmt_ts(v['duration'])}")
    lines.append(f"- 처리 상태: `{v['status']}`")
    lines.append(f"- 색인 시각: {v['created_at']}")
    lines.append("")

    lines.append("## 2. 금칙 검수 결과")
    if v["prohibited"]:
        lines.append("> ⚠️ **금칙 콘텐츠 감지됨**")
        lines.append("")
        lines.append(f"- 사유: {v['prohibited_reason'] or '미상'}")
        lines.append("- 권고 조치: 게시 보류 및 담당자 검토 필요")
    else:
        lines.append("- ✅ 특이사항 없음 (감지된 금칙 콘텐츠 없음)")
    lines.append("")

    lines.append("## 3. 자막 (교정본)")
    if segments:
        lines.append("| 시간 | 내용 |")
        lines.append("| --- | --- |")
        for s in segments:
            text = (s["text"] or "").replace("|", "\\|").replace("\n", " ")
            lines.append(f"| {_fmt_ts(s['start'])} | {text} |")
    else:
        lines.append("_자막 없음 (전사 실패 또는 무음)_")
    lines.append("")

    lines.append("## 4. 장면 분석")
    if scenes:
        for sc in scenes:
            lines.append(f"### {_fmt_ts(sc['ts'])}")
            lines.append(f"- {sc['description'] or '(설명 없음)'}")
            if sc["tags"]:
                lines.append(f"- 태그: {sc['tags']}")
            lines.append("")
    else:
        lines.append("_장면 분석 결과 없음_")
    lines.append("")

    lines.append("## 5. 색인 통계")
    lines.append(f"- 자막 세그먼트: {len(segments)}건")
    lines.append(f"- 분석 장면: {len(scenes)}건")
    lines.append("- 저장소: SQLite(FTS5) + ChromaDB(벡터) 이중 영속")
    lines.append("")

    content = "\n".join(lines)
    path = os.path.join(settings.manual_dir, f"{video_id}.md")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(content)
    return path
