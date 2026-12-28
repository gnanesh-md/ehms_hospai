from types import SimpleNamespace
from ai.whisper_provider import WhisperTranscriptionProvider


class _FakeModel:
    def __init__(self):
        self.last_kwargs = None

    def transcribe(self, path, **kwargs):
        self.last_kwargs = kwargs
        segs = [
            SimpleNamespace(start=0.15, end=1.80, text="What brings you in today?"),
            SimpleNamespace(start=2.90, end=5.40, text="  I have fever since 2 days. "),
        ]
        info = SimpleNamespace(language="en", language_probability=0.9876)
        return iter(segs), info


def test_whisper_auto_language_passes_none_and_returns_segments():
    provider = WhisperTranscriptionProvider()
    fake = _FakeModel()
    provider._get_model = lambda: fake

    out = provider.transcribe_detailed(b"webm-bytes", filename="consult.webm", language="auto", prompt="Paracetamol, CBC")
    assert fake.last_kwargs["language"] is None
    assert fake.last_kwargs["vad_filter"] is True
    assert fake.last_kwargs["vad_parameters"] == {"min_silence_duration_ms": 400}
    assert out["language"] == "en"
    assert out["language_probability"] == 0.988
    assert out["text"] == "What brings you in today? I have fever since 2 days."
    assert out["segments"] == [
        {"start": 0.15, "end": 1.8, "text": "What brings you in today?"},
        {"start": 2.9, "end": 5.4, "text": "I have fever since 2 days."},
    ]


def test_whisper_explicit_language_preserved():
    provider = WhisperTranscriptionProvider()
    fake = _FakeModel()
    provider._get_model = lambda: fake

    txt = provider.transcribe(b"webm-bytes", filename="dict.webm", language="te")
    assert fake.last_kwargs["language"] == "te"
    assert txt == "What brings you in today? I have fever since 2 days."
