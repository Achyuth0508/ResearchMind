from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


ROOT_ENV_FILE = Path(__file__).resolve().parents[3] / ".env"


class Settings(BaseSettings):
    supabase_url: str = ""
    supabase_anon_key: str = ""
    supabase_service_role_key: str = ""
    database_url: str = ""
    database_ssl_ca_cert: str = ""
    supabase_storage_bucket: str = "research-documents"
    max_upload_size_bytes: int = 20 * 1024 * 1024
    cors_origins: str = "http://localhost:3000"
    # Google Gemini (optional). Both default models are available on the free tier, which is rate-limited.
    gemini_api_key: str = ""
    gemini_chat_model: str = "gemini-3.5-flash-lite"
    gemini_embedding_model: str = "gemini-embedding-2"
    embedding_dimensions: int = 1536  # must match document_chunks.embedding (vector(1536))
    gemini_timeout_seconds: float = 60.0
    gemini_max_retries: int = 2
    gemini_embedding_batch_size: int = 50
    # Optional free fallback for answers (any OpenAI-compatible chat API; default: Groq free plan).
    # Used only when Gemini chat fails (quota, outage, timeout). Embeddings never fail over:
    # vectors from different models are not comparable.
    fallback_chat_api_key: str = ""
    fallback_chat_base_url: str = "https://api.groq.com/openai/v1"
    fallback_chat_model: str = "openai/gpt-oss-20b"
    # Document processing
    chunk_target_tokens: int = 350
    chunk_max_tokens: int = 500
    chunk_overlap_tokens: int = 50
    max_concurrent_jobs: int = 2  # background extraction/indexing jobs running at once
    research_mode_timeout_seconds: float = 20.0
    openalex_api_key: str = ""
    semantic_scholar_api_key: str = ""
    ocr_engine: str = "auto"  # auto | windows | tesseract | none
    ocr_language: str = ""  # e.g. en-US (Windows) or eng (Tesseract); empty = system default
    ocr_max_pages: int = 100
    ocr_dpi: int = 300

    model_config = SettingsConfigDict(env_file=ROOT_ENV_FILE, extra="ignore")

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def supabase_auth_configured(self) -> bool:
        return bool(
            self.supabase_url
            and self.supabase_anon_key
            and "YOUR_" not in self.supabase_url
            and "YOUR_" not in self.supabase_anon_key
        )

    @property
    def storage_configured(self) -> bool:
        return bool(
            self.supabase_auth_configured
            and self.supabase_service_role_key
            and "YOUR_" not in self.supabase_service_role_key
        )

    @property
    def fallback_configured(self) -> bool:
        return bool(self.fallback_chat_api_key and self.fallback_chat_base_url.startswith("https://") and self.fallback_chat_model)

    @property
    def gemini_configured(self) -> bool:
        return bool(self.gemini_api_key and "YOUR_" not in self.gemini_api_key)

    @property
    def database_configured(self) -> bool:
        return bool(self.database_url and "YOUR_" not in self.database_url)


@lru_cache
def get_settings() -> Settings:
    return Settings()
