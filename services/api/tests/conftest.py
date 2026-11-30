import pytest

from visualseek_api.core.config import get_settings


@pytest.fixture(autouse=True)
def no_object_storage(monkeypatch: pytest.MonkeyPatch):
    """A developer's .env may name a real bucket; tests must never reach it."""
    for name in ("S3_ENDPOINT_URL", "S3_BUCKET", "S3_ACCESS_KEY", "S3_SECRET_KEY", "S3_PUBLIC_URL"):
        monkeypatch.setenv(name, "")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
