import asyncio
import importlib.util
from pathlib import Path
import unittest

_MODULE_PATH = (
    Path(__file__).resolve().parents[2]
    / "src"
    / "services"
    / "adk"
    / "runners"
    / "audio_transcription.py"
)
_SPEC = importlib.util.spec_from_file_location("audio_transcription", _MODULE_PATH)
_MOD = importlib.util.module_from_spec(_SPEC)
assert _SPEC and _SPEC.loader
_SPEC.loader.exec_module(_MOD)

extract_openai_transcription_key = _MOD.extract_openai_transcription_key
is_video_media = _MOD.is_video_media
needs_audio_transcription = _MOD.needs_audio_transcription
normalize_whisper_filename = _MOD.normalize_whisper_filename
supports_inline_video = _MOD.supports_inline_video
transcribe_audio_bytes = _MOD.transcribe_audio_bytes


class AudioTranscriptionTests(unittest.TestCase):
    def test_needs_audio_transcription_by_model(self):
        self.assertTrue(needs_audio_transcription("openai/gpt-4.1-mini"))
        self.assertTrue(needs_audio_transcription("openai/gpt-4.1-nano"))
        self.assertTrue(needs_audio_transcription("gpt-4o"))
        self.assertTrue(needs_audio_transcription("anthropic/claude-3-7-sonnet"))
        self.assertFalse(needs_audio_transcription("gemini/gemini-2.5-flash"))
        self.assertFalse(needs_audio_transcription("gemini-2.5-pro"))
        self.assertFalse(needs_audio_transcription("openai/gpt-4o-audio-preview"))
        self.assertFalse(needs_audio_transcription("openai/gpt-4o-realtime-preview"))
        self.assertFalse(needs_audio_transcription(""))
        self.assertFalse(needs_audio_transcription(None))

    def test_supports_inline_video_and_video_detection(self):
        self.assertFalse(supports_inline_video("openai/gpt-4.1"))
        self.assertFalse(supports_inline_video("openai/gpt-4.1-mini"))
        self.assertFalse(supports_inline_video("gpt-4o"))
        self.assertFalse(supports_inline_video("anthropic/claude-3-7-sonnet"))
        self.assertTrue(supports_inline_video("gemini/gemini-2.5-flash"))
        self.assertTrue(supports_inline_video("gemini-2.5-pro"))
        self.assertTrue(supports_inline_video(None))
        self.assertTrue(supports_inline_video(""))

        self.assertTrue(is_video_media("video/mp4", "clip.mp4"))
        self.assertTrue(is_video_media("video/quicktime; codecs=avc1", "file"))
        self.assertTrue(is_video_media("application/octet-stream", "video_whatsapp.mp4"))
        self.assertFalse(is_video_media("image/jpeg", "photo.jpg"))
        self.assertFalse(is_video_media("audio/ogg", "voice.ogg"))

    def test_normalize_whisper_filename_handles_missing_extensions_and_codecs(self):
        self.assertEqual(
            normalize_whisper_filename("attachment_0", "audio/ogg; codecs=opus"),
            ("attachment_0.ogg", "audio/ogg"),
        )
        self.assertEqual(
            normalize_whisper_filename("voice.ogg", "audio/ogg"),
            ("voice.ogg", "audio/ogg"),
        )
        self.assertEqual(
            normalize_whisper_filename("file.bin", "audio/mpeg"),
            ("file.bin.mp3", "audio/mpeg"),
        )
        self.assertEqual(
            normalize_whisper_filename("audio.m4a", "audio/mp4"),
            ("audio.m4a", "audio/mp4"),
        )
        self.assertEqual(
            normalize_whisper_filename("", "audio/webm;codecs=opus"),
            ("audio.webm", "audio/webm"),
        )

    def test_extract_openai_transcription_key_prefers_openai_agent_key_and_falls_back_to_env(self):
        self.assertEqual(
            extract_openai_transcription_key("sk-proj-123", "openai", "openai/gpt-4.1-mini", {}),
            "sk-proj-123",
        )
        self.assertEqual(
            extract_openai_transcription_key("sk-raw-456", None, "openai/gpt-4.1-mini", {}),
            "sk-raw-456",
        )
        self.assertEqual(
            extract_openai_transcription_key(
                "sk-or-v1-abc", "openrouter", "openai/gpt-4.1-mini", {"OPENAI_API_KEY": "sk-env-999"}
            ),
            "sk-env-999",
        )
        self.assertIsNone(
            extract_openai_transcription_key("sk-or-v1-abc", "openrouter", "openai/gpt-4.1-mini", {})
        )

    def test_transcribe_audio_bytes_success_and_graceful_failure(self):
        captured = {}

        class FakeResponse:
            status_code = 200

            def json(self):
                return {"text": "  Boa noite, quero informação sobre o pedido 44-901.  "}

        async def fake_post(url, *, headers, data, files, timeout):
            captured["url"] = url
            captured["headers"] = headers
            captured["data"] = data
            captured["files"] = files
            captured["timeout"] = timeout
            return FakeResponse()

        text = asyncio.run(
            transcribe_audio_bytes(
                file_bytes=b"OggS-fake-audio",
                filename="attachment_0",
                content_type="audio/ogg; codecs=opus",
                api_key="sk-test",
                post_fn=fake_post,
            )
        )

        self.assertEqual(text, "Boa noite, quero informação sobre o pedido 44-901.")
        self.assertEqual(captured["url"], "https://api.openai.com/v1/audio/transcriptions")
        self.assertEqual(captured["headers"]["Authorization"], "Bearer sk-test")
        self.assertEqual(captured["data"], {"model": "whisper-1"})
        self.assertEqual(captured["files"]["file"][0], "attachment_0.ogg")
        self.assertEqual(captured["files"]["file"][2], "audio/ogg")

        async def failing_post(*args, **kwargs):
            raise RuntimeError("network timeout")

        failed = asyncio.run(
            transcribe_audio_bytes(
                file_bytes=b"OggS-fake-audio",
                filename="voice.ogg",
                content_type="audio/ogg",
                api_key="sk-test",
                post_fn=failing_post,
            )
        )
        self.assertIsNone(failed)

        class ErrorResponse:
            status_code = 401

            def json(self):
                return {"error": "invalid_api_key"}

        async def unauthorized_post(*args, **kwargs):
            return ErrorResponse()

        unauthorized = asyncio.run(
            transcribe_audio_bytes(
                file_bytes=b"OggS-fake-audio",
                filename="voice.ogg",
                content_type="audio/ogg",
                api_key="sk-bad",
                post_fn=unauthorized_post,
            )
        )
        self.assertIsNone(unauthorized)


if __name__ == "__main__":
    unittest.main()
