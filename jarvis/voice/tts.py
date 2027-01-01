"""Motor TTS (Texto a voz) multi-motor para Asistente de IA Local (0 MB VRAM).

Motores soportados desde config.yaml:
- 'kokoro'     (100% offline, CPU, 24 kHz, calidad rival de Edge): Kokoro-82M ONNX + 5 Voces Clonadas de Personajes
               ('char_ultron', 'char_jarvis', 'char_viernes', 'char_cortana', 'char_circ'), clones ONNX propios y 54 voces base.
- 'piper'      (100% offline, CPU, ligero): Piper TTS ONNX (Cortana Halo Latino 19669 épocas, Darkred, Veritasium, Claude, etc.).
- 'sapi'       (100% offline, nativo Win11): Voces integradas de Windows (SAPI5, sin descargas).
- 'edge'       (opcional, requiere internet): Microsoft Edge Neural TTS >= 7.4.3 con respaldo automático offline.
- 'elevenlabs' (opcional opt-in vía variable JARVIS_ELEVENLABS_API_KEY, 0% telemetría, respaldo offline).
- 'openai_tts' (opcional opt-in compatible con OpenAI TTS, Fish Audio proxy, Kokoro-FastAPI o AllTalk local).
- 'clone'      (100% offline, GPU opcional): Coqui XTTS-v2 sobre muestras en models/voices_custom/.
"""

from __future__ import annotations

import asyncio
import logging
import os
import queue
import re
import tempfile
import threading
import wave
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import Any, Optional

import numpy as np
import sounddevice as sd

from jarvis.config import PROJECT_ROOT, TTSConfig
from jarvis.ui.audio_reactive import AUDIO_BUS
from jarvis.voice.character_voices import (
    apply_character_mastering,
    infer_active_character_key,
    resolve_kokoro_voice,
)
from jarvis.voice.rvc_engine import (
    RVC_ENGINE,
    is_character_rvc_ready,
    is_rvc_base_ready,
    resolve_rvc_voice_files,
)

logger = logging.getLogger(__name__)


_WARM_ESPEAK_BACKENDS: dict[str, Any] = {}
_WARM_ESPEAK_LOCK = threading.Lock()


def _attach_warm_espeak_cache(kokoro_obj: Any) -> Any:
    """Reutiliza un EspeakBackend cálido por idioma en kokoro_onnx para eliminar el reinicio repetido de espeak-1.52.0."""
    try:
        tok = getattr(kokoro_obj, "tokenizer", None)
        if tok is None or getattr(tok, "_jarvis_espeak_cached", False):
            return kokoro_obj
        from phonemizer.backend import EspeakBackend
        from phonemizer.separator import Separator
        from kokoro_onnx import tokenizer as kt

        def _warm_phonemize(text: str, lang: str = "en-us", norm: bool = True) -> str:
            if norm:
                text = kt.Tokenizer.normalize_text(text)
            with _WARM_ESPEAK_LOCK:
                be = _WARM_ESPEAK_BACKENDS.get(lang)
                if be is None:
                    be = EspeakBackend(language=lang, preserve_punctuation=True, with_stress=True)
                    _WARM_ESPEAK_BACKENDS[lang] = be
                out = be.phonemize([text], separator=Separator(), strip=False)
            raw_ph = out[0] if out else ""
            filtered = "".join(ch for ch in raw_ph if ch in tok.vocab)
            return filtered.strip()

        tok.phonemize = _warm_phonemize
        tok._jarvis_espeak_cached = True
    except Exception as exc:
        logger.debug("No se pudo activar caché cálida de EspeakBackend: %s", exc)
    return kokoro_obj


