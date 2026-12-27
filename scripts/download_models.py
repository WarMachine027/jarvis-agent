"""Descarga una única vez los modelos locales de voz (Kokoro ONNX, Piper TTS, openWakeWord y faster-whisper)."""

from __future__ import annotations

import urllib.request
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
MODELS_DIR = PROJECT_ROOT / "models"


def download_file(url: str, dest: Path) -> None:
    if dest.exists() and dest.stat().st_size > 100:
        print(f"[OK] Ya existe: {dest.relative_to(PROJECT_ROOT)} ({dest.stat().st_size / 1e6:.2f} MB)")
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    print(f"[Descargando] {dest.name}...")
    req = urllib.request.Request(url, headers={"User-Agent": "JarvisLocalSetup/1.0"})
    with urllib.request.urlopen(req, timeout=180) as resp, dest.open("wb") as out:
        while True:
            chunk = resp.read(256 * 1024)
            if not chunk:
                break
            out.write(chunk)
    print(f"[OK] Guardado: {dest.relative_to(PROJECT_ROOT)} ({dest.stat().st_size / 1e6:.2f} MB)")


def main() -> None:
    kokoro_dir = MODELS_DIR / "kokoro"
    piper_dir = MODELS_DIR / "piper"
    oww_dir = MODELS_DIR / "openwakeword"
    whisper_dir = MODELS_DIR / "whisper"
    for d in (kokoro_dir, piper_dir, oww_dir, whisper_dir):
        d.mkdir(parents=True, exist_ok=True)

    # 1. Voz humana Kokoro-82M v1.0 ONNX (+ 5 personajes clonados en jarvis/voice/presets/character_packs.npz, 24 kHz en CPU)
    kokoro_base = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"
    download_file(f"{kokoro_base}/kokoro-v1.0.int8.onnx", kokoro_dir / "kokoro-v1.0.int8.onnx")
    download_file(f"{kokoro_base}/voices-v1.0.bin", kokoro_dir / "voices-v1.0.bin")

    # 1b. Adaptador ONNX ligero de clonación Zero-Shot para Kokoro (~55 MB, sin PyTorch)
    tuner_dir = MODELS_DIR / "kokoro_tuner"
    tuner_dir.mkdir(parents=True, exist_ok=True)
    tuner_base = "https://huggingface.co/remsky/kokoro-inno-clone-tuner/resolve/v0.2.0-onnx"
    download_file(f"{tuner_base}/model.safetensors", tuner_dir / "model.safetensors")
    download_file(f"{tuner_base}/model.onnx", tuner_dir / "model.onnx")

    # 2. Voz Piper TTS en español (respaldo ultraligero)
    base_piper = "https://huggingface.co/rhasspy/piper-voices/resolve/main/es/es_MX/claude/high"
    download_file(f"{base_piper}/es_MX-claude-high.onnx?download=true", piper_dir / "es_MX-claude-high.onnx")
    download_file(
        f"{base_piper}/es_MX-claude-high.onnx.json?download=true",
        piper_dir / "es_MX-claude-high.onnx.json",
    )

    # 3. Modelos ONNX de openWakeWord (extractores + hey_jarvis)
    oww_files = {
        "melspectrogram.onnx": "https://github.com/dscripka/openWakeWord/releases/download/v0.5.1/melspectrogram.onnx",
        "embedding_model.onnx": "https://github.com/dscripka/openWakeWord/releases/download/v0.5.1/embedding_model.onnx",
        "hey_jarvis_v0.1.onnx": "https://github.com/dscripka/openWakeWord/releases/download/v0.5.1/hey_jarvis_v0.1.onnx",
    }
    for name, url in oww_files.items():
        download_file(url, oww_dir / name)

    # 4. Modelo faster-whisper 'small' en caché local
    print("[Verificando] faster-whisper 'small' (int8, CPU)...")
    from faster_whisper import WhisperModel

    WhisperModel("small", device="cpu", compute_type="int8", download_root=str(whisper_dir))
    print("[OK] faster-whisper 'small' listo en caché local.")


if __name__ == "__main__":
    main()
