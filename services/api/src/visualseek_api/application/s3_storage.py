"""S3-compatible image storage (Bizfly Simple Storage, AWS S3, R2, MinIO) via AWS SigV4 + httpx.

Uses path-style addressing (``{endpoint}/{bucket}/{key}``), which Bizfly Simple Storage
(``https://hn.ss.bfcplatform.vn``) and MinIO support without wildcard DNS setup, and generates
presigned GET URLs in pure CPU when ``s3_public_url`` is not configured (works even on private
buckets).
"""

from __future__ import annotations

import hashlib
import hmac
import mimetypes
import threading
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import quote, urlencode, urlparse

import httpx
import structlog

from visualseek_api.application.thumbnails import DETAIL_EDGE, THUMB_EDGE, thumbnail
from visualseek_api.core.config import Settings

logger = structlog.get_logger(__name__)

IMMUTABLE_CACHE = "public, max-age=31536000, immutable"
# Floor signing timestamps to 30-minute buckets with a 2-hour expiry: every request within a
# 30-minute window gets the exact same URL (at least 90 minutes left), so browser cache hits.
PRESIGN_BUCKET_SECONDS = 1800
PRESIGN_EXPIRES_SECONDS = 7200
SYNC_CHECK_INTERVAL = 2.0

ImageVariant = Literal["orig", "thumb", "detail"]