class StreamingSentenceSpeaker:
    """Cola streaming frase-a-frase: habla la oración 1 mientras el LLM sigue generando las oraciones 2 y 3."""

    _ABBREV_END_RE = re.compile(r"(?:\b(?:sr|sra|dr|dra|ing|ej|etc|aprox|prof|lic|pág|pag|fig|no|núm|num|vol|av|vs)\.)\s*$", re.IGNORECASE)
    _SENT_END_RE = re.compile(r"([.!?;\n]+)\s+")

    def __init__(
        self,
        tts: "LocalTTS",
        *,
        on_spoken_chunk: Optional[Any] = None,
        on_speaking_start: Optional[Any] = None,
        is_cancelled: Optional[Any] = None,
        min_chars: int = 24,
    ) -> None:
        self.tts = tts
        self.on_spoken_chunk = on_spoken_chunk
        self.on_speaking_start = on_speaking_start
        self.is_cancelled = is_cancelled
        self.min_chars = max(12, int(min_chars))
        self._buf = ""
        self._q: "queue.Queue[Optional[str]]" = queue.Queue()
        self._started_worker = False
        self._worker: Optional[threading.Thread] = None
        self._spoken_parts: list[str] = []
        self._enqueued_count: int = 0
        self._had_tool_in_turn = False
        self._lock = threading.Lock()

    def _ensure_worker(self) -> None:
        if self._started_worker:
            return
        self._started_worker = True
        self._worker = threading.Thread(target=self._run_worker, name="JarvisStreamTTS", daemon=True)
        self._worker.start()

    def _cancelled(self) -> bool:
        try:
            return bool(self.is_cancelled and self.is_cancelled())
        except Exception:
            return False

    def _enqueue(self, sentence: str) -> None:
        clean = (sentence or "").strip()
        if not clean or self._cancelled():
            return
        self._ensure_worker()
        self._enqueued_count += 1
        self._q.put(clean)

    def _run_worker(self) -> None:
        first = True
        while True:
            item = self._q.get()
            if item is None:
                break
            if self._cancelled():
                continue
            if first:
                first = False
                if self.on_speaking_start is not None:
                    try:
                        self.on_speaking_start()
                    except Exception:
                        pass
            try:
                if self.on_spoken_chunk is not None:
                    self.on_spoken_chunk(item)
                self._spoken_parts.append(item)
                self.tts.speak(item)
            except Exception as exc:
                logger.warning("Error reproduciendo frase en streaming TTS: %s", exc)

    def on_event(self, kind: str, payload: dict) -> None:
        """Recibe eventos de `agent.run(..., on_event=...)`."""
        if kind == "stream_discard":
            # El agente descartó un paso intermedio (reintento/timeout): abortar audio en cola de inmediato
            self.abort()
            with self._lock:
                self._enqueued_count = 0
                self._spoken_parts.clear()
                self._spoken_after_tool = False
            return
        if kind == "tool_call":
            # Si el LLM invocó una herramienta, descartar prosa parcial previa al tool_call y vaciar cola pendiente
            with self._lock:
                self._had_tool_in_turn = True
                self._buf = ""
                self._spoken_after_tool = False
            while not self._q.empty():
                try:
                    self._q.get_nowait()
                except Exception:
                    break
            return
        if kind == "stream_start":
            with self._lock:
                self._buf = ""
            return
        if kind != "token":
            return
        tok = str(payload.get("text") or "")
        if not tok or self._cancelled():
            return
        with self._lock:
            self._buf += tok
            search_pos = 0
            while True:
                m = self._SENT_END_RE.search(self._buf, search_pos)
                if not m:
                    break
                cut = m.end()
                cand = self._buf[:cut].strip()
                # Avanzar cursor (no abortar con break) si es frase corta ("Hola.") o abreviatura ("Sr.")
                if (
                    len(cand) < self.min_chars
                    or self._ABBREV_END_RE.search(cand)
                    or cand.lower().startswith("{")
                    or "tool_calls" in cand.lower()
                ):
                    search_pos = cut
                    continue
                self._buf = self._buf[cut:]
                search_pos = 0
                if getattr(self, "_had_tool_in_turn", False):
                    self._spoken_after_tool = True
                self._enqueue(cand)

    def finish(self, final_reply: str = "", timeout_sec: float = 45.0) -> bool:
        """Encola cualquier resto pendiente y espera a que termine el audio. Retorna True si ya habló la respuesta final."""
        if self._cancelled():
            self.abort()
            return self._enqueued_count > 0
        with self._lock:
            rem = self._buf.strip()
            self._buf = ""
            if getattr(self, "_had_tool_in_turn", False) and not getattr(self, "_spoken_after_tool", False):
                # Solo hubo prosa antes de las herramientas; abortar cualquier cola residual y dejar hablar final_reply
                if self._enqueued_count > 0:
                    pass
                else:
                    return False
            if self._enqueued_count == 0:
                return False
            # Si la respuesta final fue sustituida (ej. timeout/fallback) y no coincide con lo ya encolado, abortar lo viejo
            norm_final = (final_reply or "").strip().lower()
            if norm_final and self._spoken_parts:
                first_spoken = self._spoken_parts[0].strip().lower()[:24]
                if first_spoken and first_spoken not in norm_final:
                    need_abort_mismatch = True
                else:
                    need_abort_mismatch = False
            else:
                need_abort_mismatch = False
            if not need_abort_mismatch and rem and not rem.startswith("{") and "tool_calls" not in rem.lower():
                self._enqueue(rem)
        if need_abort_mismatch or (getattr(self, "_had_tool_in_turn", False) and not getattr(self, "_spoken_after_tool", False)):
            self.abort()
            return False
        if self._worker is not None:
            self._q.put(None)
            self._worker.join(timeout=timeout_sec)
            if self._worker.is_alive():
                # Jamás dejar un hilo zombi hablando en segundo plano tras expirar el turno
                self.abort()
        return self._enqueued_count > 0

    def abort(self) -> None:
        with self._lock:
            self._buf = ""
        while not self._q.empty():
            try:
                self._q.get_nowait()
            except Exception:
                break
        try:
            self.tts.stop()
        except Exception:
            pass
        if self._worker is not None:
            self._q.put(None)


def _ensure_ascii_espeak_dir(src_dir: str | Path, tag: str = "espeak-ng-data") -> str:
    """Garantiza una ruta 100% ASCII para espeak-ng C++ cuando el usuario de Windows contiene tildes (ej. 'C:\\Users\\Tomás')."""
    src = Path(src_dir)
    s = str(src)
    if all(ord(c) < 128 for c in s):
        return s
    import shutil

    public_base = Path(os.environ.get("PUBLIC", r"C:\Users\Public")) / ".jarvis_espeak"
    dst = public_base / tag
    if not (dst / "phontab").exists() and src.exists():
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(src, dst, dirs_exist_ok=True)
    return str(dst)


