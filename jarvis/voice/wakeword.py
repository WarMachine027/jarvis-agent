"""Detector local 24/7 de palabra de activación ('Jarvis' / 'Hey Jarvis') con bajo consumo de CPU.

Combina:
1. openWakeWord ONNX (`hey_jarvis`) corriendo en frames de 80 ms (<2% CPU en reposo).
2. Modo híbrido opcional con VAD por energía adaptativa + verificación rápida local con Whisper
   solo cuando hay voz real, para soportar 'Jarvis' solo o en una frase continua en español
   (ej. 'Jarvis, pon música en Spotify') sin falsos positivos ni consumo en silencio.
"""

from __future__ import annotations

import difflib
import logging
import queue
import re
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import numpy as np
import sounddevice as sd

from jarvis.config import PROJECT_ROOT, VoiceConfig, load_config
from jarvis.core.state import AgentState, StateManager
from jarvis.voice.audio import compute_rms
from jarvis.voice.denoise import denoise_speech_pcm16, select_loudest_window_pcm16
from jarvis.voice.speaker_verify import get_effective_voice_threshold_info, verify_speaker
from jarvis.voice.stt import LocalSTT
from jarvis.voice.wake_templates import get_learned_wake_aliases, match_wake_template

logger = logging.getLogger(__name__)


@dataclass
class WakeEvent:
    triggered: bool
    inline_command: str = ""
    source: str = ""  # "openwakeword" | "hybrid_stt" | "manual"
    confidence: float = 0.0


def _normalize_text(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower().strip())
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return re.sub(r"[^\w\s]", " ", text).strip()


# Variantes fonéticas reales que Whisper produce en español para los 5 personajes en clips cortos (~1 s)
CHARACTER_PHONETIC_ALIASES: dict[str, tuple[str, ...]] = {
    "ultron": ("ultron", "ultran", "ultrano", "ultranes", "ultrone", "ultramus", "ultramo", "utron", "oltron", "el tron", "un tron", "hey ultron", "oye ultron"),
    "jarvis": ("jarvis", "yarvis", "harvis", "charvis", "garvis", "darvis", "hey jarvis", "oye jarvis"),
    "viernes": ("viernes", "biernes", "friday", "fraidey", "fraiday", "superviernes", "hey viernes", "oye viernes"),
    "friday": ("friday", "viernes", "fraidey", "fraiday", "hey friday", "oye viernes"),
    "cortana": ("cortana", "cartana", "hortana", "cortan", "joyeuse", "yoyes", "joyes", "el arma", "hey cortana", "oye cortana"),
    "joyeuse": ("joyeuse", "yoyes", "joyes", "cortana", "el arma"),
    "el arma": ("el arma", "cortana", "joyeuse"),
    "circ": ("circ", "sirc", "cirk", "zirc", "silk", "hey circ", "oye circ"),
    "edith": ("edith", "e d i t h", "edif", "edit", "edid", "edis", "hey edith", "oye edith"),
}


def expand_character_keywords(keywords: list[str], assistant_name: str = "", active_voice_key: str = "") -> list[str]:
    """Combina TODAS las wake words del usuario + nombre actual del asistente + variantes fonéticas aplicables."""
    out: list[str] = []
    seen: set[str] = set()

    def _add(w: str) -> None:
        nw = _normalize_text(w)
        if nw and nw not in seen:
            seen.add(nw)
            out.append(nw)

    for k in keywords or []:
        _add(k)
    if assistant_name:
        nm = _normalize_text(assistant_name)
        _add(nm)
        _add(f"oye {nm}")
        _add(f"hey {nm}")

    # Añadir variantes fonéticas SOLO si el nombre del asistente o alguna keyword coincide por palabra completa
    # (evita que 'circuito' dispare los alias de 'circ').
    vk = ""
    if active_voice_key and "/" not in active_voice_key and "\\" not in active_voice_key and ".onnx" not in active_voice_key.lower():
        vk = _normalize_text(active_voice_key).replace("char_", "")
    seeds = set(seen) | ({vk} if vk and not assistant_name else set())
    for char_key, aliases in CHARACTER_PHONETIC_ALIASES.items():
        pat = re.compile(rf"\b{re.escape(char_key)}\b")
        if any(pat.search(s) for s in seeds):
            for al in aliases:
                _add(al)
    return out


