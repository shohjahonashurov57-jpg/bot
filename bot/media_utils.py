from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
import time
import uuid
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from urllib.parse import parse_qs, urlparse

logger = logging.getLogger(__name__)

# Generic URL detector to distinguish unsupported links from music search text
ANY_URL_RE = re.compile(
    r"(?:https?://|www\.)[^\s<>\"']+|"
    r"\b(?:tiktok\.com|vm\.tiktok\.com|vt\.tiktok\.com|instagram\.com|instagr\.am|"
    r"youtube\.com|youtu\.be|music\.youtube\.com)/\S+",
    re.IGNORECASE,
)

TIKTOK_RE = re.compile(
    r"(?:https?://)?(?:(?:www|m|vm|vt)\.)?tiktok\.com/(?:@[^/?#\s]+/(?:video|photo)/(\d+)|(?:v|t)/([A-Za-z0-9]+)|([A-Za-z0-9]+))/?[^\s]*",
    re.IGNORECASE,
)

INSTAGRAM_RE = re.compile(
    r"(?:https?://)?(?:(?:www|m)\.)?(?:instagram\.com|instagr\.am)/(?:(share)|[A-Za-z0-9._]+)?/?(reel|reels|p|tv)/([A-Za-z0-9_-]+)/?[^\s]*",
    re.IGNORECASE,
)