def clean_text_for_speech(text: str) -> str:
    """Limpia formato markdown y símbolos para que suene natural al hablar."""
    if not text:
        return ""
    text = re.sub(r"```.*?```", " ", text, flags=re.DOTALL)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"https?://\S+", "el enlace", text)
    text = re.sub(r"[*_`#>~|]", " ", text)
    text = re.sub(r"\n+", ". ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def split_sentences(text: str) -> list[str]:
    """Divide un texto en frases cortas sin cortar siglas ('E.D.I.T.H.') ni abreviaturas ('Sr.', 'Dr.')."""
    protected = re.sub(
        r"\b((?:[A-Za-z]\.){2,}|Sr\.|Sra\.|Dr\.|Dra\.|Ing\.|Lic\.|Prof\.|ej\.|etc\.|vs\.|p\.ej\.)",
        lambda m: m.group(0).replace(".", "\u0001"),
        text,
        flags=re.IGNORECASE,
    )
    parts = re.split(r"(?<=[.!?])\s+", protected)
    result = [p.replace("\u0001", ".").strip() for p in parts if p.strip()]
    return result or ([text] if text else [])


def list_cloned_voices() -> list[str]:
    """Lista las muestras de voz (.wav/.mp3/.m4a/.ogg/.flac) guardadas localmente en models/voices_custom/."""
    custom_dir = PROJECT_ROOT / "models" / "voices_custom"
    if not custom_dir.exists():
        return []
    exts = {".wav", ".mp3", ".m4a", ".ogg", ".flac"}
    return sorted(
        f"models/voices_custom/{p.name}"
        for p in custom_dir.iterdir()
        if p.is_file() and p.suffix.lower() in exts
    )


def is_xtts_installed() -> bool:
    """Comprueba si el motor local de clonación Coqui XTTS-v2 está completo (TTS + torch + torchaudio)."""
    try:
        import importlib.util

        return (
            importlib.util.find_spec("TTS") is not None
            and importlib.util.find_spec("torch") is not None
            and importlib.util.find_spec("torchaudio") is not None
        )
    except Exception:
        return False


def _decode_compressed_audio_to_pcm24k(audio_file: str | Path) -> np.ndarray:
    """Decodifica MP3/WAV/OGG a PCM float32 mono 24 kHz en [-1, 1] usando PyAV."""
    import av

    with av.open(str(audio_file)) as container:
        stream = container.streams.audio[0]
        resampler = av.AudioResampler(format="s16", layout="mono", rate=24000)
        chunks = []
        for frame in container.decode(stream):
            for rf in resampler.resample(frame):
                chunks.append(rf.to_ndarray().reshape(-1))
    if not chunks:
        return np.zeros(0, dtype=np.float32)
    return np.concatenate(chunks).astype(np.float32) / 32768.0


def _run_coro_sync(coro):
    """Ejecuta una corrutina asyncio incluso si el hilo actual ya tiene un loop activo."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


class LocalTTS:
    """Sintetiza voz natural usando Kokoro (+ 5 Personajes), Piper, SAPI5, Edge Neural, ElevenLabs, OpenAI-TTS o XTTS-v2."""

    def __init__(
        self,
        config: TTSConfig,
        model_path: Path,
        config_path: Optional[Path] = None,
        output_device: Optional[int] = None,
        kokoro_model_path: Optional[Path] = None,
        kokoro_voices_path: Optional[Path] = None,
    ) -> None:
        self.config = config
        self.model_path = Path(model_path)
        self.config_path = Path(config_path) if config_path else Path(f"{model_path}.json")
        self.kokoro_model_path = (
            Path(kokoro_model_path)
            if kokoro_model_path
            else (PROJECT_ROOT / config.kokoro_model).resolve()
        )
        # Auto-preferir Kokoro FP32 / FP16 si están instalados localmente (elimina el siseo de cuantización INT8)
        for better_name in ("kokoro-v1.0.onnx", "kokoro-v1.0.fp16.onnx"):
            cand = self.kokoro_model_path.parent / better_name
            if cand.exists() and cand.stat().st_size > 150_000_000:
                self.kokoro_model_path = cand
                break
        self.kokoro_voices_path = (
            Path(kokoro_voices_path)
            if kokoro_voices_path
            else (PROJECT_ROOT / config.kokoro_voices).resolve()
        )
        self.output_device = output_device
        self._active_engine: Optional[str] = None
        self._loaded_piper_path: Optional[str] = None
        self._kokoro = None
        self._piper_voice = None
        self._donor_piper_cache: dict[str, object] = {}
        self._xtts_model = None
        self.last_fallback_reason: Optional[str] = None
        self.on_first_audio_cb: Optional[Any] = None
        self._lock = threading.Lock()
        self._stop_flag = threading.Event()

    def reset_engine(self) -> None:
        """Fuerza recargar el motor de voz tras cambiar de engine o archivo de modelo."""
        self._active_engine = None
        self._loaded_piper_path = None

    def _apply_fx_and_gain(
        self,
        arr_f32: np.ndarray,
        sr: int,
        voice_hint: str = "",
        *,
        rvc_native: bool = False,
    ) -> np.ndarray:
        """Aplica masterización acústica de personaje (si está activa) y volumen final a int16."""
        out = np.asarray(arr_f32, dtype=np.float32)
        if getattr(self.config, "character_fx", True):
            ckey = infer_active_character_key(voice_hint)
            if ckey:
                out = apply_character_mastering(out, sr, ckey, rvc_native=rvc_native)
        if getattr(self.config, "auto_level_loudness", True):
            try:
                from jarvis.voice.leveler import level_speech_f32

                target_db = float(getattr(self.config, "target_loudness_dbfs", -16.0))
                out = level_speech_f32(out, sr, target_dbfs=target_db)
            except Exception as exc:
                logger.debug("Nivelador RMS omitido: %s", exc)
        out = np.clip(out * float(self.config.volume), -1.0, 1.0)
        return (out * 32767.0).astype(np.int16)

    def _synthesize_spanish_donor_f32(
        self,
        cleaned_text: str,
        piper_candidates: tuple[str, ...],
        edge_voice: str,
        donor_gender: str,
    ) -> tuple[np.ndarray, int]:
        """Genera la prosodia base 100% en español latino antes de convertir el tracto vocal con RVC v2."""
        donor_mode = (getattr(self.config, "rvc_donor", "piper") or "piper").strip().lower()
        speed = max(0.65, min(1.55, float(self.config.kokoro_speed or 1.0)))

        # Opción opt-in: prosodia Edge Neural -> conversión local RVC v2 (cae automáticamente a Piper offline si no hay red)
        if donor_mode == "edge":
            try:
                import edge_tts

                rate_pct = int(round((speed - 1.0) * 100))
                rate_str = f"{rate_pct:+d}%"

                async def _gen(out_p: str) -> None:
                    await edge_tts.Communicate(cleaned_text, edge_voice, rate=rate_str).save(out_p)

                with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tf:
                    tmp_mp3 = tf.name
                try:
                    asyncio.run(asyncio.wait_for(_gen(tmp_mp3), timeout=5.0))
                    f32 = _decode_compressed_audio_to_pcm24k(tmp_mp3)
                    if f32.size > 400:
                        return f32, 24000
                finally:
                    Path(tmp_mp3).unlink(missing_ok=True)
            except Exception as exc:
                logger.debug("Donante Edge no disponible (%s); usando Piper es_MX 100%% offline.", exc)

        # Opción principal por defecto (100% offline, español nativo de máxima nitidez): Kokoro 24 kHz o Piper VITS es_MX
        for rel_model in piper_candidates:
            if rel_model.startswith("kokoro:"):
                k_voice = rel_model.split(":", 1)[1].strip() or ("ef_dora" if donor_gender == "female" else "em_alex")
                if self.kokoro_model_path.exists() and self.kokoro_voices_path.exists():
                    try:
                        if self._kokoro is None:
                            import espeakng_loader
                            from kokoro_onnx import EspeakConfig, Kokoro

                            espeak_cfg = EspeakConfig(
                                lib_path=str(espeakng_loader.get_library_path()),
                                data_path=_ensure_ascii_espeak_dir(espeakng_loader.get_data_path(), "kokoro-espeak-ng-data"),
                            )
                            self._kokoro = _attach_warm_espeak_cache(
                                Kokoro(
                                    str(self.kokoro_model_path),
                                    str(self.kokoro_voices_path),
                                    espeak_config=espeak_cfg,
                                )
                            )
                        samples, sr = self._kokoro.create(cleaned_text, voice=k_voice, speed=speed, lang="es")
                        return np.asarray(samples, dtype=np.float32), int(sr)
                    except Exception as exc:
                        logger.warning("Error sintetizando donante Kokoro %s: %s", k_voice, exc)
                continue

            p_path = (PROJECT_ROOT / rel_model).resolve()
            c_path = Path(f"{p_path}.json")
            if not p_path.exists():
                continue
            try:
                from piper_tts import PiperVoice, SynthesisConfig
                from piper_tts.voice import ESPEAK_DATA_DIR

                cache_key = str(p_path)
                p_voice = self._donor_piper_cache.get(cache_key)
                if p_voice is None:
                    if len(self._donor_piper_cache) >= 3:
                        self._donor_piper_cache.clear()
                    p_voice = PiperVoice.load(
                        str(p_path),
                        config_path=str(c_path if c_path.exists() else self.config_path),
                        espeak_data_dir=_ensure_ascii_espeak_dir(ESPEAK_DATA_DIR, "piper-espeak-ng-data"),
                    )
                    self._donor_piper_cache[cache_key] = p_voice

                syn_cfg = SynthesisConfig(length_scale=float(1.0 / speed), volume=1.0)
                chunks: list[np.ndarray] = []
                sr = int(p_voice.config.sample_rate)
                for ch in p_voice.synthesize(cleaned_text, syn_config=syn_cfg):
                    sr = int(ch.sample_rate)
                    chunks.append(np.frombuffer(ch.audio_int16_bytes, dtype=np.int16))
                if chunks:
                    return np.concatenate(chunks).astype(np.float32) / 32768.0, sr
            except Exception as exc:
                logger.warning("Error sintetizando donante Piper %s: %s", p_path.name, exc)

        # Respaldo offline adicional: Kokoro ONNX en español
        if self.kokoro_model_path.exists() and self.kokoro_voices_path.exists():
            if self._kokoro is None:
                import espeakng_loader
                from kokoro_onnx import EspeakConfig, Kokoro

                espeak_cfg = EspeakConfig(
                    lib_path=str(espeakng_loader.get_library_path()),
                    data_path=_ensure_ascii_espeak_dir(espeakng_loader.get_data_path(), "kokoro-espeak-ng-data"),
                )
                self._kokoro = _attach_warm_espeak_cache(
                    Kokoro(
                        str(self.kokoro_model_path),
                        str(self.kokoro_voices_path),
                        espeak_config=espeak_cfg,
                    )
                )
            fb_v = "ef_dora" if donor_gender == "female" else "em_alex"
            samples, sr = self._kokoro.create(cleaned_text, voice=fb_v, speed=speed, lang="es")
            return np.asarray(samples, dtype=np.float32), int(sr)

        return np.zeros(0, dtype=np.float32), 24000

    def _synthesize_rvc_pcm(self, cleaned_text: str, voice_key: str) -> tuple[np.ndarray, int]:
        """Sintetiza español latino nativo y lo convierte localmente al actor real con RVC v2 (40/48 kHz).
        Para Cortana (`char_cortana`), usa directamente el modelo Piper 19,669 ep guardado en `models/rvc/cortana/`.
        """
        vk_low = (voice_key or "").split(" — ", 1)[0].strip().lower()
        if vk_low in ("char_cortana", "rvc_cortana", "cortana", "joyeuse"):
            from jarvis.voice.rvc_engine import find_cortana_piper_model

            cp_path = find_cortana_piper_model()
            if cp_path is not None:
                from piper_tts import PiperVoice, SynthesisConfig
                from piper_tts.voice import ESPEAK_DATA_DIR

                c_path = Path(f"{cp_path}.json")
                cache_key = str(cp_path)
                p_voice = self._donor_piper_cache.get(cache_key)
                if p_voice is None:
                    if len(self._donor_piper_cache) >= 3:
                        self._donor_piper_cache.clear()
                    p_voice = PiperVoice.load(
                        str(cp_path),
                        config_path=str(c_path) if c_path.exists() else None,
                        espeak_data_dir=_ensure_ascii_espeak_dir(ESPEAK_DATA_DIR, "piper-espeak-ng-data"),
                    )
                    self._donor_piper_cache[cache_key] = p_voice
                speed = max(0.65, min(1.55, float(self.config.kokoro_speed or 1.02)))
                syn_cfg = SynthesisConfig(length_scale=float(1.0 / speed), volume=1.0)
                chunks: list[np.ndarray] = []
                sr = int(p_voice.config.sample_rate)
                for ch in p_voice.synthesize(cleaned_text, syn_config=syn_cfg):
                    sr = int(ch.sample_rate)
                    chunks.append(np.frombuffer(ch.audio_int16_bytes, dtype=np.int16))
                if chunks:
                    raw_f32 = np.concatenate(chunks).astype(np.float32) / 32768.0
                    pcm = self._apply_fx_and_gain(raw_f32, sr, "char_cortana", rvc_native=False)
                    return pcm, sr
                return np.zeros(0, dtype=np.int16), sr

        pth_path, idx_path, prof = resolve_rvc_voice_files(voice_key)
        if pth_path is None or prof is None or not pth_path.exists():
            raise FileNotFoundError(f"No se encontró el modelo RVC v2 para '{voice_key}'.")

        donor_f32, donor_sr = self._synthesize_spanish_donor_f32(
            cleaned_text,
            prof.donor_piper_models,
            prof.donor_edge_voice,
            prof.donor_gender,
        )
        if donor_f32.size == 0:
            return np.zeros(0, dtype=np.int16), 40000

        pitch_shift = int(prof.pitch_shift) + int(getattr(self.config, "rvc_pitch_shift", 0) or 0)
        raw_idx_rate = getattr(self.config, "rvc_index_rate", None)
        idx_rate = float(prof.index_rate if raw_idx_rate is None else raw_idx_rate)

        wav_rvc, rvc_sr = RVC_ENGINE.convert_waveform(
            donor_f32,
            donor_sr,
            pth_path=pth_path,
            index_path=idx_path,
            pitch_shift=pitch_shift,
            index_rate=idx_rate,
            protect=prof.protect,
            rms_mix_rate=prof.rms_mix_rate,
        )
        pcm = self._apply_fx_and_gain(wav_rvc, rvc_sr, prof.character_key, rvc_native=True)
        return pcm, int(rvc_sr)

    def load(self) -> None:
        desired = (self.config.engine or "kokoro").strip().lower()

        if desired in ("sapi", "edge", "elevenlabs", "openai_tts"):
            self._active_engine = desired
            return

        if desired == "rvc":
            rvc_key = (getattr(self.config, "rvc_voice", "") or self.config.kokoro_voice or "char_jarvis").strip()
            if is_character_rvc_ready(rvc_key):
                self._active_engine = "rvc"
                return
            try:
                from jarvis.voice.rvc_engine import explain_rvc_missing

                detail = ", ".join(explain_rvc_missing(rvc_key)) or "requisitos incompletos"
            except Exception:
                detail = "revisa PyTorch/ONNX y models/rvc/"
            self.last_fallback_reason = (
                f"⚠ Modelo RVC '{rvc_key}' no está listo localmente (falta: {detail}); "
                "usando voz de respaldo Kokoro/Piper."
            )
            logger.warning("%s", self.last_fallback_reason)
            desired = "kokoro"

        if desired == "clone":
            if not is_xtts_installed():
                raise RuntimeError(
                    "Coqui XTTS-v2 requiere PyTorch + Torchaudio. Si usas un portátil CPU, usa la pestaña "
                    "'⚡ Clonar en Kokoro ONNX (1 seg · Sin PyTorch)' dentro de '🎙 Clonar / Importar mi voz...'."
                )
            ref_raw = (self.config.clone_ref_wav or "").strip()
            ref_path = (PROJECT_ROOT / ref_raw).resolve() if ref_raw and not Path(ref_raw).is_absolute() else Path(ref_raw)
            if not ref_raw or not ref_path.exists():
                avail = list_cloned_voices()
                if avail:
                    self.config.clone_ref_wav = avail[0]
                    ref_path = (PROJECT_ROOT / avail[0]).resolve()
                else:
                    raise FileNotFoundError(
                        "No hay ninguna muestra de voz guardada en models/voices_custom/. "
                        "Graba o importa un clip WAV de 10–20 s desde '🎙 Clonar / Importar mi voz...'."
                    )
            if self._xtts_model is None:
                from TTS.api import TTS as CoquiTTS  # type: ignore

                logger.info("Cargando modelo local de clonación XTTS-v2...")
                device = "cpu"
                try:
                    import torch  # type: ignore

                    if torch.cuda.is_available():
                        device = "cuda"
                except Exception:
                    pass
                self._xtts_model = CoquiTTS("tts_models/multilingual/multi-dataset/xtts_v2").to(device)
            self._active_engine = "clone"
            return

        if desired == "piper":
            p_path = (PROJECT_ROOT / self.config.voice_model).resolve() if not Path(self.config.voice_model).is_absolute() else Path(self.config.voice_model)
            c_path = Path(f"{p_path}.json")
            if self._active_engine == "piper" and self._piper_voice is not None and self._loaded_piper_path == str(p_path):
                return
            if not p_path.exists():
                raise FileNotFoundError(
                    f"No se encontró la voz Piper en {p_path}. Instálala desde el Gestor de Voces (1 clic)."
                )
            from piper_tts import PiperVoice
            from piper_tts.voice import ESPEAK_DATA_DIR

            logger.info("Cargando voz Piper TTS local: %s", p_path.name)
            self._piper_voice = PiperVoice.load(
                str(p_path),
                config_path=str(c_path if c_path.exists() else self.config_path),
                espeak_data_dir=_ensure_ascii_espeak_dir(ESPEAK_DATA_DIR, "piper-espeak-ng-data"),
            )
            self._loaded_piper_path = str(p_path)
            self._active_engine = "piper"
            return

        if self._active_engine == "kokoro" and self._kokoro is not None:
            return

        if desired == "kokoro" and self.kokoro_model_path.exists() and self.kokoro_voices_path.exists():
            try:
                import espeakng_loader
                import onnxruntime as ort
                from kokoro_onnx import EspeakConfig, Kokoro

                logger.info(
                    "Cargando motor neural Kokoro ONNX (CPU puro, 0 MB VRAM): %s (voz=%s)",
                    self.kokoro_model_path.name,
                    self.config.kokoro_voice,
                )
                espeak_cfg = EspeakConfig(
                    lib_path=str(espeakng_loader.get_library_path()),
                    data_path=_ensure_ascii_espeak_dir(espeakng_loader.get_data_path(), "kokoro-espeak-ng-data"),
                )
                ort_sess = ort.InferenceSession(str(self.kokoro_model_path), providers=["CPUExecutionProvider"])
                if hasattr(Kokoro, "from_session"):
                    kokoro_inst = Kokoro.from_session(
                        ort_sess,
                        str(self.kokoro_voices_path),
                        espeak_config=espeak_cfg,
                    )
                else:
                    kokoro_inst = Kokoro(
                        str(self.kokoro_model_path),
                        str(self.kokoro_voices_path),
                        espeak_config=espeak_cfg,
                    )
                self._kokoro = _attach_warm_espeak_cache(kokoro_inst)
                self._active_engine = "kokoro"
                return
            except Exception as exc:
                logger.warning("No se pudo cargar Kokoro ONNX (%s); usando respaldo Piper TTS.", exc)

        if self.model_path.exists():
            from piper_tts import PiperVoice
            from piper_tts.voice import ESPEAK_DATA_DIR

            logger.info("Cargando voz Piper TTS de respaldo: %s", self.model_path.name)
            self._piper_voice = PiperVoice.load(
                str(self.model_path),
                config_path=str(self.config_path),
                espeak_data_dir=_ensure_ascii_espeak_dir(ESPEAK_DATA_DIR, "piper-espeak-ng-data"),
            )
            self._loaded_piper_path = str(self.model_path)
            self._active_engine = "piper"
            return

        logger.warning("Ni Kokoro ni Piper están disponibles; usando Windows SAPI5 integrado.")
        self._active_engine = "sapi"

    @property
    def engine_name(self) -> str:
        self.load()
        return self._active_engine or "unknown"

    def synthesize_pcm(self, text: str) -> tuple[np.ndarray, int]:
        """Sintetiza texto a PCM int16 + sample_rate sin reproducir (Kokoro/Piper)."""
        self.load()
        cleaned = clean_text_for_speech(text)
        if not cleaned:
            return np.zeros(0, dtype=np.int16), 24000

        if self._active_engine == "rvc":
            rvc_key = (getattr(self.config, "rvc_voice", "") or self.config.kokoro_voice or "char_jarvis").strip()
            try:
                return self._synthesize_rvc_pcm(cleaned, rvc_key)
            except Exception as exc:
                self.last_fallback_reason = f"⚠ RVC '{rvc_key}' falló ({type(exc).__name__}: {exc}); usando respaldo."
                logger.warning("Fallo en conversión RVC '%s' (%s); usando respaldo offline.", rvc_key, exc, exc_info=True)

        if self._active_engine == "kokoro" and self._kokoro is not None:
            resolved_voice = resolve_kokoro_voice(self.config.kokoro_voice)
            vk_l = str(self.config.kokoro_voice or "").lower()
            fallback_voice = (
                "ef_dora"
                if any(f in vk_l for f in ("edith", "viernes", "friday", "cortana", "joyeuse", "circ", "dora", "ef_", "af_", "bf_", "if_"))
                else "em_alex"
            )
            try:
                samples, sr = self._kokoro.create(
                    cleaned,
                    voice=resolved_voice,
                    speed=float(self.config.kokoro_speed),
                    lang="es",
                )
            except Exception as exc:
                logger.warning("Voz Kokoro '%s' no disponible (%s); usando respaldo '%s'.", self.config.kokoro_voice, exc, fallback_voice)
                samples, sr = self._kokoro.create(
                    cleaned,
                    voice=fallback_voice,
                    speed=float(self.config.kokoro_speed),
                    lang="es",
                )
            pcm = self._apply_fx_and_gain(np.asarray(samples, dtype=np.float32), int(sr), self.config.kokoro_voice)
            return pcm, int(sr)

        if self._active_engine == "piper" and self._piper_voice is not None:
            from piper_tts import SynthesisConfig

            syn_cfg = SynthesisConfig(
                length_scale=self.config.length_scale,
                volume=1.0,
            )
            chunks: list[np.ndarray] = []
            sample_rate = self._piper_voice.config.sample_rate
            for audio_chunk in self._piper_voice.synthesize(cleaned, syn_config=syn_cfg):
                sample_rate = audio_chunk.sample_rate
                pcm_chunk = np.frombuffer(audio_chunk.audio_int16_bytes, dtype=np.int16)
                chunks.append(pcm_chunk)
            if not chunks:
                return np.zeros(0, dtype=np.int16), sample_rate
            raw_f32 = np.concatenate(chunks).astype(np.float32) / 32768.0
            pcm = self._apply_fx_and_gain(raw_f32, int(sample_rate), self.config.voice_model)
            return pcm, int(sample_rate)

        return np.zeros(0, dtype=np.int16), 24000

    def synthesize_to_wav(self, text: str, wav_path: str | Path) -> Path:
        """Guarda la síntesis de voz en un archivo WAV."""
        pcm, sr = self.synthesize_pcm(text)
        out = Path(wav_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(out), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            wf.writeframes(pcm.tobytes())
        return out

    def _play_pcm24k(self, pcm: np.ndarray, sr: int = 24000) -> None:
        if not self._stop_flag.is_set() and pcm.size > 0:
            # 110 ms de cola silenciosa evitan que Windows corte la última letra ('s', 'r', 'n') al cerrar el stream
            tail_pad = np.zeros(int(sr * 0.11), dtype=np.int16)
            padded = np.concatenate([pcm, tail_pad]).astype(np.int16, copy=False)
            from jarvis.voice.audio import PLAYBACK_LOCK

            with PLAYBACK_LOCK:
                if self._stop_flag.is_set():
                    return
                AUDIO_BUS.schedule_playback_envelope(padded, sr, source="tts")
                cb_first = self.on_first_audio_cb
                if cb_first is not None:
                    try:
                        cb_first()
                    except Exception:
                        pass
                # Reproducción por bloques de ~55 ms en OutputStream propio:
                # 1) Permite cancelación en <55 ms sin jamás llamar sd.stop() desde otro hilo (evita crash ntdll 0xc0000005).
                # 2) Aplica fade-out suave de 12 ms al cancelar para evitar chasquidos/clics.
                block = max(256, int(sr * 0.055))
                n_total = padded.size
                try:
                    with sd.OutputStream(
                        samplerate=sr,
                        channels=1,
                        dtype="int16",
                        device=self.output_device,
                    ) as stream:
                        pos = 0
                        while pos < n_total:
                            if self._stop_flag.is_set():
                                fo = min(int(sr * 0.012), n_total - pos)
                                if fo > 16:
                                    ramp = np.linspace(1.0, 0.0, fo, dtype=np.float32)
                                    tail = (padded[pos : pos + fo].astype(np.float32) * ramp).astype(np.int16)
                                    stream.write(tail.reshape(-1, 1))
                                break
                            end = min(n_total, pos + block)
                            stream.write(padded[pos:end].reshape(-1, 1))
                            pos = end
                finally:
                    AUDIO_BUS.clear_playback()

    def _speak_sapi(self, text: str) -> None:
        import pythoncom
        import win32com.client

        pythoncom.CoInitialize()
        try:
            speaker = win32com.client.Dispatch("SAPI.SpVoice")
            speaker.Volume = max(0, min(100, int(self.config.volume * 85)))
            target = (self.config.sapi_voice or "").strip().lower()
            if target:
                voices = speaker.GetVoices()
                for i in range(voices.Count):
                    v = voices.Item(i)
                    if target in str(v.GetDescription()).lower():
                        speaker.Voice = v
                        break
            # SVSFlagsAsync = 1 (permite cancelación inmediata en barge-in / stop())
            speaker.Speak(text, 1)
            while not speaker.WaitUntilDone(80):
                if self._stop_flag.is_set():
                    speaker.Speak("", 2)  # SVSFPurgeBeforeSpeak
                    break
        finally:
            try:
                pythoncom.CoUninitialize()
            except Exception:
                pass

    def _speak_clone(self, text: str) -> None:
        if self._xtts_model is None:
            return
        ref_raw = (self.config.clone_ref_wav or "").strip()
        ref_path = (PROJECT_ROOT / ref_raw).resolve() if ref_raw and not Path(ref_raw).is_absolute() else Path(ref_raw)
        if not ref_path.exists():
            logger.error("No existe la muestra WAV de referencia: %s", ref_path)
            return
        wav = self._xtts_model.tts(
            text=text,
            speaker_wav=str(ref_path),
            language=self.config.clone_language or "es",
        )
        pcm = self._apply_fx_and_gain(np.asarray(wav, dtype=np.float32), 24000, ref_path.stem)
        self._play_pcm24k(pcm, 24000)

    def _speak_edge(self, text: str) -> None:
        import edge_tts

        voice_id = (self.config.edge_voice or "es-MX-JorgeNeural").strip()
        if " — " in voice_id:
            voice_id = voice_id.split(" — ", 1)[0].strip()

        rate_pct = int(round((float(self.config.kokoro_speed) - 1.0) * 100))
        rate_str = f"{rate_pct:+d}%"

        async def _gen(out_path: str) -> None:
            comm = edge_tts.Communicate(text, voice_id, rate=rate_str)
            await comm.save(out_path)

        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tf:
            tmp_mp3 = tf.name
        edge_timeout = 30.0
        try:
            edge_timeout = max(18.0, float(getattr(self.config, "online_timeout_sec", 30.0) or 30.0))
            _run_coro_sync(asyncio.wait_for(_gen(tmp_mp3), timeout=edge_timeout))
            f32 = _decode_compressed_audio_to_pcm24k(tmp_mp3)
            if f32.size > 0 and not self._stop_flag.is_set():
                self.last_fallback_reason = None
                pcm = self._apply_fx_and_gain(f32, 24000, voice_id)
                self._play_pcm24k(pcm, 24000)
        except Exception as exc:
            self.last_fallback_reason = f"Edge TTS falló o superó {edge_timeout:.0f}s ({type(exc).__name__}). Se usó la voz local de respaldo."
            logger.warning("Edge TTS falló (%s). Usando respaldo local offline (Kokoro/Piper/SAPI5)...", repr(exc))
            try:
                self._speak_offline_fallback(text)
            except Exception as exc2:
                logger.error("También falló el respaldo local TTS: %s", exc2)
        finally:
            try:
                Path(tmp_mp3).unlink(missing_ok=True)
            except Exception:
                pass

    def _speak_elevenlabs(self, text: str) -> None:
        """Síntesis opt-in con ElevenLabs Multilingual v2 (usa variable de entorno; cae a voz local si no hay clave o red)."""
        import httpx

        key_env = (getattr(self.config, "elevenlabs_api_key_env", "JARVIS_ELEVENLABS_API_KEY") or "JARVIS_ELEVENLABS_API_KEY").strip()
        api_key = os.environ.get(key_env, "").strip()
        voice_id = (getattr(self.config, "elevenlabs_voice_id", "") or "JBFqnCBsd6RMkjVDRZzb").strip()
        model_id = (getattr(self.config, "elevenlabs_model_id", "") or "eleven_multilingual_v2").strip()
        timeout_s = max(15.0, float(getattr(self.config, "online_timeout_sec", 30.0) or 30.0))
        if not api_key:
            self.last_fallback_reason = (
                f"ElevenLabs requiere la variable de entorno '{key_env}' (actualmente vacía). "
                f"Configúrala en PowerShell con: setx {key_env} \"TU_CLAVE\" y reinicia el asistente. "
                "Se usó la voz local de respaldo."
            )
            logger.warning("%s", self.last_fallback_reason)
            self._speak_offline_fallback(text)
            return

        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tf:
            tmp_mp3 = tf.name
        try:
            url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"
            resp = httpx.post(
                url,
                headers={"xi-api-key": api_key, "Content-Type": "application/json", "Accept": "audio/mpeg"},
                json={
                    "text": text,
                    "model_id": model_id,
                    "voice_settings": {"stability": 0.48, "similarity_boost": 0.82},
                },
                timeout=timeout_s,
            )
            resp.raise_for_status()
            Path(tmp_mp3).write_bytes(resp.content)
            f32 = _decode_compressed_audio_to_pcm24k(tmp_mp3)
            if f32.size > 0 and not self._stop_flag.is_set():
                self.last_fallback_reason = None
                pcm = self._apply_fx_and_gain(f32, 24000, voice_id)
                self._play_pcm24k(pcm, 24000)
        except Exception as exc:
            self.last_fallback_reason = f"ElevenLabs falló o superó {timeout_s:.0f}s ({exc}). Se usó la voz local de respaldo."
            logger.warning("ElevenLabs falló (%s); usando respaldo local.", exc)
            self._speak_offline_fallback(text)
        finally:
            try:
                Path(tmp_mp3).unlink(missing_ok=True)
            except Exception:
                pass

    def _speak_openai_tts(self, text: str) -> None:
        """Síntesis opt-in compatible con OpenAI /audio/speech (OpenAI, Fish Audio proxy, Kokoro-FastAPI o AllTalk local)."""
        import httpx
        from jarvis.core.engine import is_local_url

        base_url = (getattr(self.config, "openai_tts_base_url", "") or "https://api.openai.com/v1").strip().rstrip("/")
        model = (getattr(self.config, "openai_tts_model", "") or "gpt-4o-mini-tts").strip()
        voice = (getattr(self.config, "openai_tts_voice", "") or "onyx").strip()
        key_env = (getattr(self.config, "openai_tts_api_key_env", "") or "JARVIS_OPENAI_API_KEY").strip()
        api_key = os.environ.get(key_env, "").strip()
        timeout_s = max(15.0, float(getattr(self.config, "online_timeout_sec", 30.0) or 30.0))

        if not api_key and not is_local_url(base_url):
            self.last_fallback_reason = (
                f"openai_tts remoto ({base_url}) requiere la variable de entorno '{key_env}' (actualmente vacía). "
                f"Configúrala con: setx {key_env} \"TU_CLAVE\" y reinicia (o usa un servidor local como Kokoro-FastAPI en http://127.0.0.1:8880/v1). "
                "Se usó la voz local de respaldo."
            )
            logger.warning("%s", self.last_fallback_reason)
            self._speak_offline_fallback(text)
            return

        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tf:
            tmp_mp3 = tf.name
        try:
            resp = httpx.post(
                f"{base_url}/audio/speech",
                headers=headers,
                json={"model": model, "voice": voice, "input": text, "response_format": "mp3", "speed": float(self.config.kokoro_speed)},
                timeout=timeout_s,
            )
            resp.raise_for_status()
            Path(tmp_mp3).write_bytes(resp.content)
            f32 = _decode_compressed_audio_to_pcm24k(tmp_mp3)
            if f32.size > 0 and not self._stop_flag.is_set():
                self.last_fallback_reason = None
                pcm = self._apply_fx_and_gain(f32, 24000, voice)
                self._play_pcm24k(pcm, 24000)
        except Exception as exc:
            self.last_fallback_reason = f"openai_tts falló o superó {timeout_s:.0f}s ({exc}). Se usó la voz local de respaldo."
            logger.warning("OpenAI-TTS falló (%s); usando respaldo local.", exc)
            self._speak_offline_fallback(text)
        finally:
            try:
                Path(tmp_mp3).unlink(missing_ok=True)
            except Exception:
                pass

    def _speak_offline_fallback(self, text: str) -> None:
        """Respaldo inmediato sin internet cuando un motor online falla sin mutar config.engine."""
        prev_active = self._active_engine
        try:
            if self._kokoro is not None:
                self._active_engine = "kokoro"
            elif self._piper_voice is not None:
                self._active_engine = "piper"
            else:
                self._speak_sapi(text)
                return

            sentences = split_sentences(text)
            for idx, sentence in enumerate(sentences):
                if self._stop_flag.is_set():
                    break
                pcm, sr = self.synthesize_pcm(sentence)
                if pcm.size == 0 or self._stop_flag.is_set():
                    continue
                if idx == 0:
                    pcm = np.concatenate([np.zeros(int(sr * 0.09), dtype=np.int16), pcm])
                self._play_pcm24k(pcm, sr)
        finally:
            self._active_engine = prev_active

    def unload(self) -> None:
        """Libera motores TTS de RAM/VRAM (útil para Modo Juego / liberación total de VRAM)."""
        import gc

        self.stop()
        with self._lock:
            self._kokoro = None
            self._piper_voice = None
            self._donor_piper_cache.clear()
            self._xtts_model = None
            self._active_engine = None
            gc.collect()
            try:
                import torch

                if torch.cuda.is_available():
                    torch.cuda.empty_cache()
            except Exception:
                pass
        logger.info("Motores TTS descargados de RAM/VRAM.")

    def stop(self) -> None:
        """Detiene el audio limpiamente vía bandera atómica (cero llamadas cross-thread a sd.stop() que causan crash en ntdll/PortAudio)."""
        self._speak_gen = getattr(self, "_speak_gen", 0) + 1
        self._stop_flag.set()
        AUDIO_BUS.clear_playback()

    def speak(self, text: str) -> None:
        """Habla el texto usando el motor TTS configurado con cancelación instantánea."""
        cleaned = clean_text_for_speech(text)
        if not cleaned:
            return
        my_gen = getattr(self, "_speak_gen", 0)

        with self._lock:
            if getattr(self, "_speak_gen", 0) != my_gen:
                return
            self.load()
            self._stop_flag.clear()
            self.last_fallback_reason = None
            if self._active_engine == "sapi":
                self._speak_sapi(cleaned)
                return
            if self._active_engine == "edge":
                self._speak_edge(cleaned)
                return
            if self._active_engine == "elevenlabs":
                self._speak_elevenlabs(cleaned)
                return
            if self._active_engine == "openai_tts":
                self._speak_openai_tts(cleaned)
                return
            if self._active_engine == "clone":
                self._speak_clone(cleaned)
                return

            # En RVC v2 agrupamos frases cortas (<=220 chars) en UNA sola pasada continua para eliminar
            # pausas largas en puntos (.) cuando se ejecuta en CPU; clean_and_tighten_donor_16k limita cada pausa a ~0.16 s.
            if self._active_engine == "rvc":
                raw_sents = split_sentences(cleaned)
                grouped: list[str] = []
                buf = ""
                for s in raw_sents:
                    if not buf:
                        buf = s
                    elif len(buf) + 1 + len(s) <= 220:
                        buf = f"{buf} {s}"
                    else:
                        grouped.append(buf)
                        buf = s
                if buf:
                    grouped.append(buf)
                sentences = grouped
            else:
                sentences = split_sentences(cleaned)
            if len(sentences) <= 1:
                for idx, sentence in enumerate(sentences):
                    if self._stop_flag.is_set():
                        break
                    pcm, sr = self.synthesize_pcm(sentence)
                    if pcm.size == 0 or self._stop_flag.is_set():
                        continue
                    if idx == 0:
                        pcm = np.concatenate([np.zeros(int(sr * 0.09), dtype=np.int16), pcm])
                    try:
                        self._play_pcm24k(pcm, sr)
                    except Exception as exc:
                        logger.error("Error reproduciendo voz TTS: %s", exc)
                        break
                return

            # Pipeline 1-ahead con cancelación no bloqueante en barge-in
            pool = ThreadPoolExecutor(max_workers=1)
            try:
                next_fut: Optional[Future[tuple[np.ndarray, int]]] = pool.submit(self.synthesize_pcm, sentences[0])
                for idx in range(len(sentences)):
                    if self._stop_flag.is_set() or next_fut is None:
                        break
                    pcm, sr = next_fut.result()
                    if idx + 1 < len(sentences) and not self._stop_flag.is_set():
                        next_fut = pool.submit(self.synthesize_pcm, sentences[idx + 1])
                    else:
                        next_fut = None
                    if pcm.size == 0 or self._stop_flag.is_set():
                        continue
                    if idx == 0:
                        pcm = np.concatenate([np.zeros(int(sr * 0.09), dtype=np.int16), pcm])
                    try:
                        self._play_pcm24k(pcm, sr)
                    except Exception as exc:
                        logger.error("Error reproduciendo voz TTS: %s", exc)
                        break
            finally:
                pool.shutdown(wait=not self._stop_flag.is_set(), cancel_futures=True)
