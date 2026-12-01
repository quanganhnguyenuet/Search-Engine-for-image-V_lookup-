from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_env: str = "development"
    log_level: str = "INFO"
    api_host: str = "0.0.0.0"
    api_port: int = 8000

    # Search and graph routes need a Supabase access token. Turn off only for local tools
    # that call the API without one, such as the evaluation scripts.
    require_login: bool = True
    supabase_url: str = ""

    qdrant_url: str = "http://localhost:6333"
    qdrant_api_key: str = ""
    # gRPC (port 6334): binary vectors on one multiplexed connection. Falls back to REST at
    # start-up if the port is unreachable; set QDRANT_PREFER_GRPC=false to force REST.
    qdrant_prefer_grpc: bool = True

    # products-v1 text search; off by default so tests do not load the encoder.
    search_enabled: bool = False
    search_artifact_dir: str = "data/processed/products-v1/search"
    search_collection: str = "products_v1_images"
    search_embed_device: str = "cuda"
    products_image_root: str = ""
    # Search by image: largest upload accepted (the web page shrinks photos to ~512 px first).
    search_image_max_bytes: int = 10 * 1024 * 1024

    # /admin: the change log, hidden images and releases (small, kept in git) ...
    admin_dir: str = "graph/admin"
    # ... and uploaded images with their vectors (data, not in git).
    admin_data_dir: str = "data/admin"
    # Cache of the 480 px copies served to grids; safe to delete.
    thumbs_dir: str = "data/thumbs"
    admin_upload_max_bytes: int = 10 * 1024 * 1024

    # S3-compatible object storage (Bizfly Simple Storage, Cloudflare R2, AWS S3, MinIO).
    # Leave s3_bucket empty to serve images from local disk.
    s3_endpoint_url: str = ""  # e.g. https://hn.ss.bfcplatform.vn
    s3_region: str = "hn"
    s3_bucket: str = ""
    s3_access_key: str = ""
    s3_secret_key: SecretStr = SecretStr("")
    # Optional public bucket/CDN base URL; when empty, API serves automatic SigV4 presigned URLs.
    s3_public_url: str = ""
    # CSV import: how new entities are classified and enriched (scripts/graph_classify.py,
    # graph_enrich.py). "router": through 9router, Codex enriches and Antigravity verifies each
    # value before it may enter the graph. "agy" (local CLI) and "api" (GEMINI_API_KEY in .env)
    # enrich without that second check; "off" labels nothing.
    admin_llm_engine: Literal["router", "agy", "api", "off"] = "router"
    nine_router_url: str = "http://127.0.0.1:20128/v1"
    nine_router_api: SecretStr = SecretStr("")  # NINE_ROUTER_API: key from the 9router dashboard
    admin_router_enrich_model: str = "cx/gpt-6.2-sol"
    admin_router_enrich_effort: str = "medium"
    # -medium caught as many planted errors as -high in a 5-product check, 10x faster.
    admin_router_verify_model: str = "ag/gemini-3.8-flash-medium"
    admin_router_timeout: int = 300
    # The import runs its steps at once: images downloaded and read side by side, and this many
    # labelling batches per model in flight (1 with the "api" engine, which is rate limited).
    admin_fetch_workers: int = Field(default=10, ge=1, le=32)
    admin_ocr_workers: int = Field(default=4, ge=1, le=16)
    admin_label_parallel: int = Field(default=3, ge=1, le=8)
    admin_agy_path: str = str(Path.home() / "AppData/Local/agy/bin/agy.exe")
    admin_agy_classify_model: str = "gemini-3.8-flash-medium"
    admin_agy_enrich_model: str = "gemini-3.8-flash-low"
    admin_agy_timeout: int = 300

    cors_origins: str = (
        "http://localhost:3000,http://127.0.0.1:3000,https://vlookup-web.onrender.com"
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
