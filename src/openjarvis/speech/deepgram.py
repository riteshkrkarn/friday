# Modified by the Friday project from OpenJarvis. See NOTICE and LICENSE.
"""Deepgram speech-to-text backend (cloud)."""

from __future__ import annotations

import os
from typing import List, Optional

import httpx

from openjarvis.core import ai_metering as meter
from openjarvis.core.registry import SpeechRegistry
from openjarvis.speech._stubs import SpeechBackend, TranscriptionResult


@SpeechRegistry.register("deepgram")
class DeepgramSpeechBackend(SpeechBackend):
    """Transcribe prerecorded audio through Deepgram's HTTP API."""

    backend_id = "deepgram"

    def __init__(self, api_key: Optional[str] = None) -> None:
        self._api_key = api_key or os.environ.get("DEEPGRAM_API_KEY", "")

    def transcribe(
        self,
        audio: bytes,
        *,
        format: str = "wav",
        language: Optional[str] = None,
    ) -> TranscriptionResult:
        if not self._api_key:
            raise RuntimeError("Deepgram API key not configured")
        mime_map = {
            "wav": "audio/wav",
            "mp3": "audio/mpeg",
            "ogg": "audio/ogg",
            "flac": "audio/flac",
            "webm": "audio/webm",
            "m4a": "audio/mp4",
        }
        params = {"model": "nova-2", "smart_format": "true"}
        if language:
            params["language"] = language
        else:
            params["detect_language"] = "true"
        response = meter.post(
            "deepgram",
            params["model"],
            httpx.post,
            "https://api.deepgram.com/v1/listen",
            headers={
                "Authorization": f"Token {self._api_key}",
                "Content-Type": mime_map.get(format, "audio/wav"),
            },
            params=params,
            content=audio,
            timeout=60.0,
        )
        response.raise_for_status()
        data = response.json()
        channels = data.get("results", {}).get("channels", [])
        channel = channels[0] if channels else {}
        alternatives = channel.get("alternatives", [])
        alternative = alternatives[0] if alternatives else {}
        return TranscriptionResult(
            text=alternative.get("transcript", ""),
            language=channel.get("detected_language"),
            confidence=alternative.get("confidence"),
            duration_seconds=data.get("metadata", {}).get("duration", 0.0),
            segments=[],
        )

    def health(self) -> bool:
        return bool(self._api_key)

    def supported_formats(self) -> List[str]:
        return ["wav", "mp3", "ogg", "flac", "webm", "m4a"]
