# Modified by the Friday project from OpenJarvis. See NOTICE and LICENSE.
"""Tests for Deepgram's HTTP speech backend."""

from unittest.mock import patch

import httpx
import pytest

from openjarvis.core.registry import SpeechRegistry
from openjarvis.speech._stubs import TranscriptionResult
from openjarvis.speech.deepgram import DeepgramSpeechBackend


@pytest.fixture(autouse=True)
def _register_deepgram():
    if not SpeechRegistry.contains("deepgram"):
        SpeechRegistry.register_value("deepgram", DeepgramSpeechBackend)


def test_deepgram_registers():
    assert SpeechRegistry.contains("deepgram")


def test_deepgram_transcribes_audio_through_http():
    payload = {
        "results": {
            "channels": [
                {
                    "alternatives": [
                        {"transcript": "Hello from Deepgram", "confidence": 0.92}
                    ],
                    "detected_language": "en",
                }
            ]
        },
        "metadata": {"duration": 1.8},
    }
    response = httpx.Response(
        200, json=payload, request=httpx.Request("POST", "https://example.test")
    )
    with patch("openjarvis.speech.deepgram.httpx.post", return_value=response) as post:
        backend = DeepgramSpeechBackend(api_key="test-key")
        result = backend.transcribe(b"fake audio", format="wav")
    assert isinstance(result, TranscriptionResult)
    assert result.text == "Hello from Deepgram"
    assert result.language == "en"
    assert result.confidence == 0.92
    assert result.duration_seconds == 1.8
    assert post.call_args.kwargs["headers"]["Authorization"] == "Token test-key"
    assert post.call_args.kwargs["headers"]["Content-Type"] == "audio/wav"
    assert post.call_args.kwargs["content"] == b"fake audio"
    assert post.call_args.kwargs["params"]["detect_language"] == "true"


def test_deepgram_explicit_language_and_http_errors():
    response = httpx.Response(
        401, request=httpx.Request("POST", "https://example.test")
    )
    with patch("openjarvis.speech.deepgram.httpx.post", return_value=response) as post:
        with pytest.raises(httpx.HTTPStatusError):
            DeepgramSpeechBackend(api_key="bad").transcribe(b"audio", language="en")
    assert post.call_args.kwargs["params"]["language"] == "en"
    assert "detect_language" not in post.call_args.kwargs["params"]


def test_deepgram_health(monkeypatch):
    monkeypatch.delenv("DEEPGRAM_API_KEY", raising=False)
    assert DeepgramSpeechBackend(api_key="test-key").health()
    assert not DeepgramSpeechBackend().health()
    with pytest.raises(RuntimeError, match="API key"):
        DeepgramSpeechBackend().transcribe(b"audio")
