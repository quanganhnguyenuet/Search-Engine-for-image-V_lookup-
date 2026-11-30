"""Unit tests for Bizfly / AWS S3-compatible image storage."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import httpx

from visualseek_api.application.s3_storage import (
    S3ImageStorage,
    guess_content_type,
    original_key,
    thumb_key,
)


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
    assert public_s3.url_for(aid, thumb=True) == f"https://hn.ss.bfcplatform.vn/vlookup-images/thumbs/480/ab/{aid}.webp"
    assert public_s3.url_for(aid, thumb=False) == f"https://hn.ss.bfcplatform.vn/vlookup-images/originals/ab/{aid}"

    private_s3 = S3ImageStorage(
        endpoint_url="https://hn.ss.bfcplatform.vn",
        region="hn",
        bucket="vlookup-images",
        access_key="AKIA123",
        secret_key="secret456",
    )
    fixed = datetime(2026, 11, 30, 12, 0, 0, tzinfo=UTC)
    presigned = private_s3.url_for(aid, thumb=True, now=fixed)
    assert presigned.startswith(f"https://hn.ss.bfcplatform.vn/vlookup-images/thumbs/480/ab/{aid}.webp?")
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
