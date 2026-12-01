"""Shared audio feature extraction for training and inference.

Manifest rows represent event-centred clips. Files longer than one second are
centre-cropped so the feature extractor does not silently discard an event
that occurs after the first second.
"""
from pathlib import Path

import librosa
import numpy as np

SR = 16000
SECONDS = 1.0
MELS = 40
N_FFT = 512
HOP_LENGTH = 160


def logmel(path):
    """Return a fixed-shape normalized log-Mel spectrogram for one audio file."""
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"Audio file not found: {path}")
    signal, _ = librosa.load(str(path), sr=SR, mono=True)
    sample_count = int(SR * SECONDS)
    signal = np.asarray(signal, dtype=np.float32)
    if signal.size == 0:
        raise ValueError(f"Audio file contains no decodable samples: {path}")
    if not np.isfinite(signal).all():
        raise ValueError(f"Audio contains non-finite samples: {path}")
    if signal.size < sample_count:
        signal = np.pad(signal, (0, sample_count - signal.size))
    elif signal.size > sample_count:
        start = (signal.size - sample_count) // 2
        signal = signal[start:start + sample_count]

    mel = librosa.feature.melspectrogram(
        y=signal, sr=SR, n_fft=N_FFT, hop_length=HOP_LENGTH,
        n_mels=MELS, fmin=50, fmax=7600, power=2.0,
    )
    db = librosa.power_to_db(mel, ref=np.max)
    features = ((db + 80.0) / 80.0).astype(np.float32)
    if not np.isfinite(features).all():
        raise ValueError(f"Non-finite audio features generated for {path}")
    return features