_WAKE_ALLOWED_PREFIXES = frozenset(
    {"oye", "hey", "ey", "eh", "hola", "ok", "okay", "bueno", "disculpa", "perdona", "por", "favor", "oiga", "eyy", "ay", "poie"}
)
_WAKE_FUZZY_BLOCKLIST = frozenset(
    {
        "otro", "otra", "otros", "otras", "entre", "sobre", "hasta", "ahora", "antes", "cuatro",
        "dentro", "centro", "pronto", "cuanto", "cierto", "cierta", "ciertos", "ciertas", "corto",
        "corta", "cortada", "cortado", "cortando", "cortina", "carta", "parte", "tarde", "nuestro",
        "vuestro", "video", "videos", "vienes", "viene", "vienen", "vernos", "cercana", "cercano",
        "editar", "edito", "circo", "circuito", "circuitos",
    }
)


def _slice_after_word_index(original: str, words_consumed: int) -> str:
    """Devuelve el resto del texto ORIGINAL (preservando acentos, decimales y puntuación) tras `words_consumed` palabras."""
    tokens = list(re.finditer(r"[^\s,;:.!?¡¿\"'()]+", original or ""))
    if words_consumed <= 0:
        return (original or "").strip()
    if words_consumed >= len(tokens):
        return ""
    # Si el token anterior era un número decimal partido o puntuación, avanzar al inicio del siguiente token real
    start = tokens[words_consumed].start()
    return (original[start:] if start < len(original) else "").strip()


def extract_wake_command(transcript: str, keywords: list[str]) -> Optional[str]:
    """Si la transcripción contiene la palabra de activación al inicio, devuelve el comando posterior preservando acentos/puntuación."""
    raw = (transcript or "").strip()
    norm = _normalize_text(raw)
    if not norm:
        return None

    # 1. Coincidencia exacta por palabra/frase SOLO al inicio (prefijos válidos de llamada, máximo 2 palabras)
    sorted_kw = sorted({_normalize_text(k) for k in keywords if k.strip()}, key=len, reverse=True)
    for kw in sorted_kw:
        m = re.search(rf"\b{re.escape(kw)}\b", norm)
        if m:
            prefix_words = norm[: m.start()].strip().split()
            if len(prefix_words) == 0 or (
                len(prefix_words) <= 2 and all(pw in _WAKE_ALLOWED_PREFIXES for pw in prefix_words)
            ):
                # Contar cuántas palabras normalizadas fueron consumidas para cortar sobre el texto original
                consumed = len(prefix_words) + len(kw.split())
                tail = _slice_after_word_index(raw, consumed)
                if not tail and norm[m.end() :].strip():
                    return norm[m.end() :].strip()
                return tail

    # 2. Coincidencia difusa estricta (solo palabras >=5 letras y ratio >= 0.85, bloqueando palabras comunes de TV)
    words = norm.split()
    single_kws = [k for k in sorted_kw if " " not in k and len(k) >= 5]
    for idx, w in enumerate(words[:3]):
        if len(w) < 5 or w in _WAKE_FUZZY_BLOCKLIST:
            continue
        prefix_words = words[:idx]
        if prefix_words and not all(pw in _WAKE_ALLOWED_PREFIXES for pw in prefix_words):
            continue
        for kw in single_kws:
            if difflib.SequenceMatcher(None, w, kw).ratio() >= 0.85:
                tail = _slice_after_word_index(raw, idx + 1)
                if not tail and idx + 1 < len(words):
                    return " ".join(words[idx + 1 :]).strip()
                return tail
    return None


