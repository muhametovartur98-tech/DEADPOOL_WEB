import sys
import types
import wave
import io
import time
import threading
import subprocess
import importlib.util
from pathlib import Path

import numpy as np
import imageio_ffmpeg

FFMPEG_EXE = imageio_ffmpeg.get_ffmpeg_exe()


BASE_DIR = Path(__file__).resolve().parent
MODEL_DIR = Path.home() / "mat_tts_lab"
ONNX_DIR = MODEL_DIR / "onnx"
INFERENCE_FILE = MODEL_DIR / "inference_onnx.py"

OUTPUT_DIR = BASE_DIR / "voice_output"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

FILTER = (
    "equalizer=f=120:t=q:w=1:g=2,"
    "equalizer=f=2500:t=q:w=1:g=2.5,"
    "acompressor=threshold=0.10:ratio=3:attack=10:release=120"
)

TTS_SETTINGS = {
    "speaker": "ruslan",
    "style": "neutral",
    "solver": "midpoint",
    "steps": 8,
    "cfg_scale": 1.5,
    "temperature": 0.80,
    "speed": 1.10,
    "seed": 42,
}

_lock = threading.Lock()
_tts = None


def _write_wav(path, data, sample_rate):
    audio = np.asarray(data, dtype=np.float32).reshape(-1)
    audio = np.clip(np.nan_to_num(audio), -1, 1)
    pcm = (audio * 32767).astype("<i2")

    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(pcm.tobytes())


def _load_model():
    global _tts

    if _tts is not None:
        return _tts

    if not ONNX_DIR.exists():
        raise FileNotFoundError("Mat-TTS ONNX model not found")

    if not INFERENCE_FILE.exists():
        raise FileNotFoundError("inference_onnx.py not found")

    sf = types.ModuleType("soundfile")
    sf.write = _write_wav
    sys.modules["soundfile"] = sf

    spec = importlib.util.spec_from_file_location(
        "mattts_inference",
        INFERENCE_FILE,
    )

    if spec is None or spec.loader is None:
        raise RuntimeError("Cannot load Mat-TTS inference module")

    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    started = time.perf_counter()

    _tts = module.MatchaRuOnnxTTS(
        ONNX_DIR,
        precision="int8",
        provider="cpu",
        threads=1,
        load_stress_dict=True,
    )

    print(
        f"[TTS] Mat-TTS загружен за "
        f"{time.perf_counter() - started:.2f} сек."
    )

    return _tts


def synthesize_to_mp3(text, filename=None):
    text = str(text).strip()

    if not text:
        raise ValueError("TTS text is empty")

    if len(text) > 4000:
        raise ValueError("TTS text is too long")

    with _lock:
        tts = _load_model()

        timestamp = time.strftime("%Y%m%d_%H%M%S")

        if filename is None:
            filename = f"deadpool_{timestamp}.mp3"

        filename = Path(filename).name

        if not filename.lower().endswith(".mp3"):
            filename += ".mp3"

        output = OUTPUT_DIR / filename
        temporary_wav = OUTPUT_DIR / f"{output.stem}.wav"

        started = time.perf_counter()

        try:
            audio = tts.synthesize(
                text,
                **TTS_SETTINGS,
            )

            _write_wav(
                temporary_wav,
                audio,
                tts.sample_rate,
            )

            subprocess.run(
                [
                    FFMPEG_EXE,
                    "-y",
                    "-v",
                    "error",
                    "-i",
                    str(temporary_wav),
                    "-af",
                    FILTER,
                    "-codec:a",
                    "libmp3lame",
                    "-b:a",
                    "128k",
                    str(output),
                ],
                check=True,
                timeout=180,
            )

            if not output.exists() or output.stat().st_size == 0:
                raise RuntimeError("Generated MP3 is empty")

            duration = len(audio) / tts.sample_rate

            print(
                f"[TTS] Готово: {duration:.1f} сек., "
                f"{time.perf_counter() - started:.2f} сек."
            )

            return output

        finally:
            temporary_wav.unlink(missing_ok=True)



# DEADPOOL_STREAM_V1
def synthesize_to_wav_bytes(text):
    text = str(text).strip()
    if not text or len(text) > 4000:
        raise ValueError("TTS text must contain 1..4000 characters")
    total_started = time.perf_counter()
    lock_started = time.perf_counter()
    with _lock:
        tts = _load_model()
        synth_started = time.perf_counter()
        print(f"[TTS DEBUG] synth_start chars={len(text)}", flush=True)
        audio = tts.synthesize(text, **TTS_SETTINGS)
        synth_elapsed = time.perf_counter() - synth_started
        print(f"[TTS DEBUG] synth_done seconds={synth_elapsed:.2f}", flush=True)
        lock_elapsed = time.perf_counter() - lock_started
        audio = np.asarray(audio, dtype=np.float32).reshape(-1)
        audio = np.clip(np.nan_to_num(audio), -1, 1)
        pcm = (audio * 32767).astype("<i2")
        raw = io.BytesIO()
        with wave.open(raw, "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(tts.sample_rate)
            wav.writeframes(pcm.tobytes())
    ffmpeg_started = time.perf_counter()
    print("[TTS DEBUG] ffmpeg_start", flush=True)
    result = subprocess.run(
        [FFMPEG_EXE, "-hide_banner", "-loglevel", "error",
         "-i", "pipe:0", "-af", FILTER, "-c:a", "pcm_s16le",
         "-f", "wav", "pipe:1"],
        input=raw.getvalue(), stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, check=True, timeout=180,
    )
    ffmpeg_elapsed = time.perf_counter() - ffmpeg_started
    print(f"[TTS DEBUG] ffmpeg_done seconds={ffmpeg_elapsed:.2f}", flush=True)
    print(
        f"[TTS TIMING] chars={len(text)} "
        f"lock={lock_elapsed:.2f}s "
        f"synth={synth_elapsed:.2f}s "
        f"ffmpeg={ffmpeg_elapsed:.2f}s "
        f"total={time.perf_counter() - total_started:.2f}s",
        flush=True
    )
    if not result.stdout:
        raise RuntimeError("Empty WAV from Mat-TTS")
    import struct

    wav_bytes = bytearray(result.stdout)
    if len(wav_bytes) < 44 or wav_bytes[:4] != b"RIFF" or wav_bytes[8:12] != b"WAVE":
        raise ValueError("FFmpeg вернул некорректный WAV")

    data_pos = wav_bytes.find(b"data")
    if data_pos < 0 or data_pos + 8 > len(wav_bytes):
        raise ValueError("В WAV не найден корректный блок data")

    struct.pack_into("<I", wav_bytes, 4, len(wav_bytes) - 8)
    struct.pack_into("<I", wav_bytes, data_pos + 4, len(wav_bytes) - data_pos - 8)

    return bytes(wav_bytes)


def get_status():
    return {
        "model": "Mat-TTS INT8",
        "loaded": _tts is not None,
        "output_dir": str(OUTPUT_DIR),
        "settings": dict(TTS_SETTINGS),
    }
