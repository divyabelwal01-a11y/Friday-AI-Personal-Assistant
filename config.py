
"""Central configuration. Secrets and API keys are read from environment variables only."""
import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


def _bool(name, default):
    return os.getenv(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


class Config:
    INSTANCE_DIR = str(BASE_DIR / "instance")
    SECRET_KEY = os.getenv("SECRET_KEY", "")
    SQLALCHEMY_DATABASE_URI = os.getenv("DATABASE_URL") or (
        "sqlite:///" + (BASE_DIR / "instance" / "jarvis.db").as_posix()
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    UPLOAD_FOLDER = str(BASE_DIR / "instance" / "uploads")
    MAX_CONTENT_LENGTH = int(os.getenv("MAX_UPLOAD_MB", "15")) * 1024 * 1024
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = _bool("SESSION_COOKIE_SECURE", False)
    PERMANENT_SESSION_LIFETIME = 60 * 60 * 24 * 7
    WTF_CSRF_TIME_LIMIT = None
    LOCAL_AUTOMATION_ONLY = _bool("LOCAL_AUTOMATION_ONLY", True)
    EXTRA_ALLOWED_FOLDERS = [p for p in os.getenv("EXTRA_ALLOWED_FOLDERS", "").split(os.pathsep) if p]
    ALLOW_ALL_DRIVES = _bool("ALLOW_ALL_DRIVES", True)  # let Jarvis open folders/files on any local drive
    TESTING = False
