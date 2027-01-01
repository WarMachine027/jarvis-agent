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


def download_file(url: str, dest: Path, expected_size: int = 0, retries: int = 3) -> bool:
    """Descarga un archivo con reintentos si no existe o si cambió su tamaño esperado."""
    import time

    if dest.exists() and dest.stat().st_size > 100:
        cur_size = dest.stat().st_size
        if expected_size <= 0 or cur_size == expected_size:
            print(f"[OK] Ya actualizado: {dest.relative_to(PROJECT_ROOT)} ({cur_size / 1e6:.2f} MB)")
            return False
        print(
            f"[Actualizando] {dest.name}: tamaño local {cur_size} != esperado {expected_size}, reemplazando..."
        )
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    last_exc: Exception | None = None
    for attempt in range(1, max(1, retries) + 1):
        try:
            print(f"[Descargando] {dest.name} (intento {attempt}/{retries})...")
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
        except Exception as exc:
            last_exc = exc
            tmp.unlink(missing_ok=True)
            if attempt < retries:
                time.sleep(1.5 * attempt)
    assert last_exc is not None
    raise last_exc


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
    # Cortana (Erica Edwards) se sirve con Piper 19,669 ep directamente dentro de models/rvc/cortana/
    cortana_rvc_dir = MODELS_DIR / "rvc" / "cortana"
    cortana_rvc_dir.mkdir(parents=True, exist_ok=True)
    cortana_piper = "https://huggingface.co/spaces/HirCoir/Piper-TTS-Spanish/resolve/main"
    errors: list[str] = []
    for fn in ("es_MX-cortana-19669-epoch-high.onnx", "es_MX-cortana-19669-epoch-high.onnx.json"):
        try:
            download_file(f"{cortana_piper}/{fn}", cortana_rvc_dir / fn)
        except Exception as exc:
            errors.append(f"cortana/{fn}: {exc}")

    # 2b. Frontends base ONNX para conversión local de actores RVC v2 (SwiftF0 + ContentVec-768)
    rvc_base = MODELS_DIR / "rvc" / "base"
    rvc_base.mkdir(parents=True, exist_ok=True)
    for url, dst in (
        ("https://huggingface.co/IAHispano/Applio/resolve/main/Resources/predictors/swift.onnx", rvc_base / "swift.onnx"),
        ("https://huggingface.co/NaruseMioShirakana/MoeSS-SUBModel/resolve/main/vec-768-layer-12.onnx", rvc_base / "vec-768-layer-12.onnx"),
    ):
        try:
            download_file(url, dst)
        except Exception as exc:
            errors.append(f"{dst.name}: {exc}")

    # 2c. Voces RVC v2 40 kHz GAN (dirigido directamente por RVC_RELEASE_MANIFEST: ultron, jarvis, viernes, circ, edith)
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
    for fname, meta in sorted(RVC_RELEASE_MANIFEST.items()):
        rel_folder = str(meta.get("folder") or "").strip()
        if not rel_folder:
            if fname.endswith(".pth"):
                rel_folder = fname[:-4]
            elif fname.startswith("added_") and fname.endswith("_v2.index"):
                rel_folder = fname[len("added_") : -len("_v2.index")]
        if not rel_folder or rel_folder == "cortana":
            continue
        dest = MODELS_DIR / "rvc" / rel_folder / fname
        exp_size = int(meta.get("size", 0) or 0)
        if is_rvc_asset_up_to_date(dest, local_manifest):
            print(f"[OK] Ya actualizado: {dest.relative_to(PROJECT_ROOT)} ({dest.stat().st_size / 1e6:.2f} MB)")
            continue
        try:
            download_file(f"{rvc_rel}/{fname}", dest, expected_size=exp_size)
            local_manifest[fname] = dict(meta)
            manifest_changed = True
        except Exception as exc:
            errors.append(f"{rel_folder}/{fname}: {exc}")
    if manifest_changed:
        save_local_rvc_manifest(local_manifest)

    # 3. Modelos ONNX de openWakeWord (extractores + hey_jarvis)
    oww_files = {
        "melspectrogram.onnx": "https://github.com/dscripka/openWakeWord/releases/download/v0.5.1/melspectrogram.onnx",
        "embedding_model.onnx": "https://github.com/dscripka/openWakeWord/releases/download/v0.5.1/embedding_model.onnx",
        "hey_jarvis_v0.1.onnx": "https://github.com/dscripka/openWakeWord/releases/download/v0.5.1/hey_jarvis_v0.1.onnx",
    }
    for name, url in oww_files.items():
        try:
            download_file(url, oww_dir / name)
        except Exception as exc:
            errors.append(f"oww/{name}: {exc}")

    # 3b. Modelo neural CAM++ ONNX (28 MB, 0.68% EER, 0 MB VRAM) para Voice ID de alta precisión
    try:
        from jarvis.voice.speaker_verify import download_campplus_model

        ok_c, msg_c = download_campplus_model()
        print(f"[{'OK' if ok_c else 'WARN'}] Voice ID CAM++: {msg_c}")
    except Exception as exc:
        errors.append(f"speaker_id/campplus: {exc}")

    # 4. Modelos faster-whisper 'tiny' (wake word) y 'small' (comandos) en caché local
    from faster_whisper import WhisperModel

    for w_size in ("tiny", "small"):
        print(f"[Verificando] faster-whisper '{w_size}' (int8, CPU)...")
        try:
            WhisperModel(w_size, device="cpu", compute_type="int8", download_root=str(whisper_dir))
            print(f"[OK] faster-whisper '{w_size}' listo en caché local.")
        except Exception as exc:
            errors.append(f"whisper/{w_size}: {exc}")

    if errors:
        print("\n=== RESUMEN DE ERRORES ===")
        for e in errors:
            print("  [FAIL]", e)
        sys.exit(1)


if __name__ == "__main__":
    main()
