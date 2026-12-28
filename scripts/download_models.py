"""Descarga una única vez los modelos locales de voz (Kokoro ONNX, Piper TTS, openWakeWord y faster-whisper)."""

from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
MODELS_DIR = PROJECT_ROOT / "models"
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def download_file(url: str, dest: Path, expected_size: int = 0) -> bool:
    """Descarga un archivo si no existe o si cambió su tamaño esperado. Devuelve True si se descargó."""
    if dest.exists() and dest.stat().st_size > 100:
        cur_size = dest.stat().st_size
        if expected_size <= 0 or cur_size == expected_size:
            print(f"[OK] Ya actualizado: {dest.relative_to(PROJECT_ROOT)} ({cur_size / 1e6:.2f} MB)")
            return False
        print(
            f"[Actualizando] {dest.name}: tamaño local {cur_size} != esperado {expected_size}, reemplazando..."
        )
        dest.unlink(missing_ok=True)
    dest.parent.mkdir(parents=True, exist_ok=True)
    print(f"[Descargando] {dest.name}...")
    tmp = dest.with_suffix(dest.suffix + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "JarvisLocalSetup/1.0"})
    with urllib.request.urlopen(req, timeout=180) as resp, tmp.open("wb") as out:
        while True:
            chunk = resp.read(256 * 1024)
            if not chunk:
                break
            out.write(chunk)
    tmp.replace(dest)
    print(f"[OK] Guardado: {dest.relative_to(PROJECT_ROOT)} ({dest.stat().st_size / 1e6:.2f} MB)")
    return True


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

    # 2. Voces Piper TTS en español mexicano (donantes ultrarrápidas es_MX + respaldo ultraligero)
    base_piper = "https://huggingface.co/rhasspy/piper-voices/resolve/main/es/es_MX/claude/high"
    download_file(f"{base_piper}/es_MX-claude-high.onnx?download=true", piper_dir / "es_MX-claude-high.onnx")
    download_file(
        f"{base_piper}/es_MX-claude-high.onnx.json?download=true",
        piper_dir / "es_MX-claude-high.onnx.json",
    )
    ald_piper = "https://huggingface.co/rhasspy/piper-voices/resolve/main/es/es_MX/ald/medium"
    download_file(f"{ald_piper}/es_MX-ald-medium.onnx?download=true", piper_dir / "es_MX-ald-medium.onnx")
    download_file(
        f"{ald_piper}/es_MX-ald-medium.onnx.json?download=true",
        piper_dir / "es_MX-ald-medium.onnx.json",
    )
    cortana_piper = "https://huggingface.co/spaces/HirCoir/Piper-TTS-Spanish/resolve/main"
    download_file(f"{cortana_piper}/es_MX-cortana-19669-epoch-high.onnx", piper_dir / "es_MX-cortana-19669-epoch-high.onnx")
    download_file(
        f"{cortana_piper}/es_MX-cortana-19669-epoch-high.onnx.json",
        piper_dir / "es_MX-cortana-19669-epoch-high.onnx.json",
    )

    # 2b. Frontends base ONNX para conversión local de actores RVC v2 (SwiftF0 + ContentVec-768)
    rvc_base = MODELS_DIR / "rvc" / "base"
    rvc_base.mkdir(parents=True, exist_ok=True)
    download_file(
        "https://huggingface.co/IAHispano/Applio/resolve/main/Resources/predictors/swift.onnx",
        rvc_base / "swift.onnx",
    )
    download_file(
        "https://huggingface.co/NaruseMioShirakana/MoeSS-SUBModel/resolve/main/vec-768-layer-12.onnx",
        rvc_base / "vec-768-layer-12.onnx",
    )

    # 2c. 5 voces RVC v2 40 kHz GAN (Espanol Latino) desde GitHub Release voices-rvc-v2
    # Sincronización incremental: solo descarga archivos nuevos/cambiados y borra los obsoletos automáticamente.
    from jarvis.voice.tts_installer import (
        RVC_RELEASE_MANIFEST,
        is_rvc_asset_up_to_date,
        load_local_rvc_manifest,
        prune_obsolete_rvc_files,
        save_local_rvc_manifest,
    )

    removed = prune_obsolete_rvc_files()
    if removed:
        print(f"[Limpieza] Eliminados {len(removed)} archivo(s) obsoleto(s)/temporal(es).")

    local_manifest = load_local_rvc_manifest()
    rvc_rel = "https://github.com/WarMachine027/jarvis-agent/releases/download/voices-rvc-v2"
    manifest_changed = False
    for char_name in ("circ", "cortana", "jarvis", "ultron", "viernes"):
        char_dir = MODELS_DIR / "rvc" / char_name
        for fname in (f"{char_name}.pth", f"added_{char_name}_v2.index"):
            dest = char_dir / fname
            expected = RVC_RELEASE_MANIFEST.get(fname, {})
            exp_size = int(expected.get("size", 0) or 0)
            if is_rvc_asset_up_to_date(dest, local_manifest):
                print(f"[OK] Ya actualizado: {dest.relative_to(PROJECT_ROOT)} ({dest.stat().st_size / 1e6:.2f} MB)")
                continue
            download_file(f"{rvc_rel}/{fname}", dest, expected_size=exp_size)
            if fname in RVC_RELEASE_MANIFEST:
                local_manifest[fname] = dict(RVC_RELEASE_MANIFEST[fname])
                manifest_changed = True
    if manifest_changed:
        save_local_rvc_manifest(local_manifest)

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
