"""Instagram Reels publishing via the Instagram Graph API.

Publishing a reel is a three-step handshake:
  1. create a media container pointing at a public video URL
  2. poll the container until Instagram has finished ingesting the video
  3. publish the container

Requires an Instagram *professional* (Business or Creator) account with a
long-lived token carrying `instagram_content_publish`.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

import requests  # type: ignore

GRAPH = "https://graph.facebook.com"


class InstagramError(RuntimeError):
    pass


@dataclass
class PublishResult:
    media_id: str
    permalink: str = ""
    container_id: str = ""


def _post(url: str, data: dict[str, Any], timeout: int = 120) -> dict[str, Any]:
    resp = requests.post(url, data=data, timeout=timeout)
    payload: dict[str, Any]
    try:
        payload = resp.json()
    except ValueError:
        raise InstagramError(f"non-JSON response ({resp.status_code}): {resp.text[:400]}")
    if "error" in payload:
        err = payload["error"]
        raise InstagramError(
            f"{err.get('type', 'Error')} {err.get('code', '')}: {err.get('message', '')} "
            f"({err.get('error_user_msg', '')})".strip()
        )
    return payload


def _get(url: str, params: dict[str, Any], timeout: int = 60) -> dict[str, Any]:
    resp = requests.get(url, params=params, timeout=timeout)
    try:
        payload = resp.json()
    except ValueError:
        raise InstagramError(f"non-JSON response ({resp.status_code}): {resp.text[:400]}")
    if "error" in payload:
        err = payload["error"]
        raise InstagramError(f"{err.get('type', 'Error')}: {err.get('message', '')}")
    return payload


def create_reel_container(ig_user_id: str, token: str, video_url: str, caption: str,
                          *, version: str = "v21.0", share_to_feed: bool = True,
                          cover_url: str = "", thumb_offset_ms: int | None = None,
                          audio_name: str = "") -> str:
    data: dict[str, Any] = {
        "media_type": "REELS",
        "video_url": video_url,
        "caption": caption[:2200],
        "share_to_feed": "true" if share_to_feed else "false",
        "access_token": token,
    }
    if cover_url:
        data["cover_url"] = cover_url
    elif thumb_offset_ms is not None:
        data["thumb_offset"] = str(thumb_offset_ms)
    if audio_name:
        data["audio_name"] = audio_name
    payload = _post(f"{GRAPH}/{version}/{ig_user_id}/media", data)
    container_id = payload.get("id")
    if not container_id:
        raise InstagramError(f"no container id in response: {payload}")
    return str(container_id)


def wait_for_container(container_id: str, token: str, *, version: str = "v21.0",
                       poll_seconds: int = 6, attempts: int = 60,
                       on_poll: Any = None) -> None:
    """Block until Instagram reports the container FINISHED, or raise."""
    for attempt in range(1, attempts + 1):
        payload = _get(
            f"{GRAPH}/{version}/{container_id}",
            {"fields": "status_code,status", "access_token": token},
        )
        code = payload.get("status_code", "")
        if on_poll:
            on_poll(attempt, code, payload.get("status", ""))
        if code == "FINISHED":
            return
        if code in {"ERROR", "EXPIRED"}:
            raise InstagramError(
                f"container {container_id} ended as {code}: {payload.get('status', '')}"
            )
        time.sleep(poll_seconds)
    raise InstagramError(
        f"container {container_id} was still {code or 'PENDING'} after "
        f"{attempts * poll_seconds}s — Instagram is still processing it; "
        "re-run publish later rather than creating a new container."
    )


def publish_container(ig_user_id: str, token: str, container_id: str,
                      *, version: str = "v21.0") -> PublishResult:
    payload = _post(
        f"{GRAPH}/{version}/{ig_user_id}/media_publish",
        {"creation_id": container_id, "access_token": token},
    )
    media_id = str(payload.get("id", ""))
    if not media_id:
        raise InstagramError(f"no media id in publish response: {payload}")
    permalink = ""
    try:
        info = _get(f"{GRAPH}/{version}/{media_id}",
                    {"fields": "permalink", "access_token": token})
        permalink = info.get("permalink", "")
    except InstagramError:
        pass  # the reel is live; the permalink is a nicety
    return PublishResult(media_id=media_id, permalink=permalink, container_id=container_id)


def publish_reel(ig_user_id: str, token: str, video_url: str, caption: str,
                 **kwargs: Any) -> PublishResult:
    version = kwargs.pop("version", "v21.0")
    poll_seconds = kwargs.pop("poll_seconds", 6)
    attempts = kwargs.pop("attempts", 60)
    on_poll = kwargs.pop("on_poll", None)
    container_id = create_reel_container(
        ig_user_id, token, video_url, caption, version=version, **kwargs
    )
    wait_for_container(container_id, token, version=version,
                       poll_seconds=poll_seconds, attempts=attempts, on_poll=on_poll)
    return publish_container(ig_user_id, token, container_id, version=version)


def quota_remaining(ig_user_id: str, token: str, *, version: str = "v21.0") -> dict[str, Any]:
    """Instagram allows 50 API-published posts per rolling 24h per account."""
    payload = _get(
        f"{GRAPH}/{version}/{ig_user_id}/content_publishing_limit",
        {"fields": "config,quota_usage", "access_token": token},
    )
    entry = (payload.get("data") or [{}])[0]
    used = int(entry.get("quota_usage", 0))
    total = int((entry.get("config") or {}).get("quota_total", 50))
    return {"used": used, "total": total, "remaining": max(total - used, 0)}


def whoami(ig_user_id: str, token: str, *, version: str = "v21.0") -> dict[str, Any]:
    return _get(f"{GRAPH}/{version}/{ig_user_id}",
                {"fields": "id,username,followers_count,media_count", "access_token": token})