def _bucketed_now() -> datetime:
    ts = int(datetime.now(UTC).timestamp())
    floored = (ts // PRESIGN_BUCKET_SECONDS) * PRESIGN_BUCKET_SECONDS
    return datetime.fromtimestamp(floored, tz=UTC)


def _sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _hmac(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


@lru_cache(maxsize=8)
def _signing_key(secret: str, date_stamp: str, region: str, service: str = "s3") -> bytes:
    k_date = _hmac(("AWS4" + secret).encode("utf-8"), date_stamp)
    k_region = _hmac(k_date, region)
    k_service = _hmac(k_region, service)
    return _hmac(k_service, "aws4_request")


def original_key(asset_id: str) -> str:
    return f"originals/{asset_id[:2]}/{asset_id}"


def thumb_key(asset_id: str) -> str:
    return f"thumbs/{THUMB_EDGE}/{asset_id[:2]}/{asset_id}.webp"


def detail_key(asset_id: str) -> str:
    return f"thumbs/{DETAIL_EDGE}/{asset_id[:2]}/{asset_id}.webp"


def key_for_variant(asset_id: str, variant: ImageVariant) -> str:
    if variant == "thumb":
        return thumb_key(asset_id)
    if variant == "detail":
        return detail_key(asset_id)
    return original_key(asset_id)


def guess_content_type(path: Path, data: bytes | None = None) -> str:
    if data:
        if data.startswith(b"\xff\xd8\xff"):
            return "image/jpeg"
        if data.startswith(b"\x89PNG\r\n\x1a\n"):
            return "image/png"
        if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            return "image/webp"
        if data.startswith((b"GIF87a", b"GIF89a")):
            return "image/gif"
    guessed, _ = mimetypes.guess_type(path.name)
    return guessed or "application/octet-stream"


@dataclass
class S3ImageStorage:
    endpoint_url: str
    region: str
    bucket: str
    access_key: str
    secret_key: str
    public_url: str = ""
    admin_data_dir: Path | None = None
    client: httpx.Client = field(
        default_factory=lambda: httpx.Client(
            timeout=httpx.Timeout(30.0, connect=10.0),
            limits=httpx.Limits(max_connections=32, max_keepalive_connections=16),
        ),
        repr=False,
    )
    _synced_mtime: float = field(default=-1.0, init=False, repr=False)
    _synced_checked_at: float = field(default=0.0, init=False, repr=False)
    _synced_tags: set[str] = field(default_factory=set, init=False, repr=False)
    _sync_lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)
    _inflight_details: set[str] = field(default_factory=set, init=False, repr=False)

    def _refresh_synced(self) -> bool:
        """Refresh the in-memory checkpoint set at most once every SYNC_CHECK_INTERVAL seconds.
        Returns True when a checkpoint file exists on disk."""
        if self.admin_data_dir is None:
            return False
        now = time.monotonic()
        if self._synced_mtime >= 0 and (now - self._synced_checked_at) < SYNC_CHECK_INTERVAL:
            return True
        ckpt = self.admin_data_dir / f"s3_synced_{self.bucket}.txt"
        self._synced_checked_at = now
        if not ckpt.exists():
            return False
        try:
            mtime = ckpt.stat().st_mtime
            if mtime != self._synced_mtime:
                with self._sync_lock:
                    self._synced_tags = {
                        line.strip()
                        for line in ckpt.read_text(encoding="utf-8").splitlines()
                        if line.strip()
                    }
                    self._synced_mtime = mtime
        except OSError:
            return False
        return True

    def has_synced(
        self,
        asset_id: str,
        *,
        thumb: bool = False,
        variant: ImageVariant | None = None,
        has_local_fallback: bool = True,
    ) -> bool:
        """When a local fallback exists on this machine, redirect to S3 only for objects already
        recorded in ``s3_synced_<bucket>.txt`` so partial/in-progress uploads never show broken
        images. ``detail`` (1200px) is generated lazily unless pre-pushed, so it always checks
        the checkpoint; ``orig`` and ``thumb`` are pre-populated on S3 when running headless."""
        kind: ImageVariant = variant or ("thumb" if thumb else "orig")
        has_ckpt = self._refresh_synced()
        if kind == "detail":
            return has_ckpt and f"detail:{asset_id}" in self._synced_tags
        if has_ckpt and f"{kind}:{asset_id}" in self._synced_tags:
            return True
        if not has_local_fallback or self.admin_data_dir is None:
            return True
        return False

    def _record_synced(
        self, asset_id: str, variants: tuple[ImageVariant, ...] = ("thumb", "orig")
    ) -> None:
        if self.admin_data_dir is None:
            return
        ckpt = self.admin_data_dir / f"s3_synced_{self.bucket}.txt"
        tags = [f"{kind}:{asset_id}" for kind in variants]
        with self._sync_lock:
            missing = [tag for tag in tags if tag not in self._synced_tags]
            if not missing and self._synced_mtime >= 0:
                return
            try:
                ckpt.parent.mkdir(parents=True, exist_ok=True)
                with ckpt.open("a", encoding="utf-8", newline="\n") as handle:
                    for tag in missing or tags:
                        handle.write(f"{tag}\n")
                # The mtime stays untouched: the next refresh rereads the whole file, so a write
                # made before the first read (or beside a push script) hides no earlier tags.
                self._synced_tags.update(tags)
            except OSError:
                pass

    @property
    def _base(self) -> str:
        return self.endpoint_url.rstrip("/")

    @property
    def _host(self) -> str:
        parsed = urlparse(self._base)
        return parsed.netloc

    def _object_path(self, key: str) -> str:
        base_path = urlparse(self._base).path.rstrip("/")
        clean_key = quote(key.lstrip("/"), safe="/-_.~")
        bucket_enc = quote(self.bucket, safe="-_.")
        return f"{base_path}/{bucket_enc}/{clean_key}"

    def _object_url(self, key: str) -> str:
        parsed = urlparse(self._base)
        return f"{parsed.scheme}://{parsed.netloc}{self._object_path(key)}"

    def url_for(
        self,
        asset_id: str,
        *,
        thumb: bool = False,
        variant: ImageVariant | None = None,
        now: datetime | None = None,
    ) -> str:
        """Public CDN URL when ``public_url`` is set, else a bucketed SigV4 presigned URL."""
        kind: ImageVariant = variant or ("thumb" if thumb else "orig")
        key = key_for_variant(asset_id, kind)
        if self.public_url:
            clean_key = quote(key.lstrip("/"), safe="/-_.~")
            return f"{self.public_url.rstrip('/')}/{clean_key}"
        return self.presign_get(key, expires=PRESIGN_EXPIRES_SECONDS, now=now)

    def presign_get(
        self, key: str, expires: int = PRESIGN_EXPIRES_SECONDS, now: datetime | None = None
    ) -> str:
        dt = now.astimezone(UTC) if now is not None else _bucketed_now()
        amz_date = dt.strftime("%Y%m%dT%H%M%SZ")
        date_stamp = dt.strftime("%Y%m%d")
        credential_scope = f"{date_stamp}/{self.region}/s3/aws4_request"
        canonical_uri = self._object_path(key)
        params = [
            ("X-Amz-Algorithm", "AWS4-HMAC-SHA256"),
            ("X-Amz-Credential", f"{self.access_key}/{credential_scope}"),
            ("X-Amz-Date", amz_date),
            ("X-Amz-Expires", str(expires)),
            ("X-Amz-SignedHeaders", "host"),
        ]
        params.sort(key=lambda item: item[0])
        canonical_querystring = urlencode(params, quote_via=quote)
        canonical_headers = f"host:{self._host}\n"
        canonical_request = "\n".join(
            [
                "GET",
                canonical_uri,
                canonical_querystring,
                canonical_headers,
                "host",
                "UNSIGNED-PAYLOAD",
            ]
        )
        string_to_sign = "\n".join(
            [
                "AWS4-HMAC-SHA256",
                amz_date,
                credential_scope,
                _sha256_hex(canonical_request.encode("utf-8")),
            ]
        )
        sig_key = _signing_key(self.secret_key, date_stamp, self.region)
        signature = hmac.new(sig_key, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
        parsed = urlparse(self._base)
        return f"{parsed.scheme}://{parsed.netloc}{canonical_uri}?{canonical_querystring}&X-Amz-Signature={signature}"

    def _signed_headers(
        self,
        method: str,
        key: str,
        payload_hash: str,
        extra_headers: dict[str, str] | None = None,
        now: datetime | None = None,
    ) -> dict[str, str]:
        dt = (now or datetime.now(UTC)).astimezone(UTC)
        amz_date = dt.strftime("%Y%m%dT%H%M%SZ")
        date_stamp = dt.strftime("%Y%m%d")
        headers = {
            "host": self._host,
            "x-amz-content-sha256": payload_hash,
            "x-amz-date": amz_date,
        }
        if extra_headers:
            for k, v in extra_headers.items():
                headers[k.lower()] = v.strip()
        sorted_keys = sorted(headers.keys())
        canonical_headers = "".join(f"{k}:{headers[k]}\n" for k in sorted_keys)
        signed_headers = ";".join(sorted_keys)
        canonical_request = "\n".join(
            [
                method.upper(),
                self._object_path(key),
                "",
                canonical_headers,
                signed_headers,
                payload_hash,
            ]
        )
        credential_scope = f"{date_stamp}/{self.region}/s3/aws4_request"
        string_to_sign = "\n".join(
            [
                "AWS4-HMAC-SHA256",
                amz_date,
                credential_scope,
                _sha256_hex(canonical_request.encode("utf-8")),
            ]
        )
        sig_key = _signing_key(self.secret_key, date_stamp, self.region)
        signature = hmac.new(sig_key, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
        auth = (
            f"AWS4-HMAC-SHA256 Credential={self.access_key}/{credential_scope}, "
            f"SignedHeaders={signed_headers}, Signature={signature}"
        )
        out = {k: v for k, v in headers.items() if k != "host"}
        out["Authorization"] = auth
        return out

    def put_bytes(
        self,
        key: str,
        data: bytes,
        content_type: str = "application/octet-stream",
        public_read: bool = False,
        cache_control: str = IMMUTABLE_CACHE,
    ) -> None:
        payload_hash = _sha256_hex(data)
        extra = {
            "content-type": content_type,
            "cache-control": cache_control,
        }
        if public_read:
            extra["x-amz-acl"] = "public-read"
        headers = self._signed_headers("PUT", key, payload_hash, extra_headers=extra)
        resp = self.client.put(self._object_url(key), content=data, headers=headers)
        if resp.status_code not in (200, 201, 204):
            raise RuntimeError(f"S3 PUT {key} failed ({resp.status_code}): {resp.text[:200]}")

    def head_exists(self, key: str) -> bool:
        empty_hash = _sha256_hex(b"")
        headers = self._signed_headers("HEAD", key, empty_hash)
        resp = self.client.head(self._object_url(key), headers=headers)
        if resp.status_code == 200:
            return True
        if resp.status_code == 404:
            return False
        raise RuntimeError(f"S3 HEAD {key} failed ({resp.status_code})")

    def delete_key(self, key: str) -> None:
        empty_hash = _sha256_hex(b"")
        headers = self._signed_headers("DELETE", key, empty_hash)
        resp = self.client.delete(self._object_url(key), headers=headers)
        if resp.status_code not in (200, 202, 204, 404):
            raise RuntimeError(f"S3 DELETE {key} failed ({resp.status_code}): {resp.text[:200]}")

    def get_bytes(self, key: str) -> tuple[bytes, str] | None:
        empty_hash = _sha256_hex(b"")
        headers = self._signed_headers("GET", key, empty_hash)
        resp = self.client.get(self._object_url(key), headers=headers)
        if resp.status_code == 200:
            ctype = resp.headers.get("content-type") or guess_content_type(Path(key), resp.content)
            return resp.content, ctype
        if resp.status_code == 404:
            return None
        raise RuntimeError(f"S3 GET {key} failed ({resp.status_code})")

    def upload_detail(self, asset_id: str, data: bytes, content_type: str = "image/webp") -> None:
        """Upload a 1200px detail copy to S3 and record ``detail:<asset_id>`` in the checkpoint."""
        self.put_bytes(
            detail_key(asset_id),
            data,
            content_type=content_type,
            public_read=bool(self.public_url),
        )
        self._record_synced(asset_id, variants=("detail",))

    def upload_detail_async(
        self, asset_id: str, data: bytes, content_type: str = "image/webp"
    ) -> None:
        """Upload a generated 1200px copy in the background once per asset."""
        with self._sync_lock:
            if f"detail:{asset_id}" in self._synced_tags or asset_id in self._inflight_details:
                return
            self._inflight_details.add(asset_id)

        def _worker() -> None:
            try:
                self.upload_detail(asset_id, data, content_type=content_type)
            except Exception as error:
                logger.warning("s3_detail_upload_failed", asset_id=asset_id, error=str(error)[:200])
            finally:
                with self._sync_lock:
                    self._inflight_details.discard(asset_id)

        threading.Thread(target=_worker, name=f"s3-detail-{asset_id[:8]}", daemon=True).start()

    def media_urls(
        self, asset_id: str, *, known_asset: bool, has_local_fallback: bool
    ) -> dict[str, str]:
        """Direct S3 URLs for synced variants, falling back to API routes when needed."""
        base = f"/api/v1/images/{asset_id}"
        out: dict[str, str] = {"image_url": base}
        if not known_asset:
            return out
        now = _bucketed_now()
        if self.has_synced(asset_id, variant="thumb", has_local_fallback=has_local_fallback):
            out["thumb_url"] = self.url_for(asset_id, variant="thumb", now=now)
        if self.has_synced(asset_id, variant="detail", has_local_fallback=has_local_fallback):
            out["detail_url"] = self.url_for(asset_id, variant="detail", now=now)
        else:
            out["detail_url"] = f"{base}?w={DETAIL_EDGE}"
        if self.has_synced(asset_id, variant="orig", has_local_fallback=has_local_fallback):
            out["full_url"] = self.url_for(asset_id, variant="orig", now=now)
        return out

    def upload_asset(self, asset_id: str, source: Path, thumbs_dir: Path) -> None:
        """Upload the original image plus its 480px and 1200px WebP copies to S3."""
        raw = source.read_bytes()
        ctype = guess_content_type(source, raw)
        public_acl = bool(self.public_url)
        self.put_bytes(original_key(asset_id), raw, content_type=ctype, public_read=public_acl)
        for edge, key in ((THUMB_EDGE, thumb_key(asset_id)), (DETAIL_EDGE, detail_key(asset_id))):
            resized = thumbnail(source, asset_id, thumbs_dir, edge=edge)
            if resized == source:
                self.put_bytes(key, raw, content_type=ctype, public_read=public_acl)
            else:
                self.put_bytes(
                    key, resized.read_bytes(), content_type="image/webp", public_read=public_acl
                )
        self._record_synced(asset_id, variants=("thumb", "detail", "orig"))

    def delete_asset(self, asset_id: str) -> None:
        for key in (original_key(asset_id), thumb_key(asset_id), detail_key(asset_id)):
            try:
                self.delete_key(key)
            except Exception as error:
                logger.warning("s3_delete_failed", key=key, error=str(error)[:200])


@lru_cache(maxsize=4)
def _cached_storage(
    endpoint_url: str,
    region: str,
    bucket: str,
    access_key: str,
    secret_key: str,
    public_url: str,
    admin_data_dir: str,
) -> S3ImageStorage:
    return S3ImageStorage(
        endpoint_url=endpoint_url,
        region=region or "hn",
        bucket=bucket,
        access_key=access_key,
        secret_key=secret_key,
        public_url=public_url,
        admin_data_dir=Path(admin_data_dir) if admin_data_dir else None,
    )


def get_s3_storage(settings: Settings) -> S3ImageStorage | None:
    if not (
        settings.s3_endpoint_url
        and settings.s3_bucket
        and settings.s3_access_key
        and settings.s3_secret_key.get_secret_value()
    ):
        return None
    return _cached_storage(
        settings.s3_endpoint_url,
        settings.s3_region,
        settings.s3_bucket,
        settings.s3_access_key,
        settings.s3_secret_key.get_secret_value(),
        settings.s3_public_url,
        settings.admin_data_dir,
    )
