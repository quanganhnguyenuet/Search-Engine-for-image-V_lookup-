"""Bulk-sync local thumbnails and original corpus/admin images to Bizfly Simple Storage (S3).

Reads S3_ENDPOINT_URL, S3_REGION, S3_BUCKET, S3_ACCESS_KEY, S3_SECRET_KEY, S3_PUBLIC_URL from .env
or CLI flags. Uploads 480px WebP thumbnails first so grids work quickly, checkpoints progress in
``data/admin/s3_synced_<bucket>.txt`` so interrupted runs resume immediately.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services" / "api" / "src"))

from visualseek_api.application.s3_storage import (  # noqa: E402
    S3ImageStorage,
    detail_key,
    guess_content_type,
    original_key,
    thumb_key,
)
from visualseek_api.application.thumbnails import DETAIL_EDGE, THUMB_EDGE, thumbnail  # noqa: E402


def load_env(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        key, sep, value = line.partition("=")
        if sep and key.strip() and not key.startswith("#"):
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def collect_sources(artifacts: Path, image_root: Path, admin_data: Path) -> list[tuple[str, Path]]:
    items: dict[str, Path] = {}
    doc_texts = artifacts / "doc_texts.jsonl"
    if doc_texts.exists():
        for line in doc_texts.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            rel = row.get("image_path")
            if rel:
                p = (image_root / rel).resolve()
                if p.exists():
                    items[row["asset_id"]] = p

    uploads_log = admin_data / "uploads.jsonl"
    if uploads_log.exists():
        active: dict[str, str] = {}
        for line in uploads_log.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            if row.get("op") == "delete":
                active.pop(row["asset_id"], None)
            elif row.get("file"):
                active[row["asset_id"]] = row["file"]
        for asset_id, fname in active.items():
            p = admin_data / "uploads" / fname
            if p.exists():
                items[asset_id] = p
    return sorted(items.items())


def main() -> None:
    load_env(ROOT / ".env")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint", default=os.environ.get("S3_ENDPOINT_URL", ""))
    parser.add_argument("--region", default=os.environ.get("S3_REGION", "hn"))
    parser.add_argument("--bucket", default=os.environ.get("S3_BUCKET", ""))
    parser.add_argument("--access-key", default=os.environ.get("S3_ACCESS_KEY", ""))
    parser.add_argument("--secret-key", default=os.environ.get("S3_SECRET_KEY", ""))
    parser.add_argument("--public-url", default=os.environ.get("S3_PUBLIC_URL", ""))
    parser.add_argument("--only", choices=["all", "thumbs", "details", "originals"], default="all")
    parser.add_argument("--workers", type=int, default=16)
    parser.add_argument(
        "--limit", type=int, default=0, help="Upload at most N assets (for quick testing)"
    )
    args = parser.parse_args()

    if not (args.endpoint and args.bucket and args.access_key and args.secret_key):
        raise SystemExit(
            "Thiếu thông tin S3! Hãy khai báo S3_ENDPOINT_URL, S3_BUCKET, "
            "S3_ACCESS_KEY, S3_SECRET_KEY trong .env hoặc truyền qua tham số dòng lệnh."
        )

    artifacts = ROOT / "data/processed/products-v1/search"
    thumbs_dir = ROOT / os.environ.get("THUMBS_DIR", "data/thumbs")
    admin_data = ROOT / os.environ.get("ADMIN_DATA_DIR", "data/admin")
    env_img_root = os.environ.get("PRODUCTS_IMAGE_ROOT", "")
    image_root = (
        Path(env_img_root)
        if env_img_root
        else Path(
            json.loads((artifacts.parent / "manifest.json").read_text(encoding="utf-8"))[
                "image_root"
            ]
        )
    )

    sources = collect_sources(artifacts, image_root, admin_data)
    if args.limit > 0:
        sources = sources[: args.limit]

    s3 = S3ImageStorage(
        endpoint_url=args.endpoint,
        region=args.region,
        bucket=args.bucket,
        access_key=args.access_key,
        secret_key=args.secret_key,
        public_url=args.public_url,
    )
    public_acl = bool(args.public_url)

    checkpoint_file = admin_data / f"s3_synced_{args.bucket}.txt"
    checkpoint_file.parent.mkdir(parents=True, exist_ok=True)
    done_keys: set[str] = set()
    if checkpoint_file.exists():
        done_keys = {
            line.strip()
            for line in checkpoint_file.read_text(encoding="utf-8").splitlines()
            if line.strip()
        }
    lock = threading.Lock()

    def run_phase(kind: str) -> None:
        todo = [
            (asset_id, src) for asset_id, src in sources if f"{kind}:{asset_id}" not in done_keys
        ]
        if not todo:
            print(f"[{kind}] Tất cả {len(sources)} ảnh đã có trên S3 (bỏ qua).")
            return

        print(f"[{kind}] Đang đẩy {len(todo)}/{len(sources)} ảnh lên S3 ({args.workers} luồng)...")
        started = time.perf_counter()
        completed = 0
        failed = 0

        def upload_one(item: tuple[str, Path]) -> str:
            asset_id, src = item
            if kind == "thumb":
                tfile = thumbnail(src, asset_id, thumbs_dir, edge=THUMB_EDGE)
                raw = tfile.read_bytes()
                ctype = "image/webp" if tfile != src else guess_content_type(src, raw)
                key = thumb_key(asset_id)
            elif kind == "detail":
                tfile = thumbnail(src, asset_id, thumbs_dir, edge=DETAIL_EDGE)
                raw = tfile.read_bytes()
                ctype = "image/webp" if tfile != src else guess_content_type(src, raw)
                key = detail_key(asset_id)
            else:
                raw = src.read_bytes()
                ctype = guess_content_type(src, raw)
                key = original_key(asset_id)

            for attempt in range(4):
                try:
                    s3.put_bytes(key, raw, content_type=ctype, public_read=public_acl)
                    return f"{kind}:{asset_id}"
                except Exception:
                    if attempt == 3:
                        raise
                    time.sleep(1.5**attempt)
            return f"{kind}:{asset_id}"

        with checkpoint_file.open("a", encoding="utf-8", newline="\n") as ckpt:
            with ThreadPoolExecutor(max_workers=args.workers) as pool:
                futures = {pool.submit(upload_one, item): item[0] for item in todo}
                for fut in as_completed(futures):
                    try:
                        tag = fut.result()
                        with lock:
                            done_keys.add(tag)
                            ckpt.write(tag + "\n")
                            completed += 1
                            if completed % 250 == 0 or completed + failed == len(todo):
                                ckpt.flush()
                                elapsed = time.perf_counter() - started
                                rate = completed / max(elapsed, 0.1)
                                print(
                                    f"  [{kind}] {completed}/{len(todo)} xong "
                                    f"({rate:.1f} ảnh/giây, {elapsed:.0f}s)",
                                    flush=True,
                                )
                    except Exception as err:
                        with lock:
                            failed += 1
                            if failed <= 10:
                                print(f"  [LỖI] {futures[fut]}: {err}", flush=True)

        elapsed_total = time.perf_counter() - started
        print(
            f"[{kind}] Hoàn tất: {completed} thành công, {failed} lỗi trong {elapsed_total:.1f}s."
        )

    if args.only in ("all", "thumbs"):
        run_phase("thumb")
    if args.only in ("all", "details"):
        run_phase("detail")
    if args.only in ("all", "originals"):
        run_phase("orig")


if __name__ == "__main__":
    main()
