"""Idempotent migration script to copy local uploaded media files to Cloudflare R2.

Safety guarantees:
- Never deletes original local files.
- Never automatically rewrites production database records.
- Requires explicit ``--confirm YES_MIGRATE_UPLOADS_TO_R2`` before uploading (unless ``--dry-run``).
- Safe to rerun: checks whether each object already exists in R2 with matching size.
"""

import argparse
import os
import sys
from typing import Dict, List

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from app.core.config import settings  # noqa: E402
from app.services import media_storage  # noqa: E402

CONFIRM_TOKEN = "YES_MIGRATE_UPLOADS_TO_R2"


def _object_exists_with_same_size(client, bucket: str, key: str, expected_size: int) -> bool:
    """Return True if the object already exists in R2 with matching ContentLength."""
    try:
        resp = client.head_object(Bucket=bucket, Key=key)
        return int(resp.get("ContentLength", -1)) == expected_size
    except Exception:
        return False


def migrate_uploads(
    upload_dir: str,
    dry_run: bool = False,
    confirm_token: str = "",
    r2_client=None,
) -> Dict[str, List[str]]:
    """Copy files from upload_dir to R2 under uploads/<filename> without deleting originals."""
    if not dry_run and confirm_token.strip() != CONFIRM_TOKEN:
        raise ValueError(
            f"Explicit confirmation required: pass --confirm {CONFIRM_TOKEN} or use --dry-run."
        )

    if not os.path.isdir(upload_dir):
        return {"uploaded": [], "skipped": [], "dry_run": []}

    entries = sorted(
        f for f in os.listdir(upload_dir)
        if os.path.isfile(os.path.join(upload_dir, f)) and not f.startswith(".")
    )
    results: Dict[str, List[str]] = {"uploaded": [], "skipped": [], "dry_run": []}

    if dry_run:
        for name in entries:
            results["dry_run"].append(f"uploads/{name}")
        return results

    bucket = (settings.R2_BUCKET_NAME or "").strip()
    if not bucket:
        raise ValueError("R2_BUCKET_NAME must be configured before migrating uploads.")
    client = r2_client or media_storage.get_r2_client()

    for name in entries:
        full_path = os.path.join(upload_dir, name)
        file_size = os.path.getsize(full_path)
        object_key = f"uploads/{name}"

        if _object_exists_with_same_size(client, bucket, object_key, file_size):
            results["skipped"].append(object_key)
            continue

        with open(full_path, "rb") as fh:
            data = fh.read()
        client.put_object(
            Bucket=bucket,
            Key=object_key,
            Body=data,
            ContentType=media_storage.guess_content_type(name),
            CacheControl="public, max-age=31536000, immutable",
        )
        results["uploaded"].append(object_key)

    return results


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Idempotently copy local uploads to Cloudflare R2.")
    parser.add_argument("--dry-run", action="store_true", help="List files that would be uploaded without connecting.")
    parser.add_argument("--confirm", default="", help=f"Must equal {CONFIRM_TOKEN} to perform uploads.")
    args = parser.parse_args(argv)

    summary = migrate_uploads(
        upload_dir=settings.UPLOAD_DIR,
        dry_run=args.dry_run,
        confirm_token=args.confirm,
    )
    print(
        f"Migration summary: uploaded={len(summary['uploaded'])}, "
        f"skipped={len(summary['skipped'])}, dry_run={len(summary['dry_run'])}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
