"""환경설정. 키는 여기서 들고 있지 않고, 사용 시점에 clients.py가 지연 초기화한다."""
import os
from functools import lru_cache

from dotenv import load_dotenv

load_dotenv()


class Settings:
    def __init__(self) -> None:
        self.data_dir = os.getenv("DATA_DIR", "data")
        self.upload_dir = os.path.join(self.data_dir, "uploads")
        self.frame_dir = os.path.join(self.data_dir, "frames")
        self.audio_dir = os.path.join(self.data_dir, "audio")
        self.manual_dir = os.path.join(self.data_dir, "manuals")
        self.chroma_dir = os.path.join(self.data_dir, "chroma")
        self.sqlite_path = os.path.join(self.data_dir, "archive.db")

        # 모델명 (지연 초기화 대상은 키이고, 모델명은 설정값)
        self.gpt_model = os.getenv("GPT_MODEL", "gpt-5.5")
        self.vision_model = os.getenv("VISION_MODEL", "gpt-5.5")
        self.embedding_model = os.getenv("EMBEDDING_MODEL", "text-embedding-3-small")
        self.transcribe_model = os.getenv("TRANSCRIBE_MODEL", "whisper-1")

        # 파이프라인 파라미터
        self.frame_interval = int(os.getenv("FRAME_INTERVAL_SECONDS", "10"))
        self.prohibited_max_frames = int(os.getenv("PROHIBITED_MAX_FRAMES", "12"))
        self.scene_max_frames = int(os.getenv("SCENE_MAX_FRAMES", "24"))

        # 영속 디렉터리 보장
        for d in (
            self.data_dir,
            self.upload_dir,
            self.frame_dir,
            self.audio_dir,
            self.manual_dir,
            self.chroma_dir,
        ):
            os.makedirs(d, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    return Settings()
