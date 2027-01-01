"""Suite de pruebas para Voice ID Neural CAM++ ONNX, Plantillas Acústicas Wake Word (DTW) y STT Hotwords."""

from __future__ import annotations

import sys
import tempfile
import time
from pathlib import Path

import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))


def run_tests() -> tuple[bool, list[str]]:
    ok = True
    notes: list[str] = []

    def _check(name: str, fn) -> None:
        nonlocal ok
        try:
            detail = fn()
            notes.append(f"PASS: {name}" + (f" ({detail})" if detail else ""))
        except Exception as exc:
            ok = False
            notes.append(f"FAIL: {name} -> {type(exc).__name__}: {exc}")

    # Sintetizar clips reales en español con 2 voces distintas (Kokoro em_alex vs ef_dora)
    from jarvis.config import load_config
    from jarvis.voice.tts import LocalTTS

    cfg = load_config()
    cfg.voice.tts.engine = "kokoro"
    cfg.voice.tts.character_fx = False
    tts = LocalTTS(
        cfg.voice.tts,
        model_path=cfg.resolve_path(cfg.voice.tts.voice_model),
        config_path=cfg.resolve_path(cfg.voice.tts.voice_config),
        kokoro_model_path=cfg.resolve_path(cfg.voice.tts.kokoro_model),
        kokoro_voices_path=cfg.resolve_path(cfg.voice.tts.kokoro_voices),
    )
    tts.load()
    cfg.voice.tts.kokoro_voice = "em_alex"
    alex_s1, sr = tts.synthesize_pcm("Hola Jarvis, hoy voy a calibrar mi voz para que me reconozcas con claridad.")
    alex_s2, _ = tts.synthesize_pcm("Abre SolidWorks, busca mis archivos recientes y pon música en Spotify.")
    alex_s3, _ = tts.synthesize_pcm("En ingeniería y programación, los números uno, cuatro y siete suenan claros.")
    alex_w1, _ = tts.synthesize_pcm("Ultrón.")
    alex_w2, _ = tts.synthesize_pcm("Oye Ultrón.")
    alex_other, _ = tts.synthesize_pcm("Abre el navegador ahora mismo.")
    cfg.voice.tts.kokoro_voice = "ef_dora"
    dora_s1, _ = tts.synthesize_pcm("Hola Jarvis, hoy voy a calibrar mi voz para que me reconozcas con claridad.")

    # 1. CAM++ Neural ONNX real embedding + separación mismo hablante vs distinto hablante
    def _t_campplus_real():
        import jarvis.voice.speaker_verify as sv

        assert sv.is_campplus_installed(), "CAM++ ONNX no está instalado en models/speaker_id/"
        t0 = time.perf_counter()
        e1 = sv.extract_campplus_embedding(alex_s1, sr)
        ms = (time.perf_counter() - t0) * 1000.0
        e2 = sv.extract_campplus_embedding(alex_s2, sr)
        ed = sv.extract_campplus_embedding(dora_s1, sr)
        assert e1 is not None and e2 is not None and ed is not None
        assert e1.ndim == 1 and e1.size >= 128
        sim_same = sv.cosine_similarity(e1, e2)
        sim_diff = sv.cosine_similarity(e1, ed)
        assert sim_same > sim_diff + 0.25, f"Separación insuficiente: same={sim_same:.3f} vs diff={sim_diff:.3f}"
        return f"dim={e1.size}, same={sim_same:.3f}, diff={sim_diff:.3f}, gap=+{sim_same-sim_diff:.3f}, lat={ms:.1f}ms"

    _check("CAM++ Neural ONNX (512-dim separación real)", _t_campplus_real)

    # 2. Enrolamiento guiado multi-centroide + verificación + auto-umbral (en archivo temporal)
    def _t_guided_enroll():
        import jarvis.voice.speaker_verify as sv

        orig_file = sv.VOICEPRINT_FILE
        orig_mt, orig_data = sv._VP_CACHE_MTIME, sv._VP_CACHE_DATA
        try:
            with tempfile.TemporaryDirectory() as td:
                sv.VOICEPRINT_FILE = Path(td) / "owner_voiceprint.json"
                sv._VP_CACHE_MTIME = -1.0
                sv._VP_CACHE_DATA = None
                res = sv.enroll_guided_voiceprint([alex_s1, alex_s2], [alex_w1, alex_w2], sample_rate=sr)
                assert res["ok"] is True and res["backend"] == "campplus"
                ok_same, s_same = sv.verify_speaker(alex_s3, sample_rate=sr, use_calibrated=True)
                # También probar audio bajo (0.22x simulando micrófono de portátil a distancia)
                alex_quiet = np.clip(alex_s3.astype(np.float32) * 0.22, -32768, 32767).astype(np.int16)
                ok_quiet, s_quiet = sv.verify_speaker(alex_quiet, sample_rate=sr, use_calibrated=True)
                ok_diff, s_diff = sv.verify_speaker(dora_s1, sample_rate=sr, use_calibrated=True)
                assert ok_same is True, f"Dueño rechazado: sim={s_same}, thr={res['calibrated_threshold']}"
                assert ok_quiet is True, f"Dueño voz baja (0.22x) rechazado: sim={s_quiet}, thr={res['calibrated_threshold']}"
                assert ok_diff is False, f"Tercero aceptado: sim={s_diff}, thr={res['calibrated_threshold']}"
                return (
                    f"thr={res['calibrated_threshold']}, owner={s_same:.3f}, "
                    f"quiet_0.22x={s_quiet:.3f} (PASS), other={s_diff:.3f} (REJECT)"
                )
        finally:
            sv.VOICEPRINT_FILE = orig_file
            sv._VP_CACHE_MTIME = orig_mt
            sv._VP_CACHE_DATA = orig_data

    _check("Enrolamiento Guiado Voice ID v2 + Auto-Umbral", _t_guided_enroll)

    # 3. Plantillas acústicas personales Wake Word (Subsequence DTW + alias aprendidos)
    def _t_wake_dtw():
        import jarvis.voice.wake_templates as wt

        orig_file = wt.WAKE_TEMPLATES_FILE
        orig_mt, orig_data = wt._CACHE_MTIME, wt._CACHE_DATA
        try:
            with tempfile.TemporaryDirectory() as td:
                wt.WAKE_TEMPLATES_FILE = Path(td) / "wake_templates.json"
                wt._CACHE_MTIME = -1.0
                wt._CACHE_DATA = None
                # Generar 4 variantes ligeramente distintas de la misma pronunciación de "Ultrón"
                rng = np.random.default_rng(7)
                clips = [
                    alex_w1,
                    np.clip(alex_w1.astype(np.float32) * 0.85 + rng.normal(0, 25, alex_w1.size), -32768, 32767).astype(np.int16),
                    np.clip(alex_w1.astype(np.float32) * 1.10 + rng.normal(0, 35, alex_w1.size), -32768, 32767).astype(np.int16),
                    alex_w2,
                ]
                res = wt.enroll_wake_templates(
                    "Ultrón",
                    clips,
                    whisper_transcripts=["Altrón", "el", "si", "Ultrán"],
                    sample_rate=sr,
                )
                assert res["ok"] is True and res["count"] == 4
                aliases = wt.get_learned_wake_aliases("Ultrón")
                assert "altron" in aliases and "ultran" in aliases and "el" not in aliases and "si" not in aliases

                t0 = time.perf_counter()
                probe_same = np.clip(alex_w1.astype(np.float32) * 0.92 + rng.normal(0, 40, alex_w1.size), -32768, 32767).astype(np.int16)
                m_ok, d_same, end_s = wt.match_wake_template(probe_same, sample_rate=sr, expected_wake="Ultrón")
                dtw_ms = (time.perf_counter() - t0) * 1000.0
                m_bad, d_diff, _ = wt.match_wake_template(alex_other, sample_rate=sr, expected_wake="Ultrón")
                assert m_ok is True, f"Plantilla propia no coincidió: dist={d_same}, thr={res['threshold']}"
                assert m_bad is False, f"Frase ajena activó DTW: dist={d_diff}, thr={res['threshold']}"

                # Multi-wake-word v2: añadir una segunda wake word ('Emerge') sin borrar 'Ultrón'
                alex_em, _ = tts.synthesize_pcm("Emerge.")
                res2 = wt.enroll_wake_templates(
                    "Emerge",
                    [alex_em, np.clip(alex_em.astype(np.float32) * 0.9, -32768, 32767).astype(np.int16)],
                    sample_rate=sr,
                )
                assert res2["ok"] is True
                info_v2 = wt.get_wake_templates_info()
                assert len(info_v2.get("trained_words") or {}) == 2
                m_em, d_em, _ = wt.match_wake_template(alex_em, sample_rate=sr, allowed_keywords=["Ultrón", "Emerge"])
                m_ul, d_ul, _ = wt.match_wake_template(probe_same, sample_rate=sr, allowed_keywords=["Ultrón", "Emerge"])
                assert m_em is True and m_ul is True, f"Multi-wake falló: em={m_em}({d_em}), ul={m_ul}({d_ul})"
                return f"same_dist={d_same:.3f} (PASS), multi_em={d_em:.3f} (PASS), diff_dist={d_diff:.3f} (REJECT), aliases={aliases}, lat={dtw_ms:.1f}ms"
        finally:
            wt.WAKE_TEMPLATES_FILE = orig_file
            wt._CACHE_MTIME = orig_mt
            wt._CACHE_DATA = orig_data

    _check("Plantillas Acústicas Wake Word (Subsequence DTW)", _t_wake_dtw)

    # 4. STT Audio Pre-conditioning & Hotwords
    def _t_stt_precond_hw():
        from jarvis.config import STTConfig
        from jarvis.voice.stt import LocalSTT

        stt_cfg = STTConfig(custom_hotwords=["SolidWorks", "AliExpress", "AC/DC"])
        stt = LocalSTT(stt_cfg, assistant_name="E.D.I.T.H.")
        hw = stt.build_hotwords(extra=["Ultrón"])
        assert "E.D.I.T.H." in hw and "SolidWorks" in hw and "AliExpress" in hw and "Ultrón" in hw

        # Señal baja con DC offset -> pre-acondicionamiento debe quitar DC y levantar nivel hacia -18 dBFS sin clipping
        t = np.linspace(0, 1.0, 16000, endpoint=False, dtype=np.float32)
        quiet_dc = (np.sin(2.0 * np.pi * 300.0 * t) * 700.0 + 1800.0).astype(np.int16)
        out = LocalSTT._precondition_audio_f32(quiet_dc, 16000)
        assert abs(float(np.mean(out))) < 0.02, f"DC no eliminado: mean={np.mean(out)}"
        rms_out = float(np.sqrt(np.mean(out * out)))
        assert 0.08 <= rms_out <= 0.25 and float(np.max(np.abs(out))) <= 1.0
        return f"hotwords={hw!r}, precond_rms={rms_out:.3f}"

    _check("STT Audio Pre-conditioning & Hotwords", _t_stt_precond_hw)

    return ok, notes


if __name__ == "__main__":
    passed, summary = run_tests()
    for line in summary:
        print(line)
    sys.exit(0 if passed else 1)
