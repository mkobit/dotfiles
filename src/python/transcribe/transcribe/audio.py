import shutil
import subprocess
import wave
from pathlib import Path

import numpy as np

SAMPLE_RATE = 16000


def _decode_wav(path: Path) -> np.ndarray | None:
    """Decode a 16kHz 16-bit mono/stereo WAV file directly, or return None if ffmpeg is needed."""
    with wave.open(str(path), "rb") as wf:
        num_channels = wf.getnchannels()
        sample_width = wf.getsampwidth()
        sample_rate = wf.getframerate()
        num_frames = wf.getnframes()

        if num_channels not in (1, 2) or sample_rate != SAMPLE_RATE or sample_width != 2:
            return None

        raw = wf.readframes(num_frames)

    audio = np.frombuffer(raw, dtype=np.int16).astype(np.float32)
    if num_channels == 1:
        return audio / 32768.0
    stereo = audio.reshape(-1, 2)
    return (stereo[:, 0] + stereo[:, 1]) / 65536.0


def load_audio(audio_path: str | Path) -> tuple[np.ndarray, float]:
    """Load an audio file as 16kHz mono float32 samples and return (samples, duration_seconds)."""
    path = Path(audio_path)
    if not path.exists():
        raise FileNotFoundError(str(path))

    samples: np.ndarray | None = None
    if path.suffix.lower() == ".wav":
        samples = _decode_wav(path)

    if samples is None:
        ffmpeg = shutil.which("ffmpeg")
        if ffmpeg is None:
            raise RuntimeError("ffmpeg is required to decode non-16kHz 16-bit WAV audio.")

        result = subprocess.run(
            [ffmpeg, "-nostdin", "-i", str(path), "-f", "f32le", "-ac", "1", "-ar", str(SAMPLE_RATE), "-"],
            check=True,
            capture_output=True,
        )
        samples = np.frombuffer(result.stdout, dtype=np.float32).copy()

    duration = float(len(samples)) / SAMPLE_RATE
    return samples, duration
