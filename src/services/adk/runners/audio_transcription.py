"""Audio transcription helper for non-audio-native LLM models (e.g. OpenAI gpt-4.1-mini).

Models like Gemini accept raw audio/ogg blobs natively via ADK inline_data,
whereas OpenAI text/vision models (gpt-4.1-mini, gpt-4o, etc.) ignore raw
audio blobs and answer generically. Transcribing the audio bytes via OpenAI
Whisper turns WhatsApp voice notes into text that any model can understand and
act on (including MCP tool calls).
"""

from __future__ import annotations

import logging
import os
from typing import Any, Callable, Mapping, Optional, Tuple

logger = logging.getLogger(__name__)

OPENAI_TRANSCRIPTION_URL = "https://api.openai.com/v1/audio/transcriptions"

_WHISPER_SUPPORTED_EXTENSIONS = (
    ".flac",
    ".m4a",
    ".mp3",
    ".mp4",
    ".mpeg",
    ".mpga",
    ".oga",
    ".ogg",
    ".wav",
    ".webm",
)

_MIME_TO_EXTENSION = {
    "audio/ogg": ".ogg",
    "audio/opus": ".ogg",
    "audio/vorbis": ".ogg",
    "audio/mpeg": ".mp3",
    "audio/mp3": ".mp3",
    "audio/wav": ".wav",
    "audio/wave": ".wav",
    "audio/x-wav": ".wav",
    "audio/mp4": ".m4a",
    "audio/x-m4a": ".m4a",
    "audio/m4a": ".m4a",
    "audio/webm": ".webm",
    "audio/flac": ".flac",
    "audio/x-flac": ".flac",
    "audio/aac": ".m4a",
}


def needs_audio_transcription(model_name: Optional[str]) -> bool:
    """Return True when the target LLM cannot natively process raw audio/ogg blobs."""
    if not model_name or not isinstance(model_name, str):
        return False

    normalized = model_name.strip().lower()
    if not normalized:
        return False

    # Gemini models understand audio/ogg natively via Google GenAI inline_data.
    if "gemini" in normalized:
        return False

    # OpenAI dedicated audio/realtime models handle audio natively.
    if "audio" in normalized or "realtime" in normalized:
        return False

    return True


_VIDEO_EXTENSIONS = (
    ".mp4",
    ".mov",
    ".avi",
    ".mkv",
    ".webm",
    ".3gp",
    ".m4v",
)


def is_video_media(content_type: Optional[str], filename: Optional[str] = None) -> bool:
    """Return True when the attachment is a video file based on MIME type or extension."""
    if content_type:
        main_mime = content_type.split(";")[0].strip().lower()
        if main_mime.startswith("video/"):
            return True
    if filename and filename.strip().lower().endswith(_VIDEO_EXTENSIONS):
        return True
    return False


def supports_inline_video(model_name: Optional[str]) -> bool:
    """Return True only when the target LLM natively accepts video_url / inline video blobs.

    OpenAI Chat Completions models (gpt-4.1, gpt-4.1-mini, gpt-4o, etc.) reject
    `video_url` with HTTP 400 BadRequestError — and because ADK persists the event
    in the session history, a single video breaks every subsequent turn for that
    conversation until the session is cleared. Gemini models support inline video.
    """
    if not model_name or not isinstance(model_name, str):
        return True

    normalized = model_name.strip().lower()
    if not normalized:
        return True

    return "gemini" in normalized


def normalize_whisper_filename(
    filename: Optional[str], content_type: Optional[str]
) -> Tuple[str, str]:
    """Return a (filename, clean_mime) pair guaranteed to have a Whisper-accepted extension."""
    main_mime = (content_type or "audio/ogg").split(";")[0].strip().lower() or "audio/ogg"
    base_name = (filename or "").strip() or "audio"

    if not base_name.lower().endswith(_WHISPER_SUPPORTED_EXTENSIONS):
        ext = _MIME_TO_EXTENSION.get(main_mime, ".ogg")
        base_name = f"{base_name}{ext}"

    return base_name, main_mime


def extract_openai_transcription_key(
    agent_api_key: Optional[str],
    provider: Optional[str],
    model_name: Optional[str],
    env: Optional[Mapping[str, str]] = None,
) -> Optional[str]:
    """Resolve an OpenAI API key usable against api.openai.com/v1/audio/transcriptions."""
    prov = (provider or "").strip().lower()
    model = (model_name or "").strip().lower()
    key = (agent_api_key or "").strip()

    if key and not key.startswith("sk-or-"):
        if prov == "openai" or (not prov and (model.startswith("openai/") or model.startswith("gpt-"))):
            return key

    env_map = env if env is not None else os.environ
    env_key = (env_map.get("OPENAI_API_KEY") or "").strip()
    if env_key and not env_key.startswith("sk-or-"):
        return env_key

    return None


async def transcribe_audio_bytes(
    file_bytes: bytes,
    filename: Optional[str],
    content_type: Optional[str],
    api_key: str,
    timeout: float = 30.0,
    post_fn: Optional[Callable[..., Any]] = None,
) -> Optional[str]:
    """Transcribe audio bytes using OpenAI Whisper API. Returns None on any failure."""
    if not file_bytes or not api_key:
        return None

    safe_filename, main_mime = normalize_whisper_filename(filename, content_type)
    headers = {"Authorization": f"Bearer {api_key}"}
    data = {"model": "whisper-1"}
    files = {"file": (safe_filename, file_bytes, main_mime)}

    try:
        if post_fn is not None:
            response = await post_fn(
                OPENAI_TRANSCRIPTION_URL,
                headers=headers,
                data=data,
                files=files,
                timeout=timeout,
            )
        else:
            import httpx

            async with httpx.AsyncClient(timeout=timeout) as client:
                response = await client.post(
                    OPENAI_TRANSCRIPTION_URL,
                    headers=headers,
                    data=data,
                    files=files,
                )

        if response.status_code != 200:
            logger.warning(
                "Whisper transcription returned HTTP %s for %s",
                response.status_code,
                safe_filename,
            )
            return None

        payload = response.json()
        text = (payload.get("text") or "").strip() if isinstance(payload, dict) else ""
        return text or None
    except Exception as exc:
        logger.warning("Whisper transcription failed for %s: %s", safe_filename, exc)
        return None
