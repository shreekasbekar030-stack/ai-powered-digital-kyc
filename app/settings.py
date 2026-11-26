"""Runtime configuration. Secrets come from the environment, never from code."""

from functools import lru_cache
from typing import Literal

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Loads architecture section 13. Empty values fall back to these defaults.

    Document reading uses Groq's OpenAI-compatible API. `vision_api_key` may be
    empty. The process still starts, and extraction fails closed until a key is set.
    `GROQ_API_KEY` is accepted as another name for the same secret.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        env_ignore_empty=True,
        populate_by_name=True,
    )

    database_url: str = ""
    supabase_url: str = ""
    supabase_service_role_key: str = ""
    object_store: Literal["local", "supabase"] = "local"
    local_store_dir: str = "./.local-data"
    vision_api_base: str = "https://api.groq.com/openai/v1"
    vision_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("VISION_API_KEY", "GROQ_API_KEY"),
    )
    vision_model: str = "qwen/qwen3.8-27b"
    vision_timeout_seconds: float = 20
    embeddings_api_base: str = ""
    embeddings_api_key: str = ""
    embeddings_model: str = "text-embedding-3-small"
    face_matcher: Literal["local", "vision_fallback"] = "vision_fallback"
    reviewer_api_key: str = ""
    name_agree: float = 0.92
    name_review_floor: float = 0.80
    face_strong: float = 0.85
    face_weak: float = 0.60
    face_timeout_seconds: float = 10
    liveness_delta: float = 0.04
    min_image_edge: int = 800
    blur_min_variance: float = 80.0


@lru_cache
def get_settings() -> Settings:
    return Settings()
