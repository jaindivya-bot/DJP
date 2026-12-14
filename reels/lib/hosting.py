"""Get a rendered clip to a public URL so Instagram can fetch it.

Instagram's Reels API does not accept a file upload — it fetches the video
from a URL you give it. Each backend here turns a local MP4 into such a URL.
"""

from __future__ import annotations

import mimetypes
from pathlib import Path
from urllib.parse import quote


class HostingError(RuntimeError):
    pass


def upload(path: Path, *, backend: str, bucket: str = "", prefix: str = "",
           endpoint_url: str = "", public_base_url: str = "",
           supabase_url: str = "", supabase_key: str = "",
           key: str = "") -> str:
    """Return a publicly reachable https URL for `path`."""
    path = Path(path)
    if not path.exists():
        raise HostingError(f"clip not found: {path}")
    key = key or f"{prefix.strip('/')}/{path.name}".strip("/")

    if backend == "base_url":
        if not public_base_url:
            raise HostingError("REELS_PUBLIC_BASE_URL must be set for backend=base_url")
        return f"{public_base_url.rstrip('/')}/{quote(path.name)}"

    if backend in {"s3", "r2"}:
        return _upload_s3(path, bucket, key, endpoint_url, public_base_url)

    if backend == "supabase":
        return _upload_supabase(path, supabase_url, supabase_key, bucket or "reels", key)

    raise HostingError(
        f"unknown or unconfigured upload backend {backend!r}. "
        "Set REELS_UPLOAD_BACKEND to one of: s3, r2, supabase, base_url."
    )


def _upload_s3(path: Path, bucket: str, key: str, endpoint_url: str,
               public_base_url: str) -> str:
    if not bucket:
        raise HostingError("REELS_S3_BUCKET must be set")
    try:
        import boto3  # type: ignore
    except ImportError as exc:
        raise HostingError("pip install boto3 to use the s3/r2 backend") from exc

    client = boto3.client("s3", endpoint_url=endpoint_url or None)
    content_type = mimetypes.guess_type(path.name)[0] or "video/mp4"
    extra = {"ContentType": content_type}
    client.upload_file(str(path), bucket, key, ExtraArgs=extra)

    if public_base_url:
        return f"{public_base_url.rstrip('/')}/{quote(key)}"
    if endpoint_url:  # R2 and other S3-compatible hosts need an explicit public base
        raise HostingError(
            "REELS_PUBLIC_BASE_URL must be set for an S3-compatible endpoint "
            "(the bucket's public / custom-domain URL)."
        )
    region = client.meta.region_name or "us-east-1"
    return f"https://{bucket}.s3.{region}.amazonaws.com/{quote(key)}"


def _upload_supabase(path: Path, url: str, service_key: str, bucket: str, key: str) -> str:
    if not (url and service_key):
        raise HostingError("SUPABASE_URL and SUPABASE_SERVICE_KEY must be set")
    import requests  # type: ignore

    endpoint = f"{url.rstrip('/')}/storage/v1/object/{bucket}/{quote(key)}"
    with open(path, "rb") as fh:
        resp = requests.post(
            endpoint,
            data=fh,
            headers={
                "Authorization": f"Bearer {service_key}",
                "Content-Type": "video/mp4",
                "x-upsert": "true",
            },
            timeout=600,
        )
    if resp.status_code >= 400:
        raise HostingError(f"supabase upload failed ({resp.status_code}): {resp.text[:400]}")
    return f"{url.rstrip('/')}/storage/v1/object/public/{bucket}/{quote(key)}"
