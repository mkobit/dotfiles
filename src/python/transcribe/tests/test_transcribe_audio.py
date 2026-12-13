import subprocess
import wave
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest

from transcribe.audio import SAMPLE_RATE, load_audio


def _write_wav(path: Path, samples: np.ndarray, *, channels: int = 1, sample_rate: int = SAMPLE_RATE) -> None:
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(samples.astype(np.int16).tobytes())


def test_load_audio_mono_16khz_wav(tmp_path: Path) -> None:
    wav_path = tmp_path / "mono.wav"
    pcm = np.array([0, 16384, -16384, 32767] * 4000, dtype=np.int16)
    _write_wav(wav_path, pcm, channels=1, sample_rate=SAMPLE_RATE)

    samples, duration = load_audio(wav_path)

    assert samples.dtype == np.float32
    assert samples.shape == (16000,)
    assert duration == pytest.approx(1.0)
    assert samples[1] == pytest.approx(0.5, abs=1e-4)
    assert samples[2] == pytest.approx(-0.5, abs=1e-4)


def test_load_audio_stereo_16khz_wav(tmp_path: Path) -> None:
    wav_path = tmp_path / "stereo.wav"
    # Left channel = +16384, Right channel = 0 -> average = +8192 (+0.25)
    frames = np.tile(np.array([16384, 0], dtype=np.int16), 8000)
    _write_wav(wav_path, frames, channels=2, sample_rate=SAMPLE_RATE)

    samples, duration = load_audio(wav_path)

    assert samples.dtype == np.float32
    assert samples.shape == (8000,)
    assert duration == pytest.approx(0.5)
    assert samples[0] == pytest.approx(0.25, abs=1e-4)


def test_load_audio_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_audio(tmp_path / "missing.wav")


def test_load_audio_non_wav_uses_ffmpeg(tmp_path: Path) -> None:
    mp3_path = tmp_path / "audio.mp3"
    mp3_path.write_bytes(b"fake-mp3")
    expected = np.full(SAMPLE_RATE, 0.25, dtype=np.float32)
    completed = subprocess.CompletedProcess(args=[], returncode=0, stdout=expected.tobytes(), stderr=b"")

    with (
        patch("transcribe.audio.shutil.which", return_value="/usr/bin/ffmpeg"),
        patch("transcribe.audio.subprocess.run", return_value=completed) as mock_run,
    ):
        samples, duration = load_audio(mp3_path)

    mock_run.assert_called_once()
    assert samples.dtype == np.float32
    assert np.allclose(samples, expected)
    assert duration == pytest.approx(1.0)


def test_load_audio_non_16khz_wav_uses_ffmpeg(tmp_path: Path) -> None:
    wav_path = tmp_path / "44k.wav"
    pcm = np.zeros(44100, dtype=np.int16)
    _write_wav(wav_path, pcm, channels=1, sample_rate=44100)
    expected = np.zeros(SAMPLE_RATE, dtype=np.float32)
    completed = subprocess.CompletedProcess(args=[], returncode=0, stdout=expected.tobytes(), stderr=b"")

    with (
        patch("transcribe.audio.shutil.which", return_value="/usr/bin/ffmpeg"),
        patch("transcribe.audio.subprocess.run", return_value=completed) as mock_run,
    ):
        samples, duration = load_audio(wav_path)

    mock_run.assert_called_once()
    assert samples.shape == (SAMPLE_RATE,)
    assert duration == pytest.approx(1.0)


def test_load_audio_missing_ffmpeg_raises(tmp_path: Path) -> None:
    ogg_path = tmp_path / "audio.ogg"
    ogg_path.write_bytes(b"fake-ogg")

    with (
        patch("transcribe.audio.shutil.which", return_value=None),
        pytest.raises(RuntimeError, match="ffmpeg"),
    ):
        load_audio(ogg_path)
