from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from openjarvis.capture.quick_capture import capture_audio
from openjarvis.tools.item_store import (
    IdempotencyConflict,
    IdempotencyResultGone,
    ItemStore,
)


def test_identified_voice_capture_survives_restart_without_transcribing_twice(tmp_path):
    path = str(tmp_path / "items.db")
    backend = MagicMock()
    backend.transcribe.return_value = SimpleNamespace(text="Finish lab tomorrow")

    def capture(store, recording=b"recording", key="one"):
        return capture_audio(
            recording, store=store, whisper_backend=backend, idempotency_key=key
        )

    with ItemStore(path) as store:
        first = capture(store)
    with ItemStore(path) as store:
        again = capture(store)
        assert again.item.id == first.item.id and again.item._idempotency_reused
        assert again.transcription is None and again.raw_text == ""
        with pytest.raises(IdempotencyConflict):
            capture(store, b"changed")
        assert backend.transcribe.call_count == 1
        assert capture(store, key="two").item.id != first.item.id
        store.delete_item(first.item.id)
        with pytest.raises(IdempotencyResultGone):
            capture(store)
        assert len(store.list_items()) == 1
