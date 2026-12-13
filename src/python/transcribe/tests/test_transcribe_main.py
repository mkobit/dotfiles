import re
from collections.abc import Generator
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np
import pytest
from typer.testing import CliRunner

from transcribe.main import cli
from transcribe.models import TranscriptionInfo, TranscriptionSegment
from transcribe.transcriber import Backend, CohereTranscriber, WhisperCppTranscriber, create_transcriber


@pytest.fixture
def mock_create_transcriber() -> Generator[MagicMock, None, None]:
    with patch("transcribe.main.create_transcriber") as mock:
        yield mock


@pytest.fixture
def mock_transcribe_result(mock_create_transcriber: MagicMock) -> MagicMock:
    instance = mock_create_transcriber.return_value
    segment = TranscriptionSegment(start=0.0, end=1.0, text="Hello")
    info = TranscriptionInfo(language="en", language_probability=1.0, duration=1.0)

    def segment_gen() -> Generator[TranscriptionSegment, None, None]:
        yield segment

    instance.transcribe.return_value = (segment_gen(), info)
    return instance


def test_main_help() -> None:
    runner = CliRunner()
    result = runner.invoke(cli, ["--help"])
    output = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", result.output)
    assert result.exit_code == 0
    assert "Transcribe audio files" in output
    assert "--backend" in output
    assert "--model" in output


def test_main_default(mock_create_transcriber: MagicMock, mock_transcribe_result: MagicMock, tmp_path: Path) -> None:
    audio_file = tmp_path / "test.wav"
    audio_file.write_text("dummy")

    runner = CliRunner()
    result = runner.invoke(cli, [str(audio_file)])

    assert result.exit_code == 0
    mock_create_transcriber.assert_called_once_with(backend=Backend.WHISPER, model=None)
    assert "Hello" in result.output


def test_main_cohere_backend(
    mock_create_transcriber: MagicMock, mock_transcribe_result: MagicMock, tmp_path: Path
) -> None:
    audio_file = tmp_path / "test.wav"
    audio_file.write_text("dummy")

    runner = CliRunner()
    result = runner.invoke(cli, [str(audio_file), "--backend", "cohere", "--model", "nano-int8", "--language", "en"])

    assert result.exit_code == 0
    mock_create_transcriber.assert_called_once_with(backend=Backend.COHERE, model="nano-int8")
    mock_transcribe_result.transcribe.assert_called_once_with(str(audio_file), language="en")
    assert "Hello" in result.output


def test_main_template_string(mock_transcribe_result: MagicMock, tmp_path: Path) -> None:
    audio_file = tmp_path / "test.wav"
    audio_file.write_text("dummy")

    runner = CliRunner()
    result = runner.invoke(cli, [str(audio_file), "--template", "custom: {{ segments[0].text }}"])

    assert result.exit_code == 0
    assert "custom: Hello" in result.output


def test_main_template_and_template_file_conflict(tmp_path: Path) -> None:
    audio_file = tmp_path / "test.wav"
    audio_file.write_text("dummy")
    template_file = tmp_path / "template.j2"
    template_file.write_text("template")

    runner = CliRunner()
    result = runner.invoke(
        cli,
        [str(audio_file), "--template", "custom", "--template-file", str(template_file)],
    )

    assert result.exit_code == 2
    assert "Error: Cannot provide both --template-file and --template." in result.output


def test_main_output_file(mock_transcribe_result: MagicMock, tmp_path: Path) -> None:
    audio_file = tmp_path / "test.wav"
    audio_file.write_text("dummy")
    output_file = tmp_path / "out.txt"

    runner = CliRunner()
    result = runner.invoke(cli, [str(audio_file), "--output-dest", str(output_file)])

    assert result.exit_code == 0
    assert output_file.read_text() == "Hello\n"


def test_whisper_cpp_transcriber_auto_detect() -> None:
    audio = np.zeros(16000, dtype=np.float32)
    with (
        patch("transcribe.transcriber.WhisperModel") as mock_model_cls,
        patch("transcribe.transcriber.load_audio", return_value=(audio, 1.0)) as mock_load,
    ):
        mock_model = mock_model_cls.return_value
        mock_model.auto_detect_language.return_value = (("en", 0.98), {"en": 0.98})
        mock_model.transcribe.return_value = [SimpleNamespace(t0=0, t1=150, text="Hello world")]

        transcriber = WhisperCppTranscriber(model_size="base")
        mock_model_cls.assert_called_once_with("base")

        segments_gen, info = transcriber.transcribe("test.wav")
        mock_load.assert_called_once_with("test.wav")
        mock_model.auto_detect_language.assert_called_once_with(audio)
        mock_model.transcribe.assert_called_once_with(audio, language="en")

        assert info == TranscriptionInfo(language="en", language_probability=0.98, duration=1.0)
        segments = list(segments_gen)
        assert segments == [TranscriptionSegment(start=0.0, end=1.5, text="Hello world")]


