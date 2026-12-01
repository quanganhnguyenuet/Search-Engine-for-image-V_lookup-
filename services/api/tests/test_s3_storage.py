"""Unit tests for Bizfly / AWS S3-compatible image storage."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import httpx

from visualseek_api.application.s3_storage import (
    S3ImageStorage,
    detail_key,
    guess_content_type,
    original_key,
    thumb_key,
)
from visualseek_retrieval.qdrant_store import KEEPALIVE_SECONDS, connect


def test_keys_and_urls():
    aid = "ab" + "cd" * 31
    assert original_key(aid) == f"originals/ab/{aid}"
    assert thumb_key(aid) == f"thumbs/480/ab/{aid}.webp"

    public_s3 = S3ImageStorage(
        endpoint_url="https://hn.ss.bfcplatform.vn",
        region="hn",
        bucket="vlookup-images",
        access_key="AKIA123",
        secret_key="secret456",
        public_url="https://hn.ss.bfcplatform.vn/vlookup-images",
    )
    assert (
        public_s3.url_for(aid, thumb=True)
        == f"https://hn.ss.bfcplatform.vn/vlookup-images/thumbs/480/ab/{aid}.webp"
    )
    assert (
        public_s3.url_for(aid, thumb=False)
        == f"https://hn.ss.bfcplatform.vn/vlookup-images/originals/ab/{aid}"
    )

    private_s3 = S3ImageStorage(
        endpoint_url="https://hn.ss.bfcplatform.vn",
        region="hn",
        bucket="vlookup-images",
        access_key="AKIA123",
        secret_key="secret456",
    )
    fixed = datetime(2026, 11, 30, 12, 0, 0, tzinfo=UTC)
    presigned = private_s3.url_for(aid, thumb=True, now=fixed)
    assert presigned.startswith(
        f"https://hn.ss.bfcplatform.vn/vlookup-images/thumbs/480/ab/{aid}.webp?"
    )
    assert "X-Amz-Algorithm=AWS4-HMAC-SHA256" in presigned
    assert "X-Amz-Credential=AKIA123%2F20261130%2Fhn%2Fs3%2Faws4_request" in presigned
    assert "X-Amz-Signature=" in presigned


def test_put_head_and_delete_with_mock_transport():
    seen: list[httpx.Request] = []
    store: dict[str, bytes] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        path = request.url.path
        if request.method == "PUT":
            assert request.headers["Authorization"].startswith("AWS4-HMAC-SHA256 ")
            store[path] = request.content
            return httpx.Response(200)
        if request.method == "HEAD":
            return httpx.Response(200 if path in store else 404)
        if request.method == "DELETE":
            store.pop(path, None)
            return httpx.Response(204)
        return httpx.Response(405)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    s3 = S3ImageStorage(
        endpoint_url="https://hn.ss.bfcplatform.vn",
        region="hn",
        bucket="vlookup-images",
        access_key="AKIA123",
        secret_key="secret456",
        public_url="https://hn.ss.bfcplatform.vn/vlookup-images",
        client=client,
    )
    aid = "ef" + "01" * 31
    key = thumb_key(aid)
    assert s3.head_exists(key) is False

    s3.put_bytes(key, b"RIFF\x00\x00\x00\x00WEBPfake", content_type="image/webp", public_read=True)
    assert s3.head_exists(key) is True
    assert seen[-2].headers.get("x-amz-acl") == "public-read"
    assert seen[-2].headers.get("content-type") == "image/webp"

    s3.delete_asset(aid)
    assert s3.head_exists(key) is False


def test_guess_content_type():
    assert guess_content_type(Path("a.bin"), b"\xff\xd8\xff\xe0abc") == "image/jpeg"
    assert guess_content_type(Path("a.bin"), b"\x89PNG\r\n\x1a\nabc") == "image/png"
    assert guess_content_type(Path("a.bin"), b"RIFF1234WEBPabc") == "image/webp"


def test_presigned_urls_stay_stable_within_bucket_and_media_urls_follow_sync(tmp_path):
    aid = "ab" + "cd" * 31
    assert detail_key(aid) == f"thumbs/1200/ab/{aid}.webp"
    ckpt = tmp_path / "s3_synced_vlookup-images.txt"
    ckpt.write_text(f"thumb:{aid}\norig:{aid}\n", encoding="utf-8")

    s3 = S3ImageStorage(
        endpoint_url="https://hn.ss.bfcplatform.vn",
        region="hn",
        bucket="vlookup-images",
        access_key="AKIA123",
        secret_key="secret456",
        admin_data_dir=tmp_path,
    )
    first = s3.url_for(aid, variant="thumb")
    second = s3.url_for(aid, variant="thumb")
    assert first == second

    urls = s3.media_urls(aid, known_asset=True, has_local_fallback=True)
    base = "https://hn.ss.bfcplatform.vn/vlookup-images"
    assert urls["image_url"] == f"/api/v1/images/{aid}"
    assert urls["thumb_url"].startswith(f"{base}/thumbs/480/ab/{aid}.webp?")
    assert urls["full_url"].startswith(f"{base}/originals/ab/{aid}?")
    # Not synced at 1200px yet -> falls back to on-demand API endpoint
    assert urls["detail_url"] == f"/api/v1/images/{aid}?w=1200"

    s3._record_synced(aid, variants=("detail",))
    after = s3.media_urls(aid, known_asset=True, has_local_fallback=True)
    assert after["detail_url"].startswith(f"{base}/thumbs/1200/ab/{aid}.webp?")


def test_write_before_the_first_read_keeps_earlier_synced_tags(tmp_path):
    old, new = "a" * 64, "b" * 64
    ckpt = tmp_path / "s3_synced_vlookup-images.txt"
    ckpt.write_text(f"thumb:{old}\n", encoding="utf-8")
    s3 = S3ImageStorage(
        endpoint_url="https://hn.ss.bfcplatform.vn",
        region="hn",
        bucket="vlookup-images",
        access_key="AKIA123",
        secret_key="secret456",
        admin_data_dir=tmp_path,
    )
    s3._record_synced(new)
    assert s3.has_synced(old, variant="thumb")
    assert s3.has_synced(new, variant="thumb")


def test_qdrant_tunnel_keeps_pooled_connections_and_dedicated_grpc_port():
    client = connect("http://127.0.0.1:16333", None, prefer_grpc=False)
    try:
        pool = client._client.http.client._client._transport._pool
        assert pool._max_keepalive_connections == 4
        assert pool._keepalive_expiry == KEEPALIVE_SECONDS
        assert client._client._grpc_port == 16334
    finally:
        client.close()
