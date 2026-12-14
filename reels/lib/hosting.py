"""Get a rendered clip to a public URL so Instagram can fetch it.

Instagram's Reels API does not accept a file upload — it fetches the video
from a URL you give it. Each backend here turns a local MP4 into such a URL.
"""

from __future__ import annotations

import mimetypes
from pathlib import Path
from typing import Any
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


# ── Supabase bucket management ────────────────────────────────────────

def _supabase_headers(service_key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {service_key}", "apikey": service_key}


def supabase_bucket_exists(url: str, service_key: str, bucket: str) -> bool:
    import requests  # type: ignore

    resp = requests.get(f"{url.rstrip('/')}/storage/v1/bucket/{bucket}",
                        headers=_supabase_headers(service_key), timeout=60)
    if resp.status_code == 200:
        return True
    if resp.status_code in (400, 404):
        return False
    raise HostingError(f"could not read bucket {bucket} ({resp.status_code}): {resp.text[:300]}")


def supabase_create_bucket(url: str, service_key: str, bucket: str, *,
                           size_limit_mb: int = 400) -> dict[str, Any]:
    """Create a public bucket Instagram can fetch reels from.

    Public is required: Instagram fetches the video anonymously, so a signed
    or private URL will not work. Only rendered clips go in here.
    """
    import requests  # type: ignore

    resp = requests.post(
        f"{url.rstrip('/')}/storage/v1/bucket",
        headers={**_supabase_headers(service_key), "Content-Type": "application/json"},
        json={
            "name": bucket,
            "id": bucket,
            "public": True,
            "file_size_limit": size_limit_mb * 1024 * 1024,
            "allowed_mime_types": ["video/mp4", "video/quicktime", "image/jpeg"],
        },
        timeout=60,
    )
    if resp.status_code >= 400:
        raise HostingError(f"could not create bucket {bucket} ({resp.status_code}): {resp.text[:300]}")
    return resp.json()


def supabase_delete(url: str, service_key: str, bucket: str, key: str) -> bool:
    import requests  # type: ignore

    resp = requests.delete(f"{url.rstrip('/')}/storage/v1/object/{bucket}/{quote(key)}",
                           headers=_supabase_headers(service_key), timeout=120)
    return resp.status_code < 400


def supabase_selftest(url: str, service_key: str, bucket: str,
                      log: Any = print) -> bool:
    """Create the bucket if needed, then prove a file lands and is public.

    This is the whole contract Instagram depends on, so it is worth checking
    once rather than discovering it during a publish.
    """
    import requests  # type: ignore

    if not (url and service_key):
        raise HostingError("SUPABASE_URL and SUPABASE_SERVICE_KEY must be set")

    if supabase_bucket_exists(url, service_key, bucket):
        log(f"  ✓ bucket '{bucket}' exists")
    else:
        supabase_create_bucket(url, service_key, bucket)
        log(f"  ✓ bucket '{bucket}' created (public, 400 MB per file, mp4/mov/jpeg)")

    key = "_selftest/hosting-check.mp4"
    probe = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64
    resp = requests.post(
        f"{url.rstrip('/')}/storage/v1/object/{bucket}/{quote(key)}",
        data=probe,
        headers={**_supabase_headers(service_key),
                 "Content-Type": "video/mp4", "x-upsert": "true"},
        timeout=120,
    )
    if resp.status_code >= 400:
        raise HostingError(f"upload failed ({resp.status_code}): {resp.text[:300]}")
    log("  ✓ upload with the service key works")

    public_url = f"{url.rstrip('/')}/storage/v1/object/public/{bucket}/{quote(key)}"
    # fetch with no credentials at all — exactly what Instagram does
    check = requests.get(public_url, timeout=60,
                         headers={"User-Agent": "reels-hosting-check"})
    ok = check.status_code == 200 and check.content[:12] == probe[:12]
    if ok:
        log(f"  ✓ the file is readable without credentials")
        log(f"    {public_url}")
    else:
        log(f"  ✗ public read failed ({check.status_code}) — the bucket is not public")

    supabase_delete(url, service_key, bucket, key)
    log("  ✓ test file removed")
    if not ok:
        raise HostingError(
            f"bucket '{bucket}' exists but its objects are not publicly readable. "
            "Instagram fetches reels anonymously, so the bucket must be public."
        )
    return True


def _upload_supabase(path: Path, url: str, service_key: str, bucket: str, key: str) -> str:
    if not (url and service_key):
        raise HostingError("SUPABASE_URL and SUPABASE_SERVICE_KEY must be set")
    import requests  # type: ignore

    if not supabase_bucket_exists(url, service_key, bucket):
        supabase_create_bucket(url, service_key, bucket)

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