def test_whisper_cpp_transcriber_explicit_language() -> None:
    audio = np.zeros(32000, dtype=np.float32)
    with (
        patch("transcribe.transcriber.WhisperModel") as mock_model_cls,
        patch("transcribe.transcriber.load_audio", return_value=(audio, 2.0)),
    ):
        mock_model = mock_model_cls.return_value
        mock_model.transcribe.return_value = [SimpleNamespace(t0=50, t1=200, text="Bonjour")]

        transcriber = WhisperCppTranscriber(model_size="small")
        segments_gen, info = transcriber.transcribe("test.wav", language="fr")

        mock_model.auto_detect_language.assert_not_called()
        mock_model.transcribe.assert_called_once_with(audio, language="fr")
        assert info == TranscriptionInfo(language="fr", language_probability=1.0, duration=2.0)
        assert list(segments_gen) == [TranscriptionSegment(start=0.5, end=2.0, text="Bonjour")]


def _create_cohere_model_dir(base_dir: Path) -> Path:
    model_dir = base_dir / "cohere-model"
    model_dir.mkdir()
    (model_dir / "cohere-encoder.int8.onnx").write_bytes(b"")
    (model_dir / "cohere-decoder.int8.onnx").write_bytes(b"")
    (model_dir / "tokens.txt").write_text("<unk> 0\n")
    return model_dir


def test_cohere_transcriber_local_dir_and_chunks(tmp_path: Path) -> None:
    model_dir = _create_cohere_model_dir(tmp_path)
    audio = np.zeros(16000 * 3, dtype=np.float32)

    with (
        patch("transcribe.transcriber.load_audio", return_value=(audio, 3.0)),
        patch("transcribe.transcriber.sherpa_onnx.OfflineRecognizer.from_cohere_transcribe") as mock_from_cohere,
    ):
        mock_recognizer = mock_from_cohere.return_value
        stream1 = MagicMock()
        stream1.result.text = " First chunk "
        stream2 = MagicMock()
        stream2.result.text = " Second chunk "
        mock_recognizer.create_stream.side_effect = [stream1, stream2]

        transcriber = CohereTranscriber(model=str(model_dir), num_threads=2, chunk_seconds=2.0)
        segments_gen, info = transcriber.transcribe("sample.wav")

        mock_from_cohere.assert_called_once_with(
            encoder=str(model_dir / "cohere-encoder.int8.onnx"),
            decoder=str(model_dir / "cohere-decoder.int8.onnx"),
            tokens=str(model_dir / "tokens.txt"),
            num_threads=2,
            language="en",
            provider="cpu",
        )
        assert info == TranscriptionInfo(language="en", language_probability=1.0, duration=3.0)

        segments = list(segments_gen)
        assert segments == [
            TranscriptionSegment(start=0.0, end=2.0, text="First chunk"),
            TranscriptionSegment(start=2.0, end=3.0, text="Second chunk"),
        ]
        assert mock_recognizer.decode_stream.call_count == 2


def test_cohere_transcriber_explicit_language_and_snapshot_download(tmp_path: Path) -> None:
    model_dir = _create_cohere_model_dir(tmp_path)
    audio = np.zeros(16000, dtype=np.float32)

    with (
        patch("transcribe.transcriber.huggingface_hub.snapshot_download", return_value=str(model_dir)) as mock_download,
        patch("transcribe.transcriber.load_audio", return_value=(audio, 1.0)),
        patch("transcribe.transcriber.sherpa_onnx.OfflineRecognizer.from_cohere_transcribe") as mock_from_cohere,
    ):
        mock_recognizer = mock_from_cohere.return_value
        stream = MagicMock()
        stream.result.text = "Hola"
        mock_recognizer.create_stream.return_value = stream

        transcriber = CohereTranscriber(model="nano-int8")
        mock_download.assert_called_once_with(
            repo_id="csukuangfj/sherpa-onnx-cohere-transcribe-2.0-nano-int8",
            allow_patterns=["*.onnx", "*.onnx.data", "tokens.txt"],
        )

        segments_gen, info = transcriber.transcribe("sample.wav", language="es")
        assert info.language == "es"
        assert list(segments_gen) == [TranscriptionSegment(start=0.0, end=1.0, text="Hola")]


def test_cohere_transcriber_missing_files_raises(tmp_path: Path) -> None:
    empty_dir = tmp_path / "empty-model"
    empty_dir.mkdir()

    with pytest.raises(FileNotFoundError, match="encoder"):
        CohereTranscriber(model=str(empty_dir))


def test_create_transcriber_factory(tmp_path: Path) -> None:
    model_dir = _create_cohere_model_dir(tmp_path)

    with patch("transcribe.transcriber.WhisperModel"):
        whisper = create_transcriber(Backend.WHISPER)
        assert isinstance(whisper, WhisperCppTranscriber)

    cohere = create_transcriber(Backend.COHERE, model=str(model_dir))
    assert isinstance(cohere, CohereTranscriber)
