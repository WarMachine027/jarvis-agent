"""Motor STT (Voz a texto) 100% local en español basado en faster-whisper (CTranslate2)."""

from __future__ import annotations

import logging
import os
import re
import threading
import time
import wave
from pathlib import Path
from typing import TYPE_CHECKING, Any, Optional

import numpy as np

from jarvis.config import STTConfig

if TYPE_CHECKING:
    from faster_whisper import WhisperModel

logger = logging.getLogger(__name__)


class LocalSTT:
    """Transcribe audio PCM a texto en español sin ninguna llamada a la nube."""

    def __init__(
        self,
        config: STTConfig,
        language: str = "es",
        download_root: Optional[Path] = None,
        assistant_name: str = "Jarvis",
    ) -> None:
        self.config = config
        self.language = language
        self.download_root = str(download_root) if download_root else None
        self.assistant_name = (assistant_name or "Jarvis").strip()
        self._model: Optional[Any] = None
        self._model_backend: str = "whisper"  # "whisper" | "parakeet"
        self._wake_model: Optional[Any] = None
        self._wake_model_name: str = ""
        self._wake_load_failed: bool = False
        self._lock = threading.RLock()

    def unload(self) -> None:
        """Libera los modelos STT (faster-whisper / Parakeet ONNX) de RAM/VRAM."""
        import gc

        with self._lock:
            self._model = None
            self._model_backend = "whisper"
            self._wake_model = None
            self._wake_load_failed = False
            gc.collect()
            try:
                import torch

                if torch.cuda.is_available():
                    torch.cuda.empty_cache()
            except Exception:
                pass
        logger.info("Modelos STT descargados de RAM/VRAM.")

    def _cpu_threads(self) -> int:
        return max(2, min(6, (os.cpu_count() or 4) // 2))

    def _is_parakeet_requested(self, size: str) -> bool:
        s = (size or "").strip().lower()
        return s in ("parakeet-tdt-v3", "parakeet", "nemo-parakeet-tdt-0.6b-v3")

    def load_wake(self) -> Optional[Any]:
        """Carga un modelo ligero (ej. 'base' o 'tiny') exclusivo para wake words con fallback CUDA->CPU."""
        with self._lock:
            wake_size = (getattr(self.config, "wake_model_size", "") or "").strip()
            if not wake_size or (wake_size == self.config.model_size and not self._is_parakeet_requested(self.config.model_size)):
                self.load()
                self._wake_model_name = self.config.model_size
                return self._model
            if self._is_parakeet_requested(wake_size):
                wake_size = "base"
            if self._wake_model is not None:
                return self._wake_model
            if self._wake_load_failed:
                self.load()
                self._wake_model_name = self.config.model_size
                return self._model
            t0 = time.monotonic()
            from faster_whisper import WhisperModel
            cpu_threads = self._cpu_threads()
            local_dir = None
            if self.download_root:
                cand = Path(self.download_root) / wake_size
                if (cand / "model.bin").exists():
                    local_dir = str(cand)
            try:
                self._wake_model = WhisperModel(
                    local_dir or wake_size,
                    device=self.config.device,
                    compute_type=self.config.compute_type,
                    cpu_threads=cpu_threads,
                    download_root=None if local_dir else self.download_root,
                    local_files_only=True,
                )
                self._wake_model_name = wake_size
                logger.info("faster-whisper wake (%s) cargado localmente en %.2fs", wake_size, time.monotonic() - t0)
                return self._wake_model
            except Exception as exc:
                if self.config.device.lower() != "cpu" and any(k in str(exc).lower() for k in ("cuda", "cudnn", "cublas", "library")):
                    try:
                        self._wake_model = WhisperModel(
                            local_dir or wake_size,
                            device="cpu",
                            compute_type="int8",
                            cpu_threads=cpu_threads,
                            download_root=None if local_dir else self.download_root,
                            local_files_only=True,
                        )
                        self._wake_model_name = wake_size
                        logger.warning("Wake STT cayó a CPU int8 por falta de DLL CUDA (%s).", exc)
                        return self._wake_model
                    except Exception:
                        pass
                logger.info("Modelo rápido wake '%s' no encontrado en caché local (%s); usando '%s'.", wake_size, exc, self.config.model_size)
                self._wake_load_failed = True
                self.load()
                self._wake_model_name = self.config.model_size
                return self._model

    @property
    def wake_model_label(self) -> str:
        return self._wake_model_name or getattr(self.config, "wake_model_size", "") or self.config.model_size

    _HALLUCINATIONS = (
        "subtítulos por la comunidad de amara",
        "subtitulos por la comunidad de amara",
        "subtítulos realizados por la comunidad de amara",
        "gracias por ver el video",
        "gracias por ver este video",
        "suscríbete al canal",
        "suscribete al canal",
        "suscríbase al canal",
        "suscríbete",
        "amara.org",
    )

    @staticmethod
    def _is_repetitive_hallucination(text: str) -> bool:
        """Detecta bucles clásicos de Whisper en ruido/TV (1-gram y 2/3-gram)."""
        words = re.findall(r"[a-záéíóúñ0-9]+", (text or "").lower())
        if len(words) >= 3 and len(set(words)) == 1:
            return True
        if len(words) >= 4:
            unique_ratio = len(set(words)) / float(len(words))
            if unique_ratio <= 0.34:
                return True
            # 2-gram repetition (ej. "Muchas gracias. Muchas gracias.")
            if len(words) % 2 == 0 and words[: len(words) // 2] == words[len(words) // 2 :]:
                return True
        return False

    @staticmethod
    def _strip_repeated_clauses(text: str) -> str:
        """Elimina cláusulas/frases alucinadas repetidas (ej. '¡Nos traemos! ¡Nos traemos! ¡Nos traemos!')."""
        parts = re.split(r"(?<=[.!?¡¿])\s+", (text or "").strip())
        if len(parts) < 2:
            return text
        def _norm_c(s: str) -> str:
            return re.sub(r"[^a-záéíóúñ0-9]+", " ", s.lower()).strip()

        normed = [_norm_c(p) for p in parts]
        counts: dict[str, int] = {}
        for nc in normed:
            if nc:
                counts[nc] = counts.get(nc, 0) + 1
        # Si una cláusula corta se repite 2+ veces junto a otra frase real, descartar todas sus copias repetidas
        has_unique_long = any(counts.get(nc, 0) == 1 and len(nc.split()) >= 4 for nc in normed)
        out: list[str] = []
        seen_once: set[str] = set()
        for p, nc in zip(parts, normed):
            if not nc:
                continue
            if counts.get(nc, 0) >= 2:
                if has_unique_long and len(nc.split()) <= 5:
                    continue
                if nc in seen_once:
                    continue
                seen_once.add(nc)
            out.append(p)
        return " ".join(out).strip()

    @classmethod
    def _clean_hallucinations(cls, text: str, prompt: Optional[str] = None) -> str:
        t = re.sub(r"[\[(]\s*(?:m[uú]sica|aplausos|risas|silencio|sonido|ruido|music|applause|laughter)[^\])]{0,20}[\])]", " ", text or "", flags=re.IGNORECASE)
        t = re.sub(r"\s+", " ", t).strip()
        if not t:
            return ""
        if prompt:
            p_low = prompt.lower().strip(" .!¡¿?,")
            if p_low and t.lower().strip(" .!¡¿?,") == p_low:
                return ""
        if cls._is_repetitive_hallucination(t):
            return ""
        t = cls._strip_repeated_clauses(t)
        # También quitar prefijo corto alucinado si su raíz aparece repetida en el texto original
        low = t.lower().strip(" .!¡¿?,")
        if any(h in low for h in cls._HALLUCINATIONS):
            return ""
        return t

    @staticmethod
    def _filter_segments(segments: Any, *, strict_wake: bool = False) -> str:
        """Descarta segmentos con alta probabilidad de silencio/alucinación según métricas nativas de Whisper."""
        kept: list[str] = []
        # En wake words filtramos ruido/alucinaciones con rigor; con `base` + DTW no hace falta abrir la puerta al ruido.
        max_no_speech = 0.55 if strict_wake else 0.72
        min_logprob = -1.25 if strict_wake else -1.45
        max_comp = 2.00 if strict_wake else 2.35
        for seg in segments:
            txt = (getattr(seg, "text", "") or "").strip()
            if not txt:
                continue
            nsp = float(getattr(seg, "no_speech_prob", 0.0) or 0.0)
            alp = float(getattr(seg, "avg_logprob", 0.0) or 0.0)
            cr = float(getattr(seg, "compression_ratio", 1.0) or 1.0)
            if nsp > max_no_speech or alp < min_logprob or cr > max_comp:
                logger.debug(
                    "Descartado segmento Whisper baja confianza '%s' (no_speech=%.2f, logprob=%.2f, comp=%.2f)",
                    txt[:40], nsp, alp, cr,
                )
                continue
            kept.append(txt)
        return " ".join(kept).strip()

    @staticmethod
    def _precondition_audio_f32(audio_int16: np.ndarray, sample_rate: int = 16000) -> np.ndarray:
        """Limpia DC offset, aplica filtro paso alto suave (80 Hz) y nivela voz baja hacia -18 dBFS."""
        arr = np.asarray(audio_int16, dtype=np.float32).reshape(-1) / 32768.0
        if arr.size < 400:
            return arr
        arr = arr - float(np.mean(arr))
        try:
            from scipy import signal

            nyq = 0.5 * float(max(8000, sample_rate))
            sos = signal.butter(2, min(0.45, 80.0 / nyq), btype="highpass", output="sos")
            arr = signal.sosfilt(sos, arr).astype(np.float32)
        except Exception:
            pass
        # Normalizar solo si hay habla real (evita amplificar silencio puro)
        hop = max(64, int(sample_rate * 0.02))
        n = arr.size // hop
        if n >= 2:
            fr = arr[: n * hop].reshape(n, hop)
            rms_f = np.sqrt(np.mean(fr * fr, axis=1) + 1e-12)
            pk = float(np.percentile(rms_f, 92))
            active = rms_f[rms_f >= max(0.005, pk * 0.15)]
            speech_rms = float(np.sqrt(np.mean(active * active))) if active.size > 0 else 0.0
        else:
            speech_rms = float(np.sqrt(np.mean(arr * arr)))
        if speech_rms >= 0.008:
            target = 0.1259  # -18 dBFS ideal para Whisper
            gain = max(0.5, min(6.0, target / speech_rms))
            if abs(gain - 1.0) > 0.08:
                arr = (arr * gain).astype(np.float32)
                peak_after = float(np.max(np.abs(arr)))
                if peak_after > 0.92:
                    arr = (arr * (0.92 / peak_after)).astype(np.float32)
        return np.clip(arr, -1.0, 1.0).astype(np.float32)

    def build_hotwords(self, extra: Optional[list[str]] = None) -> str:
        """Construye la cadena de `hotwords` de CTranslate2 (nombre del asistente + verbos/apps frecuentes + vocabulario personalizado)."""
        terms: list[str] = []
        seen: set[str] = set()

        def _add(w: str) -> None:
            clean = (w or "").strip()
            low = clean.lower()
            if clean and low not in seen:
                seen.add(low)
                terms.append(clean)

        if self.assistant_name:
            _add(self.assistant_name)
        for w in extra or []:
            _add(w)
        for w in getattr(self.config, "custom_hotwords", None) or []:
            _add(w)
        # Verbos y apps más frecuentes en comandos Windows (hotwords de CTranslate2 solo impulsan tokens con evidencia acústica)
        for w in (
            "cierra", "abre", "SolidWorks", "WhatsApp", "Spotify",
            "Edge", "Chrome", "busca", "escribe", "pausa", "volumen",
        ):
            _add(w)
        joined = ", ".join(terms)
        return joined[:260]

    def transcribe_wake_pcm(
        self,
        audio_int16: np.ndarray,
        sample_rate: int = 16000,
        initial_prompt: Optional[str] = None,
        hotwords: Optional[str] = None,
    ) -> str:
        """Transcripción rápida optimizada para wake words (1–3 s) con `hotwords` y pre-acondicionamiento.

        NOTA ANTI-ALUCINACIÓN: NO inyectamos el nombre como `initial_prompt` por defecto en `tiny` porque
        sesga al modelo a inventar texto sobre silencio; usamos `hotwords` de CTranslate2 (solo impulsa
        tokens cuando hay evidencia acústica) + beam_size=2 + plantillas acústicas DTW.
        """
        if audio_int16.size < int(sample_rate * 0.25):
            return ""
        model = self.load_wake()
        assert model is not None
        if getattr(self.config, "audio_precondition", True):
            src_pcm = audio_int16
            if src_pcm.size >= int(sample_rate * 0.6):
                try:
                    from jarvis.voice.denoise import denoise_speech_pcm16

                    src_pcm = denoise_speech_pcm16(src_pcm, sample_rate=sample_rate, strength=0.58, floor=0.18)
                except Exception:
                    src_pcm = audio_int16
            audio_f32 = self._precondition_audio_f32(src_pcm, sample_rate)
        else:
            audio_f32 = audio_int16.astype(np.float32) / 32768.0
        # Por defecto NO inyectar hotwords en wake word (evita alucinar el nombre sobre ruido/estática)
        eff_hw = (hotwords or "").strip() or None
        wake_beam = 2 if (self.wake_model_label or "").lower() in ("tiny", "base") else 1

        def _run_wake(mdl: Any) -> str:
            kw: dict[str, Any] = {
                "language": self.language,
                "beam_size": wake_beam,
                "best_of": 1,
                "temperature": 0.0,
                "vad_filter": False,
                "without_timestamps": True,
                "condition_on_previous_text": False,
                "no_speech_threshold": 0.55,
                "log_prob_threshold": -1.25,
                "compression_ratio_threshold": 2.00,
                "initial_prompt": initial_prompt,
                "max_new_tokens": 24,
            }
            if eff_hw:
                kw["hotwords"] = eff_hw
            try:
                segments, _info = mdl.transcribe(audio_f32, **kw)
            except TypeError:
                kw.pop("hotwords", None)
                segments, _info = mdl.transcribe(audio_f32, **kw)
            raw_txt = self._filter_segments(segments, strict_wake=True)
            return self._clean_hallucinations(raw_txt, prompt=initial_prompt)

        try:
            return _run_wake(model)
        except Exception as exc:
            if self.config.device.lower() != "cpu" and any(k in str(exc).lower() for k in ("cuda", "cudnn", "cublas", "library")):
                logger.warning("Fallo CUDA en wake STT (%s); cayendo a CPU int8.", exc)
                with self._lock:
                    self.config.device = "cpu"
                    self.config.compute_type = "int8"
                    self._wake_model = None
                    self._model = None
                return _run_wake(self.load_wake())
            raise

    def load(self) -> None:
        with self._lock:
            if self._model is not None:
                return
            t0 = time.monotonic()
            # Motor opcional NVIDIA Parakeet TDT 0.6B v3 INT8 ONNX (via onnx-asr, 25 idiomas incl. español)
            if self._is_parakeet_requested(self.config.model_size):
                try:
                    import onnx_asr  # type: ignore

                    logger.info("Cargando NVIDIA Parakeet TDT 0.6B v3 INT8 ONNX (onnx-asr)...")
                    self._model = onnx_asr.load_model("nemo-parakeet-tdt-0.6b-v3", quantization="int8")
                    self._model_backend = "parakeet"
                    logger.info("Parakeet TDT 0.6B v3 INT8 cargado en %.2fs", time.monotonic() - t0)
                    return
                except Exception as exc_pk:
                    logger.warning(
                        "Parakeet TDT v3 ONNX no disponible (%s); usando faster-whisper 'small' de respaldo.",
                        exc_pk,
                    )

            from faster_whisper import WhisperModel  # Importación diferida: ahorra ~800-950 MB de RAM privada en reposo
            whisper_size = "small" if self._is_parakeet_requested(self.config.model_size) else self.config.model_size
            self._model_backend = "whisper"
            logger.info(
                "Cargando faster-whisper (%s, device=%s, compute=%s)...",
                whisper_size,
                self.config.device,
                self.config.compute_type,
            )
            cpu_threads = self._cpu_threads()
            local_dir = None
            if self.download_root:
                cand = Path(self.download_root) / whisper_size
                if (cand / "model.bin").exists():
                    local_dir = str(cand)

            def _init_model(dev: str, ctype: str, local_only: bool) -> Any:
                return WhisperModel(
                    local_dir or whisper_size,
                    device=dev,
                    compute_type=ctype,
                    cpu_threads=cpu_threads,
                    download_root=None if local_dir else self.download_root,
                    local_files_only=local_only,
                )

            try:
                self._model = _init_model(self.config.device, self.config.compute_type, True)
            except Exception as exc_local:
                if self.config.device.lower() != "cpu" and any(k in str(exc_local).lower() for k in ("cuda", "cudnn", "cublas", "library")):
                    logger.warning("CUDA no disponible para faster-whisper (%s); usando CPU int8 automáticamente.", exc_local)
                    self.config.device = "cpu"
                    self.config.compute_type = "int8"
                    try:
                        self._model = _init_model("cpu", "int8", True)
                    except Exception:
                        self._model = _init_model("cpu", "int8", False)
                else:
                    self._model = _init_model(self.config.device, self.config.compute_type, False)
            logger.info("faster-whisper cargado en %.2fs", time.monotonic() - t0)

    def transcribe_pcm(
        self,
        audio_int16: np.ndarray,
        sample_rate: int = 16000,
        fast: bool = False,
        initial_prompt: Optional[str] = None,
    ) -> str:
        """Transcribe un array numpy int16 mono a 16 kHz."""
        if audio_int16.size < int(sample_rate * 0.25):
            return ""
        self.load()
        assert self._model is not None

        if getattr(self.config, "audio_precondition", True):
            src_pcm = audio_int16
            if src_pcm.size >= int(sample_rate * 0.6):
                try:
                    from jarvis.voice.denoise import denoise_speech_pcm16

                    src_pcm = denoise_speech_pcm16(src_pcm, sample_rate=sample_rate, strength=0.58, floor=0.18)
                except Exception:
                    src_pcm = audio_int16
            audio_f32 = self._precondition_audio_f32(src_pcm, sample_rate)
        else:
            audio_f32 = audio_int16.astype(np.float32) / 32768.0

        # Ruta Parakeet TDT 0.6B v3 INT8 ONNX (onnx-asr)
        if self._model_backend == "parakeet":
            raw_pk = self._model.recognize(audio_f32, sample_rate=sample_rate)
            if isinstance(raw_pk, list):
                raw_pk = " ".join(str(x) for x in raw_pk if x)
            return self._clean_hallucinations(str(raw_pk or "").strip())
        # Prompt mínimo y dinámico con el nombre real del asistente (evita alucinaciones tipo OpenUltron #111)
        prompt = initial_prompt
        if prompt is None:
            name = (self.assistant_name or "Jarvis").strip()
            prompt = f"{name}. Comandos en español para Windows."
        hw = self.build_hotwords()

        # En clips largos (>3.8 s) activar SIEMPRE Silero VAD para que Whisper no alucine frases repetidas sobre ruido de fondo;
        # en clips cortos (<3.8 s) mantenerlo apagado para no recortar wake words o comandos de 1 palabra.
        duration_sec = audio_int16.size / float(max(1, sample_rate))
        use_vad = bool(duration_sec > 3.8)
        eff_beam = 1 if fast else max(2, int(self.config.beam_size or 2))
        fast_decode = bool(fast or eff_beam == 1)

        def _run_transcribe(mdl: Any) -> str:
            is_cpu = self.config.device.lower() == "cpu"
            kw: dict[str, Any] = {
                "language": self.language,
                "beam_size": eff_beam,
                "best_of": 1 if (fast_decode or is_cpu) else 5,
                "temperature": 0.0 if fast_decode else ((0.0, 0.2) if is_cpu else (0.0, 0.2, 0.4, 0.6)),
                "without_timestamps": fast_decode,
                "vad_filter": use_vad,
                "vad_parameters": {"min_silence_duration_ms": 350, "speech_pad_ms": 400} if use_vad else None,
                "no_speech_threshold": 0.68,
                "log_prob_threshold": -1.45,
                "compression_ratio_threshold": 2.3,
                "initial_prompt": prompt,
                "condition_on_previous_text": False,
            }
            if hw:
                kw["hotwords"] = hw
            if not fast_decode:
                kw["hallucination_silence_threshold"] = 0.6
            try:
                segments, _info = mdl.transcribe(audio_f32, **kw)
            except TypeError:
                kw.pop("hotwords", None)
                kw.pop("hallucination_silence_threshold", None)
                segments, _info = mdl.transcribe(audio_f32, **kw)
            txt = self._filter_segments(segments, strict_wake=False)
            return self._clean_hallucinations(txt, prompt=prompt)
        try:
            text = _run_transcribe(self._model)
        except Exception as exc:
            # OpenJarvis #1586: si CUDA falla durante la iteración de segmentos (DLL faltante), reintentar en CPU
            if self.config.device.lower() != "cpu" and any(k in str(exc).lower() for k in ("cuda", "cudnn", "cublas", "library")):
                logger.warning("Fallo CUDA al transcribir (%s); reintentando en CPU int8.", exc)
                self.config.device = "cpu"
                self.config.compute_type = "int8"
                self._model = None
                self.load()
                text = _run_transcribe(self._model)
            else:
                raise
        return text

    def transcribe_wav(self, wav_path: str | Path) -> str:
        """Transcribe un archivo WAV local soportando cualquier sample width y rate."""
        with wave.open(str(wav_path), "rb") as wf:
            sr = wf.getframerate()
            channels = wf.getnchannels()
            sw = wf.getsampwidth()
            raw = wf.readframes(wf.getnframes())
        if sw == 2:
            audio = np.frombuffer(raw, dtype=np.int16)
        else:
            import soundfile as sf

            data_f32, sr = sf.read(str(wav_path), dtype="float32")
            if data_f32.ndim > 1:
                data_f32 = data_f32.mean(axis=1)
            audio = np.clip(data_f32 * 32767.0, -32768, 32767).astype(np.int16)
            channels = 1
        if channels > 1:
            audio = audio.reshape(-1, channels).mean(axis=1).astype(np.int16)
        if sr != 16000:
            from math import gcd
            from scipy.signal import resample_poly

            g = gcd(16000, sr)
            res = resample_poly(audio.astype(np.float32), 16000 // g, sr // g)
            audio = np.clip(res, -32768, 32767).astype(np.int16)
        return self.transcribe_pcm(audio, sample_rate=16000)
