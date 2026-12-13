import logging
from collections.abc import Iterable
from enum import StrEnum
from pathlib import Path
from typing import Protocol

import huggingface_hub
import sherpa_onnx
from pywhispercpp.model import Model as WhisperModel

from transcribe.audio import SAMPLE_RATE, load_audio
from transcribe.models import TranscriptionInfo, TranscriptionSegment

logger = logging.getLogger(__name__)


class Backend(StrEnum):
    """Supported local transcription backends."""

    WHISPER = "whisper"
    COHERE = "cohere"


COHERE_MODEL_PRESETS: dict[str, str] = {
    "nano-int8": "csukuangfj/sherpa-onnx-cohere-transcribe-2.0-nano-int8",
    "nano": "csukuangfj/sherpa-onnx-cohere-transcribe-2.0-nano",
    "2.0-int8": "sakurasui/cohere-transcribe-2.0-sherpa-onnx-int8",
    "14-lang-int8": "csukuangfj2/sherpa-onnx-cohere-transcribe-14-lang-int8-2026-04-01",
}


class Transcriber(Protocol):
    """Protocol for audio transcribers."""

    def transcribe(
        self, audio_path: str, language: str | None = None
    ) -> tuple[Iterable[TranscriptionSegment], TranscriptionInfo]:
        """Transcribe an audio file and return a generator of segments and info."""
        ...


class WhisperCppTranscriber:
    """Transcriber backed by pywhispercpp (whisper.cpp GGML models)."""

    def __init__(self, model_size: str = "base") -> None:
        """Initialize the WhisperCppTranscriber with a specific model size."""
        self.model = WhisperModel(model_size)

    def transcribe(
        self, audio_path: str, language: str | None = None
    ) -> tuple[Iterable[TranscriptionSegment], TranscriptionInfo]:
        """Transcribe an audio file using pywhispercpp."""
        audio, duration = load_audio(audio_path)

        if language is None:
            (detected_language, prob), _ = self.model.auto_detect_language(audio)
            effective_language = detected_language
            language_probability = float(prob)
        else:
            effective_language = language
            language_probability = 1.0

        raw_segments = self.model.transcribe(audio, language=effective_language)
        mapped_info = TranscriptionInfo(
            language=effective_language,
            language_probability=language_probability,
            duration=duration,
        )

        def segment_generator() -> Iterable[TranscriptionSegment]:
            for segment in raw_segments:
                yield TranscriptionSegment(
                    start=segment.t0 / 100.0,
                    end=segment.t1 / 100.0,
                    text=segment.text,
                )

        return segment_generator(), mapped_info


def _resolve_cohere_model_dir(model: str) -> Path:
    """Resolve a local Cohere model directory or download a Hugging Face model snapshot."""
    local_path = Path(model)
    if local_path.is_dir():
        return local_path

    repo_id = COHERE_MODEL_PRESETS.get(model, model)
    downloaded_dir = huggingface_hub.snapshot_download(
        repo_id=repo_id,
        allow_patterns=["*.onnx", "*.onnx.data", "tokens.txt"],
    )
    return Path(downloaded_dir)


def _find_cohere_model_files(model_dir: Path) -> tuple[Path, Path, Path]:
    """Locate encoder ONNX, decoder ONNX, and tokens.txt inside a Cohere model directory."""
    encoders = sorted(p for p in model_dir.glob("*encoder*.onnx") if p.is_file() and not p.name.endswith(".onnx.data"))
    if len(encoders) != 1:
        raise FileNotFoundError(f"Expected exactly one encoder *.onnx file in {model_dir}, found {len(encoders)}.")

    decoders = sorted(p for p in model_dir.glob("*decoder*.onnx") if p.is_file() and not p.name.endswith(".onnx.data"))
    if len(decoders) != 1:
        raise FileNotFoundError(f"Expected exactly one decoder *.onnx file in {model_dir}, found {len(decoders)}.")

    tokens = model_dir / "tokens.txt"
    if not tokens.is_file():
        raise FileNotFoundError(f"Expected tokens.txt in {model_dir}.")

    return encoders[0], decoders[0], tokens


class CohereTranscriber:
    """Transcriber backed by sherpa-onnx Cohere Transcribe models."""

    def __init__(
        self,
        model: str = "nano-int8",
        num_threads: int = 4,
        provider: str = "cpu",
        chunk_seconds: float = 30.0,
    ) -> None:
        """Initialize the CohereTranscriber, resolving or downloading model files."""
        self.model_dir = _resolve_cohere_model_dir(model)
        self.encoder_path, self.decoder_path, self.tokens_path = _find_cohere_model_files(self.model_dir)
        self.num_threads = num_threads
        self.provider = provider
        self.chunk_seconds = chunk_seconds

    def transcribe(
        self, audio_path: str, language: str | None = None
    ) -> tuple[Iterable[TranscriptionSegment], TranscriptionInfo]:
        """Transcribe an audio file using sherpa-onnx Cohere Transcribe."""
        audio, duration = load_audio(audio_path)

        if language is None:
            logger.info("Cohere backend does not auto-detect language; defaulting to 'en'.")
            effective_language = "en"
        else:
            effective_language = language

        recognizer = sherpa_onnx.OfflineRecognizer.from_cohere_transcribe(
            encoder=str(self.encoder_path),
            decoder=str(self.decoder_path),
            tokens=str(self.tokens_path),
            num_threads=self.num_threads,
            language=effective_language,
            provider=self.provider,
        )

        mapped_info = TranscriptionInfo(
            language=effective_language,
            language_probability=1.0,
            duration=duration,
        )

        chunk_samples = max(1, int(self.chunk_seconds * SAMPLE_RATE))

        def segment_generator() -> Iterable[TranscriptionSegment]:
            for offset in range(0, len(audio), chunk_samples):
                chunk = audio[offset : offset + chunk_samples]
                stream = recognizer.create_stream()
                stream.accept_waveform(SAMPLE_RATE, chunk)
                recognizer.decode_stream(stream)
                text = stream.result.text.strip()
                if text:
                    yield TranscriptionSegment(
                        start=offset / SAMPLE_RATE,
                        end=(offset + len(chunk)) / SAMPLE_RATE,
                        text=text,
                    )

        return segment_generator(), mapped_info


def create_transcriber(backend: Backend, model: str | None = None) -> Transcriber:
    """Create a transcriber instance for the requested backend."""
    if backend == Backend.WHISPER:
        return WhisperCppTranscriber(model_size=model or "base")
    return CohereTranscriber(model=model or "nano-int8")
