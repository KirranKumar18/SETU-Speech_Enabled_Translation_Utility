import logging
import shutil
import subprocess
from pathlib import Path
from app.config import settings

logger = logging.getLogger("setu.exotel_audio")


def _get_ffmpeg_binary() -> str:
    """Locate ffmpeg on PATH or fall back to imageio-ffmpeg's bundled binary (for Vercel serverless)."""
    ffmpeg_bin = shutil.which("ffmpeg")
    if ffmpeg_bin:
        return ffmpeg_bin
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as exc:
        raise RuntimeError(f"ffmpeg binary not found in PATH or imageio-ffmpeg: {exc}") from exc


def ensure_exotel_wav(mp3_rel_path: str) -> str:
    """
    Convert a synthesized MP3 audio file under static/ into an Exotel-compliant
    8000 Hz, 16-bit, Mono PCM WAV file under static/audio/exotel/.

    Returns the relative path under static/ (e.g. 'audio/exotel/NDLS_P1_hi_1234abcd.wav').
    """
    if not mp3_rel_path:
        raise ValueError("mp3_rel_path must not be empty.")

    rel_clean = mp3_rel_path.lstrip("/")
    if rel_clean.startswith("audio/"):
        src_path = (settings.AUDIO_DIR / rel_clean[len("audio/"):]).resolve()
        if not src_path.exists():
            src_path = (settings.STATIC_DIR / rel_clean).resolve()
    else:
        src_path = (settings.STATIC_DIR / rel_clean).resolve()

    if not src_path.exists() or src_path.stat().st_size == 0:
        raise FileNotFoundError(f"Source audio file not found or empty: {src_path}")

    settings.EXOTEL_AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    wav_filename = f"{src_path.stem}.wav"
    dst_path = settings.EXOTEL_AUDIO_DIR / wav_filename
    rel_wav_path = f"audio/exotel/{wav_filename}"

    if dst_path.exists() and dst_path.stat().st_size > 0:
        return rel_wav_path

    ffmpeg_bin = _get_ffmpeg_binary()

    cmd = [
        ffmpeg_bin,
        "-y",
        "-i", str(src_path),
        "-ar", "8000",
        "-ac", "1",
        "-acodec", "pcm_s16le",
        str(dst_path),
    ]

    result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if result.returncode != 0 or not dst_path.exists() or dst_path.stat().st_size == 0:
        logger.error(f"ffmpeg conversion failed for {src_path}: {result.stderr}")
        raise RuntimeError(f"ffmpeg failed to convert audio to Exotel WAV format: {result.stderr.strip()}")

    logger.info(f"Converted {src_path.name} -> {rel_wav_path} (8000 Hz, 16-bit mono WAV)")
    return rel_wav_path
