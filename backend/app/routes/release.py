import os
from pathlib import Path
import re

from fastapi import APIRouter, Response
from app.schemas.release import ReleaseResponse

router = APIRouter()


def release_commit() -> str | None:
    # Render sets this from the source checkout. The image fallback is baked
    # from backend source bytes by the Docker build, never from an HTTP request.
    value = os.environ.get("RENDER_GIT_COMMIT", "")
    if not value:
        path = Path(__file__).resolve().parents[1] / "release_commit.txt"
        value = path.read_text().strip() if path.is_file() else ""
    return value if re.fullmatch(r"[0-9a-f]{40}", value) else None


@router.get("/release", response_model=ReleaseResponse, summary="Public deployed source identity")
def release(response: Response):
    response.headers["Cache-Control"] = "no-store"
    return ReleaseResponse(commit=release_commit())