YOUTUBE_RE = re.compile(
    r"(?:https?://)?(?:(?:www|m|music)\.)?(?:"
    r"youtube\.com/(?:watch\?[^\s#]*\bv=([A-Za-z0-9_-]{11})[^\s]*|"
    r"(?:shorts|live|embed)/([A-Za-z0-9_-]{11})[^\s]*)|"
    r"youtu\.be/([A-Za-z0-9_-]{11})[^\s]*"
    r")",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class ParsedMediaURL:
    """Normalized URL and stable cache key for supported video platforms."""

    platform: str  # "tiktok" | "instagram" | "youtube"
    raw_url: str
    normalized_url: str
    cache_key: str


@dataclass(frozen=True, slots=True)
class VideoProbeInfo:
    """Technical video stream metadata inspected via ffprobe."""

    width: int | None = None
    height: int | None = None
    duration: int | None = None


@lru_cache(maxsize=1)
def resolve_ffmpeg_binaries() -> tuple[str, str]:
    """Return ``(ffmpeg_path, ffprobe_path)`` using PATH first, then static_ffmpeg fallback."""
    ffmpeg_bin = shutil.which("ffmpeg")
    ffprobe_bin = shutil.which("ffprobe")

    if not ffmpeg_bin or not ffprobe_bin:
        try:
            import static_ffmpeg.run  # type: ignore[import-untyped]

            static_ffmpeg_bin, static_ffprobe_bin = (
                static_ffmpeg.run.get_or_fetch_platform_executables_else_raise()
            )
            ffmpeg_bin = ffmpeg_bin or static_ffmpeg_bin
            ffprobe_bin = ffprobe_bin or static_ffprobe_bin
        except Exception as exc:
            logger.debug("static_ffmpeg fallback unavailable: %s", exc)

    ffmpeg_bin = ffmpeg_bin or "ffmpeg"
    ffprobe_bin = ffprobe_bin or "ffprobe"

    for binary in (ffmpeg_bin, ffprobe_bin):
        bin_path = Path(binary)
        if bin_path.is_file():
            bin_dir = str(bin_path.parent)
            cur_path = os.environ.get("PATH", "")
            if bin_dir not in cur_path.split(os.pathsep):
                os.environ["PATH"] = f"{bin_dir}{os.pathsep}{cur_path}" if cur_path else bin_dir

    return ffmpeg_bin, ffprobe_bin


def get_ffmpeg_binary() -> str:
    return resolve_ffmpeg_binaries()[0]


def get_ffprobe_binary() -> str:
    return resolve_ffmpeg_binaries()[1]


async def check_ffmpeg_available() -> tuple[bool, bool]:
    """Verify whether ffmpeg and ffprobe binaries execute cleanly."""
    ffmpeg_bin, ffprobe_bin = resolve_ffmpeg_binaries()

    async def _ok(binary: str) -> bool:
        try:
            proc = await asyncio.create_subprocess_exec(
                binary,
                "-version",
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await asyncio.wait_for(proc.wait(), timeout=5.0)
            return proc.returncode == 0
        except Exception:
            return False

    return await asyncio.gather(_ok(ffmpeg_bin), _ok(ffprobe_bin))


def _extract_rotation(video_stream: dict) -> int:
    tags = video_stream.get("tags") or {}
    rotate_raw = tags.get("rotate")
    if rotate_raw is not None:
        try:
            return int(float(rotate_raw))
        except (TypeError, ValueError):
            pass

    for side_data in video_stream.get("side_data_list") or []:
        if isinstance(side_data, dict) and "rotation" in side_data:
            try:
                return int(float(side_data["rotation"]))
            except (TypeError, ValueError):
                pass
    return 0


async def probe_video_info(file_path: Path, timeout: float = 15.0) -> VideoProbeInfo:
    """Inspect real video dimensions (with rotation) and duration via ffprobe."""
    cmd = [
        get_ffprobe_binary(),
        "-v",
        "quiet",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(file_path),
    ]
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        try:
            proc.kill()
            await proc.wait()
        except Exception:
            pass
        return VideoProbeInfo()
    except OSError:
        return VideoProbeInfo()

    if proc.returncode != 0 or not stdout:
        return VideoProbeInfo()

    try:
        data = json.loads(stdout.decode("utf-8", errors="replace"))
    except json.JSONDecodeError:
        return VideoProbeInfo()

    streams = data.get("streams") or []
    fmt = data.get("format") or {}
    video_stream = next((s for s in streams if isinstance(s, dict) and s.get("codec_type") == "video"), None)

    width: int | None = None
    height: int | None = None
    duration_raw = fmt.get("duration")

    if video_stream:
        raw_w = video_stream.get("width")
        raw_h = video_stream.get("height")
        if isinstance(raw_w, (int, float)) and isinstance(raw_h, (int, float)) and raw_w > 0 and raw_h > 0:
            width = int(raw_w)
            height = int(raw_h)
            if abs(_extract_rotation(video_stream)) % 180 == 90:
                width, height = height, width
        if not duration_raw:
            duration_raw = video_stream.get("duration")

    duration: int | None = None
    if duration_raw is not None:
        try:
            parsed_dur = int(round(float(duration_raw)))
            if parsed_dur > 0:
                duration = parsed_dur
        except (TypeError, ValueError):
            pass

    return VideoProbeInfo(width=width, height=height, duration=duration)


async def generate_video_thumbnail(
    video_path: Path,
    output_path: Path,
    timeout: float = 15.0,
) -> Path | None:
    """Generate <=320x320 JPEG thumbnail (<200 KB) for crisp Telegram video previews."""
    ffmpeg_bin = get_ffmpeg_binary()
    for seek in ("00:00:01", "00:00:00"):
        cmd = [
            ffmpeg_bin,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-ss",
            seek,
            "-i",
            str(video_path),
            "-vframes",
            "1",
            "-vf",
            "scale='min(320,iw)':'min(320,ih)':force_original_aspect_ratio=decrease",
            "-q:v",
            "4",
            str(output_path),
        ]
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except asyncio.TimeoutError:
            try:
                proc.kill()
                await proc.wait()
            except Exception:
                pass
            return None
        except OSError:
            return None

        if proc.returncode == 0 and output_path.is_file() and 0 < output_path.stat().st_size <= 200 * 1024:
            return output_path
    return None


def contains_any_url(text: str) -> bool:
    """Return True if text appears to contain a web link."""
    return bool(ANY_URL_RE.search(text))


def _ensure_https(url: str) -> str:
    stripped = url.strip().rstrip(".,!?;:)>]\"'")
    if not re.match(r"^https?://", stripped, re.IGNORECASE):
        return f"https://{stripped}"
    return stripped


def extract_supported_url(text: str) -> ParsedMediaURL | None:
    """Find and normalize the first supported TikTok, Instagram, or YouTube URL in text."""
    if not text:
        return None

    if match := YOUTUBE_RE.search(text):
        raw = _ensure_https(match.group(0))
        parsed = urlparse(raw)
        video_id = match.group(1) or match.group(2) or match.group(3)
        if not video_id and parsed.query:
            video_id = (parse_qs(parsed.query).get("v") or [None])[0]
        if video_id:
            if "/shorts/" in parsed.path.lower():
                norm = f"https://www.youtube.com/shorts/{video_id}"
            else:
                norm = f"https://www.youtube.com/watch?v={video_id}"
            return ParsedMediaURL(
                platform="youtube",
                raw_url=raw,
                normalized_url=norm,
                cache_key=f"yt:{video_id}",
            )

    if match := TIKTOK_RE.search(text):
        raw = _ensure_https(match.group(0))
        parsed = urlparse(raw)
        host = parsed.netloc.lower()
        clean_path = parsed.path.rstrip("/")

        if video_id := match.group(1):
            norm = f"https://{host}{clean_path}"
            cache_key = f"tt:{video_id}"
        else:
            norm = f"https://{host}{clean_path}/"
            cache_key = f"tt_short:{host}{clean_path}"

        return ParsedMediaURL(
            platform="tiktok",
            raw_url=raw,
            normalized_url=norm,
            cache_key=cache_key,
        )

    if match := INSTAGRAM_RE.search(text):
        raw = _ensure_https(match.group(0))
        is_share = bool(match.group(1))
        kind = match.group(2).lower()
        if kind == "reels":
            kind = "reel"
        shortcode = match.group(3)
        if is_share:
            norm = f"https://www.instagram.com/share/{kind}/{shortcode}/"
            cache_key = f"ig_share:{shortcode}"
        else:
            norm = f"https://www.instagram.com/{kind}/{shortcode}/"
            cache_key = f"ig:{shortcode}"
        return ParsedMediaURL(
            platform="instagram",
            raw_url=raw,
            normalized_url=norm,
            cache_key=cache_key,
        )

    return None


def ensure_dirs(*dirs: Path) -> None:
    """Create directories if they do not exist."""
    for directory in dirs:
        directory.mkdir(parents=True, exist_ok=True)


def clear_directory(directory: Path) -> int:
    """Remove all files and subdirectories inside directory without deleting the root itself."""
    if not directory.exists():
        directory.mkdir(parents=True, exist_ok=True)
        return 0

    removed = 0
    for item in directory.iterdir():
        try:
            if item.is_dir():
                shutil.rmtree(item, ignore_errors=True)
            else:
                item.unlink(missing_ok=True)
            removed += 1
        except OSError as exc:
            logger.warning("Failed to remove %s during cleanup: %s", item, exc)
    return removed


def make_temp_path(base_dir: Path, ext: str = "") -> Path:
    """Generate a collision-free temporary file path using uuid4."""
    base_dir.mkdir(parents=True, exist_ok=True)
    suffix = f".{ext.lstrip('.')}" if ext else ""
    return base_dir / f"{uuid.uuid4().hex}{suffix}"


def make_temp_dir(base_dir: Path, prefix: str = "job_") -> Path:
    """Create an isolated temporary working directory using uuid4."""
    path = base_dir / f"{prefix}{uuid.uuid4().hex}"
    path.mkdir(parents=True, exist_ok=True)
    return path


def safe_remove(*paths: Path | None) -> None:
    """Safely remove temporary files or directories in finally blocks."""
    for path in paths:
        if path is None:
            continue
        try:
            if path.is_dir():
                shutil.rmtree(path, ignore_errors=True)
            else:
                path.unlink(missing_ok=True)
        except OSError as exc:
            logger.warning("Failed to delete temp path %s: %s", path, exc)


def _cleanup_expired_sync(temp_dir: Path, ttl_seconds: int) -> int:
    if not temp_dir.exists():
        return 0

    cutoff = time.time() - ttl_seconds
    removed = 0

    for dirpath, dirnames, filenames in os.walk(temp_dir, topdown=False):
        root = Path(dirpath)
        for fname in filenames:
            fpath = root / fname
            try:
                if fpath.stat().st_mtime < cutoff:
                    fpath.unlink(missing_ok=True)
                    removed += 1
            except OSError as exc:
                logger.debug("Skipping file cleanup for %s: %s", fpath, exc)

        for dname in dirnames:
            dpath = root / dname
            if dpath.name == "cache" and dpath.parent == temp_dir:
                continue
            try:
                if not any(dpath.iterdir()) and dpath.stat().st_mtime < cutoff:
                    dpath.rmdir()
            except OSError:
                pass

    return removed


async def cleanup_expired_files(temp_dir: Path, ttl_seconds: int) -> int:
    """Asynchronously remove files older than ttl_seconds inside temp_dir."""
    return await asyncio.to_thread(_cleanup_expired_sync, temp_dir, ttl_seconds)


def get_temp_usage(temp_dir: Path) -> tuple[int, int]:
    """Return (file_count, total_bytes) inside temp_dir."""
    if not temp_dir.exists():
        return 0, 0
    count = 0
    total = 0
    for dirpath, _, filenames in os.walk(temp_dir):
        root = Path(dirpath)
        for fname in filenames:
            try:
                total += (root / fname).stat().st_size
                count += 1
            except OSError:
                pass
    return count, total
