"""Public source identity; no provider credentials or account configuration."""
from pydantic import BaseModel


class ReleaseResponse(BaseModel):
    commit: str | None