class WakeWordDetector:
    """Escucha continua ligera en segundo plano esperando 'Jarvis'."""

    FRAME_SAMPLES = 1280  # 80 ms a 16 kHz (estándar openWakeWord)

    def __init__(
        self,
        voice_config: VoiceConfig,
        stt: LocalSTT,
        state: StateManager,
        oww_model_dir: Optional[Path] = None,
    ) -> None:
        self.voice_config = voice_config
        self.cfg = voice_config.wake_word
        self.stt = stt
        self.state = state
        self.oww_model_dir = oww_model_dir
        self.config_path: Path = PROJECT_ROOT / "config.yaml"
        self._last_cfg_mtime: float = self.config_path.stat().st_mtime if self.config_path.exists() else 0.0
        self.assistant_name: str = getattr(stt, "assistant_name", "Jarvis") or "Jarvis"
        self._oww_model = None
        self._oww_key: str = "hey_jarvis"
        self._noise_floor: float = float(self.cfg.min_rms_threshold) * 0.5
        self._silero_model = None
        self._silero_checked = False

    def _has_speech_silero(self, clip_int16: np.ndarray) -> bool:
        """Pre-filtro ultrarrápido de voz humana (~2 ms) usando Silero VAD v6 incluido en faster-whisper."""
        if clip_int16.size < int(self.voice_config.sample_rate * 0.30):
            return False
        if not self._silero_checked:
            self._silero_checked = True
            try:
                from faster_whisper.vad import get_vad_model
                self._silero_model = get_vad_model()
                logger.info("Pre-filtro Silero VAD cargado para reducir falsos disparos de wake word.")
            except Exception as exc:
                logger.debug("Silero VAD no disponible para pre-filtro wake: %s", exc)
                self._silero_model = None
        if self._silero_model is None:
            # Respaldo acústico ligero: verificar que haya energía vocal real (250–3400 Hz) sobre ruido plano
            sig = clip_int16.astype(np.float32) / 32768.0
            spec = np.abs(np.fft.rfft(sig)) ** 2
            freqs = np.fft.rfftfreq(sig.size, 1.0 / float(self.voice_config.sample_rate))
            total = float(np.sum(spec)) + 1e-9
            band = float(np.sum(spec[(freqs >= 200) & (freqs <= 3500)]))
            return (band / total) >= 0.45
        try:
            audio_f32 = clip_int16.astype(np.float32) / 32768.0
            cur_sr = int(self.voice_config.sample_rate or 16000)
            if cur_sr != 16000 and audio_f32.size > 0:
                from math import gcd
                from scipy.signal import resample_poly

                g = gcd(16000, cur_sr)
                audio_f32 = resample_poly(audio_f32, 16000 // g, cur_sr // g).astype(np.float32)
            # Pad to multiple of 512 samples as Silero expects
            rem = audio_f32.size % 512
            if rem:
                audio_f32 = np.pad(audio_f32, (0, 512 - rem))
            probs = self._silero_model(audio_f32)
            if probs is None or len(probs) == 0:
                return True
            arr_p = np.asarray(probs).ravel()
            max_p = float(np.max(arr_p))
            mean_top = float(np.mean(np.sort(arr_p)[-min(5, arr_p.size):]))
            voiced_wins = int(np.sum(arr_p >= 0.42))
            return max_p >= 0.52 and mean_top >= 0.35 and voiced_wins >= 5
        except Exception as exc:
            logger.debug("Error en Silero VAD: %s", exc)
            return True

    def _poll_live_config_in_wake(self) -> None:
        """Recarga config.yaml dentro del bucle de espera para que cambiar de personaje en Studio funcione al instante."""
        try:
            if not self.config_path.exists():
                return
            mt = self.config_path.stat().st_mtime
            if mt <= self._last_cfg_mtime:
                return
            self._last_cfg_mtime = mt
            old_sig = (self.assistant_name, tuple(self.cfg.keywords or ()), getattr(self.voice_config.tts, "engine", ""))
            fresh = load_config(self.config_path)
            self.voice_config = fresh.voice
            self.cfg = fresh.voice.wake_word
            self.assistant_name = (fresh.identity.name or "Jarvis").strip()
            self.stt.assistant_name = self.assistant_name
            new_sig = (self.assistant_name, tuple(self.cfg.keywords or ()), getattr(fresh.voice.tts, "engine", ""))
            if new_sig != old_sig:
                if not self.state.is_paused and self.state.state == AgentState.LISTENING:
                    self.state.set_state(AgentState.LISTENING, f"Esperando '{self.assistant_name}'...")
                logger.info(
                    "WakeWordDetector sincronizado en vivo: personaje='%s', keywords=%s, motor=%s",
                    self.assistant_name,
                    self.cfg.keywords,
                    fresh.voice.tts.engine,
                )
        except Exception as exc:
            logger.debug("No se pudo recargar config en WakeWordDetector: %s", exc)

    def load(self) -> None:
        """Carga el modelo ONNX de openWakeWord (`hey_jarvis`) localmente."""
        if self._oww_model is not None:
            return
        try:
            from openwakeword.model import Model

            model_paths: list[str] = []
            if self.oww_model_dir and self.oww_model_dir.exists():
                candidates = list(self.oww_model_dir.glob("*jarvis*.onnx"))
                if candidates:
                    model_paths = [str(candidates[0])]

            kwargs: dict = {"inference_framework": "onnx"}
            if model_paths:
                kwargs["wakeword_models"] = model_paths
            else:
                kwargs["wakeword_models"] = ["hey_jarvis"]

            # Si tenemos modelos base locales en oww_model_dir, usarlos
            if self.oww_model_dir and (self.oww_model_dir / "melspectrogram.onnx").exists():
                kwargs["melspec_model_path"] = str(self.oww_model_dir / "melspectrogram.onnx")
            if self.oww_model_dir and (self.oww_model_dir / "embedding_model.onnx").exists():
                kwargs["embedding_model_path"] = str(self.oww_model_dir / "embedding_model.onnx")

            import onnxruntime as ort
            import threading as _th

            _patch_lock = getattr(WakeWordDetector, "_ort_patch_lock", None)
            if _patch_lock is None:
                _patch_lock = _th.Lock()
                WakeWordDetector._ort_patch_lock = _patch_lock  # type: ignore[attr-defined]

            with _patch_lock:
                _orig_sess_init = ort.InferenceSession.__init__

                def _single_thread_sess_init(sess_self, path_or_bytes, sess_options=None, providers=None, **kw):
                    if sess_options is None:
                        sess_options = ort.SessionOptions()
                    sess_options.intra_op_num_threads = 1
                    sess_options.inter_op_num_threads = 1
                    return _orig_sess_init(
                        sess_self,
                        path_or_bytes,
                        sess_options=sess_options,
                        providers=["CPUExecutionProvider"],
                        **kw,
                    )

                ort.InferenceSession.__init__ = _single_thread_sess_init  # type: ignore[method-assign]
                try:
                    self._oww_model = Model(**kwargs)
                finally:
                    ort.InferenceSession.__init__ = _orig_sess_init  # type: ignore[method-assign]
            keys = list(self._oww_model.models.keys())
            if keys:
                self._oww_key = keys[0]
            logger.info("openWakeWord ONNX cargado correctamente (modelo: %s)", self._oww_key)
        except Exception as exc:
            logger.warning("No se pudo cargar openWakeWord (%s); usando modo VAD + STT local.", exc)
            self._oww_model = None

    def reset_buffer(self) -> None:
        if self._oww_model is not None:
            try:
                self._oww_model.reset()
            except Exception:
                pass

    def score_audio_clip(self, audio_int16: np.ndarray) -> float:
        """Evalúa un clip de audio int16 (16 kHz) con openWakeWord y devuelve el score máximo."""
        self.load()
        if self._oww_model is None:
            return 0.0
        self.reset_buffer()
        max_score = 0.0
        n = len(audio_int16)
        for i in range(0, n - self.FRAME_SAMPLES + 1, self.FRAME_SAMPLES):
            chunk = audio_int16[i : i + self.FRAME_SAMPLES]
            preds = self._oww_model.predict(chunk)
            score = float(preds.get(self._oww_key, 0.0))
            if score > max_score:
                max_score = score
        self.reset_buffer()
        return max_score

    @property
    def current_rms_threshold(self) -> float:
        return max(float(self.cfg.min_rms_threshold), self._noise_floor * self.cfg.energy_multiplier)

    def wait_for_wake(self) -> WakeEvent:
        """Bloquea con muy bajo consumo de CPU hasta detectar 'Jarvis', activación manual o parada."""
        self.load()
        self.reset_buffer()

        audio_q: queue.Queue[np.ndarray] = queue.Queue(maxsize=64)

        def _callback(indata, frames, time_info, status):
            if status:
                logger.debug("Wake stream status: %s", status)
            try:
                audio_q.put_nowait(indata[:, 0].copy())
            except queue.Full:
                pass

        # Buffers para detección híbrida de "Jarvis" en español y ahorro de batería en silencio
        in_speech = False
        speech_frames: list[np.ndarray] = []
        pre_roll: list[np.ndarray] = []
        oww_ring: list[np.ndarray] = []
        silence_frames = 0
        oww_idle_frames = 0
        oww_sleeping = False
        # 0.48s de silencio tras una frase corta para verificar si dijo el nombre (antes 720ms)
        hybrid_silence_needed = 6  # 6 * 80 ms = 480 ms
        max_hybrid_frames = 70     # 5.6 s máximo para frase one-shot ("Jarvis, abre Spotify")

        def _passes_wake_voice_id(clip_pcm: np.ndarray, src: str) -> tuple[bool, np.ndarray]:
            """Verifica Voice ID aplicando filtrado espectral anti-ruido y búsqueda en sub-ventanas si el clip es largo."""
            sr_loc = int(self.voice_config.sample_rate)
            clean_clip = denoise_speech_pcm16(clip_pcm, sample_rate=sr_loc)
            sp_cfg = getattr(self.voice_config, "speaker_id", None)
            if not sp_cfg or not sp_cfg.enabled:
                return True, clean_clip
            margin = float(getattr(sp_cfg, "short_margin", 0.08))
            use_cal = bool(getattr(sp_cfg, "auto_threshold", True))
            vid_backend, eff_show = get_effective_voice_threshold_info(
                sp_cfg.threshold,
                short_utterance=True,
                short_margin=margin,
                use_calibrated=use_cal,
            )

            # 1) Probar clip filtrado completo
            ok_spk, sim = verify_speaker(
                clean_clip,
                sample_rate=sr_loc,
                threshold=sp_cfg.threshold,
                short_utterance=True,
                short_margin=margin,
                use_calibrated=use_cal,
            )
            best_sim = sim
            best_clip = clean_clip
            win_tag = ""

            # 2) Si hubo mucho ruido antes/después (clip >= 1.8 s), buscar la sub-ventana donde realmente habló el dueño
            if not ok_spk and clean_clip.size >= int(sr_loc * 1.8):
                win_len = int(sr_loc * 1.6)
                cands = [
                    ("cola", clean_clip[-win_len:]),
                    ("pico", select_loudest_window_pcm16(clean_clip, sample_rate=sr_loc, window_sec=1.6)),
                ]
                for tag_w, sub in cands:
                    ok_sub, sim_sub = verify_speaker(
                        sub,
                        sample_rate=sr_loc,
                        threshold=sp_cfg.threshold,
                        short_utterance=True,
                        short_margin=margin,
                        use_calibrated=use_cal,
                    )
                    if sim_sub > best_sim:
                        best_sim = sim_sub
                        best_clip = sub
                        win_tag = f", ventana={tag_w}"
                    if ok_sub:
                        ok_spk = True
                        break

            if not ok_spk:
                logger.info(
                    "Wake word ignorada por Voice ID [%s] (source=%s%s, similitud=%.3f < %.2f efectivo)",
                    vid_backend, src, win_tag, best_sim, eff_show,
                )
                return False, clean_clip
            logger.info(
                "Wake word aceptada por Voice ID [%s] (source=%s%s, similitud=%.3f >= %.2f efectivo)",
                vid_backend, src, win_tag, best_sim, eff_show,
            )
            return True, best_clip

        last_cfg_poll = time.monotonic()
        cached_kw_sig = None
        effective_kws: list[str] = []
        jarvis_kw_active = True

        # Bucle exterior para cerrar el micrófono por completo mientras está pausado (apaga LED/Bluetooth HFP)
        # y reabrir automáticamente si cambia el dispositivo de entrada o la frecuencia de muestreo.
        while not self.state.should_stop:
            if self.state.consume_manual_trigger():
                return WakeEvent(triggered=True, inline_command="", source="manual", confidence=1.0)
            if self.state.is_paused:
                if in_speech or speech_frames or oww_ring:
                    in_speech = False
                    speech_frames.clear()
                    pre_roll.clear()
                    oww_ring.clear()
                    silence_frames = 0
                    self.reset_buffer()
                self._poll_live_config_in_wake()
                time.sleep(0.20)
                continue

            cur_dev = self.voice_config.input_device
            cur_sr = int(self.voice_config.sample_rate)

            with sd.InputStream(
                samplerate=cur_sr,
                channels=1,
                dtype="int16",
                blocksize=self.FRAME_SAMPLES,
                device=cur_dev,
                callback=_callback,
            ):
                while not self.state.should_stop:
                    now_m = time.monotonic()
                    if (now_m - last_cfg_poll) >= 1.2:
                        last_cfg_poll = now_m
                        self._poll_live_config_in_wake()
                        if self.voice_config.input_device != cur_dev or int(self.voice_config.sample_rate) != cur_sr:
                            logger.info("Dispositivo de entrada o sample_rate cambiado; reabriendo micrófono...")
                            break

                    if self.state.consume_manual_trigger():
                        return WakeEvent(triggered=True, inline_command="", source="manual", confidence=1.0)

                    if self.state.is_paused:
                        # Salir del `with sd.InputStream` para liberar el micrófono por completo
                        in_speech = False
                        speech_frames.clear()
                        pre_roll.clear()
                        oww_ring.clear()
                        silence_frames = 0
                        self.reset_buffer()
                        while not audio_q.empty():
                            try:
                                audio_q.get_nowait()
                            except queue.Empty:
                                break
                        break

                    try:
                        frame = audio_q.get(timeout=0.15)
                    except queue.Empty:
                        continue

                    rms = compute_rms(frame)
                    thresh = self.current_rms_threshold
                    oww_ring.append(frame)
                    if len(oww_ring) > 16:  # ~1.28 s recientes para Voice ID sin arrastrar TV previa
                        oww_ring.pop(0)

                    # Cachear expansión de keywords para evitar trabajo redundante 12.5x/s
                    tts_eng = (self.voice_config.tts.engine or "").strip().lower()
                    if tts_eng == "rvc":
                        active_vkey = getattr(self.voice_config.tts, "rvc_voice", "")
                    elif tts_eng == "kokoro":
                        active_vkey = self.voice_config.tts.kokoro_voice
                    else:
                        active_vkey = ""
                    learned_aliases = tuple(
                        get_learned_wake_aliases(self.assistant_name, allowed_keywords=list(self.cfg.keywords or ()))
                    )
                    kw_sig = (tuple(self.cfg.keywords or ()), self.assistant_name, active_vkey, learned_aliases)
                    if kw_sig != cached_kw_sig:
                        cached_kw_sig = kw_sig
                        base_kws = expand_character_keywords(self.cfg.keywords, self.assistant_name, active_vkey)
                        for al in learned_aliases:
                            if al not in base_kws:
                                base_kws.append(al)
                        effective_kws = base_kws
                        jarvis_kw_active = any("jarvis" in k for k in effective_kws)

                    if self._oww_model is not None and jarvis_kw_active:
                        oww_gate = thresh * 0.50
                        if rms < oww_gate and not in_speech:
                            oww_idle_frames += 1
                            if oww_idle_frames > 12:
                                if not oww_sleeping:
                                    self.reset_buffer()
                                oww_sleeping = True
                        else:
                            if oww_sleeping:
                                for pf in pre_roll:
                                    self._oww_model.predict(pf)
                                oww_sleeping = False
                            oww_idle_frames = 0

                        if not oww_sleeping:
                            preds = self._oww_model.predict(frame)
                            score = float(preds.get(self._oww_key, 0.0))
                            if score >= self.cfg.oww_threshold:
                                if oww_ring:
                                    oww_ok, _ = _passes_wake_voice_id(np.concatenate(oww_ring), "openwakeword")
                                    if not oww_ok:
                                        self.reset_buffer()
                                        oww_ring.clear()
                                        continue
                                logger.info("Wake word detectada por openWakeWord (score=%.3f)", score)
                                self.reset_buffer()
                                return WakeEvent(
                                    triggered=True,
                                    inline_command="",
                                    source="openwakeword",
                                    confidence=score,
                                )

                    if not in_speech:
                        if rms < thresh:
                            self._noise_floor = 0.97 * self._noise_floor + 0.03 * rms

                        pre_roll.append(frame)
                        if len(pre_roll) > 4:
                            pre_roll.pop(0)

                        if self.cfg.mode == "hybrid" and rms >= thresh:
                            in_speech = True
                            speech_frames = list(pre_roll)
                            silence_frames = 0
                    else:
                        speech_frames.append(frame)
                        if rms < thresh * 0.85:
                            silence_frames += 1
                        else:
                            silence_frames = 0

                        if silence_frames >= hybrid_silence_needed or len(speech_frames) >= max_hybrid_frames:
                            if self.state.is_paused:
                                in_speech = False
                                speech_frames = []
                                silence_frames = 0
                                continue
                            if len(speech_frames) >= 5:
                                clip = np.concatenate(speech_frames)
                                # 0) Pre-filtro Silero VAD: descarta clicks/ruido continuo y adapta suavemente piso de ruido hacia arriba
                                if not self._has_speech_silero(clip):
                                    med_rms = float(np.median([compute_rms(fr) for fr in speech_frames[-10:]]))
                                    cap_nf = float(self.cfg.min_rms_threshold) * 1.4
                                    self._noise_floor = min(cap_nf, 0.85 * self._noise_floor + 0.15 * med_rms)
                                    logger.debug("Segmento descartado por pre-filtro Silero VAD (noise_floor=%.1f).", self._noise_floor)
                                    self.reset_buffer()
                                    in_speech = False
                                    speech_frames = []
                                    silence_frames = 0
                                    continue
                                vid_ok, focused_clip = _passes_wake_voice_id(clip, "hybrid_pre")
                                if not vid_ok:
                                    self.reset_buffer()
                                    in_speech = False
                                    speech_frames = []
                                    silence_frames = 0
                                    continue
                                sr = int(self.voice_config.sample_rate)
                                clip_sec = len(focused_clip) / float(sr)
                                eval_clip = focused_clip[: int(sr * 2.0)] if clip_sec > 2.6 else focused_clip
                                logger.info(
                                    "Analizando audio (%.2f s%s) con Whisper (%s) para wake word...",
                                    len(eval_clip) / float(sr),
                                    f" de {clip_sec:.2f} s" if len(eval_clip) < len(clip) else "",
                                    self.stt.wake_model_label,
                                )
                                t_wake = time.monotonic()
                                # NO pasar hotwords en wake word: CTranslate2 fuerza alucinaciones literales
                                # (ej. 'ultron, ultron') sobre ruido ambiente; usamos DTW + alias fonéticos.
                                transcript = self.stt.transcribe_wake_pcm(
                                    eval_clip,
                                    sample_rate=sr,
                                    initial_prompt=None,
                                    hotwords="",
                                )
                                cmd = extract_wake_command(transcript, effective_kws)
                                matched_source = "hybrid_stt"
                                matched_conf = 0.9
                                if cmd is not None and len(eval_clip) < len(clip):
                                    # Transcribir el clip completo con el modelo principal (sin tope de 24 tokens)
                                    full_transcript = self.stt.transcribe_pcm(clip, sample_rate=sr, fast=True, initial_prompt=None)
                                    full_cmd = extract_wake_command(full_transcript, effective_kws)
                                    if full_cmd is not None:
                                        transcript = full_transcript
                                        cmd = full_cmd
                                elif cmd is None and getattr(self.cfg, "use_acoustic_templates", True):
                                    # Respaldo por plantilla acústica DTW personal (cuando Whisper falla la palabra pero tu pronunciación coincide)
                                    dtw_ok, dtw_dist, dtw_end_s = match_wake_template(
                                        eval_clip,
                                        sample_rate=sr,
                                        expected_wake=self.assistant_name,
                                        allowed_keywords=list(self.cfg.keywords or ()),
                                    )
                                    if dtw_ok:
                                        matched_source = "acoustic_dtw"
                                        matched_conf = round(max(0.70, 1.0 - dtw_dist), 3)
                                        tail_idx = int(dtw_end_s * sr)
                                        if clip.size - tail_idx >= int(sr * 0.55):
                                            tail_cmd = self.stt.transcribe_pcm(clip[tail_idx:], sample_rate=sr, fast=True)
                                            cmd = (tail_cmd or "").strip()
                                        else:
                                            cmd = ""
                                        logger.info(
                                            "Wake word detectada por plantilla acústica DTW (dist=%.3f, end=%.2fs, Whisper había oído='%s', comando='%s')",
                                            dtw_dist,
                                            dtw_end_s,
                                            (transcript or "").strip(),
                                            cmd,
                                        )
                                wake_ms = int((time.monotonic() - t_wake) * 1000)

                                # Re-verificar pausa/stop tras inferencia Whisper + limpiar cola vieja
                                if self.state.is_paused or self.state.should_stop:
                                    in_speech = False
                                    speech_frames = []
                                    silence_frames = 0
                                    break
                                while not audio_q.empty():
                                    try:
                                        audio_q.get_nowait()
                                    except queue.Empty:
                                        break

                                if cmd is not None:
                                    cmd_norm = _normalize_text(cmd)
                                    kw_set = {_normalize_text(k) for k in effective_kws} | {"oye", "hey", "ey", "ok", "hola"}
                                    if cmd_norm and all(tok in kw_set for tok in cmd_norm.split()):
                                        cmd = ""
                                    if matched_source == "hybrid_stt":
                                        logger.info(
                                            "Wake word detectada en %d ms (escuché='%s', comando directo='%s')",
                                            wake_ms,
                                            (transcript or "").strip(),
                                            cmd,
                                        )
                                    self.reset_buffer()
                                    return WakeEvent(
                                        triggered=True,
                                        inline_command=cmd,
                                        source=matched_source,
                                        confidence=matched_conf,
                                    )
                                else:
                                    user_kws_norm = [_normalize_text(k) for k in (self.cfg.keywords or []) if k.strip()]
                                    user_kws_uniq = list(dict.fromkeys(user_kws_norm))
                                    extra_cnt = max(0, len(effective_kws) - len(user_kws_uniq))
                                    shown = ", ".join(user_kws_uniq) if user_kws_uniq else ", ".join(effective_kws)
                                    extra_txt = f" (+{extra_cnt} variantes)" if extra_cnt > 0 else ""
                                    logger.info(
                                        "Wake word no coincidió en %d ms: escuché '%s' (esperadas: %s%s)",
                                        wake_ms,
                                        (transcript or "").strip() or "(silencio/ruido)",
                                        shown,
                                        extra_txt,
                                    )
                            in_speech = False
                            speech_frames = []
                            silence_frames = 0

        return WakeEvent(triggered=False)
