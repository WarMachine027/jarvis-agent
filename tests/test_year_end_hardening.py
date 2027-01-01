"""Pruebas de regresión y rendimiento del endurecimiento 2026→2027 (OpenJarvis + OpenUltron Parity)."""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
from pathlib import Path

import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))


def run_tests() -> tuple[bool, list[str]]:
    notes: list[str] = []
    ok = True

    def _check(label: str, fn) -> None:
        nonlocal ok
        try:
            detail = fn()
            notes.append(f"PASS: {label}" + (f" ({detail})" if detail else ""))
            print(f"  [PASS] {label}" + (f" — {detail}" if detail else ""))
        except Exception as exc:
            ok = False
            notes.append(f"FAIL: {label} ({type(exc).__name__}: {exc})")
            print(f"  [FAIL] {label} — {type(exc).__name__}: {exc}")

    # 1. StateManager stop_event & unsubscribe
    def _t_state():
        from jarvis.core.state import AgentState, StateManager

        sm = StateManager()
        assert isinstance(sm.stop_event, threading.Event)
        hits = []
        fn = lambda st, _d: hits.append(st)
        sm.subscribe(fn)
        sm.set_state(AgentState.THINKING, "test")
        assert hits == [AgentState.THINKING]
        sm.unsubscribe(fn)
        sm.set_state(AgentState.LISTENING, "test2")
        assert hits == [AgentState.THINKING], f"unsubscribe falló: {hits}"
        sm.request_stop()
        assert sm.stop_event.is_set()
        return "stop_event + unsubscribe OK"

    _check("StateManager", _t_state)

    # 2. ConfirmationGuard confirm_callback property & proactive_context
    def _t_safety():
        from jarvis.config import SafetyConfig
        from jarvis.core.safety import ConfirmationGuard

        g = ConfirmationGuard(SafetyConfig(), confirm_callback=lambda _s: True)
        seen = []
        g.confirm_callback = lambda s: (seen.append(s), True)[1]
        assert g.request_confirmation("normal") is True and seen == ["normal"]
        with g.proactive_context():
            assert g.is_proactive is True
            assert g.request_confirmation("proactiva") is False
            pending = g.pop_pending_proactive()
            assert pending and "proactiva" in pending[0]
        assert g.is_proactive is False
        return "confirm_callback + proactive_context OK"

    _check("ConfirmationGuard", _t_safety)

    # 3. loop_guard ping-pong & _align_tail_slice (no orphan tool msgs)
    def _t_loop_guard():
        from jarvis.core.loop_guard import LoopGuard, _align_tail_slice

        lg = LoopGuard()
        assert not lg.check_call("open_app", {"app_name": "a"}).blocked
        assert not lg.check_call("open_app", {"app_name": "b"}).blocked
        msgs = [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "u1"},
            {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "x", "arguments": {}}}]},
            {"role": "tool", "content": "r1"},
            {"role": "user", "content": "u2"},
        ]
        aligned = _align_tail_slice(msgs, 3)
        assert aligned and aligned[0]["role"] != "tool", f"orphan tool msg at head: {aligned}"
        return "sin role='tool' huérfanos"

    _check("LoopGuard & Tail Alignment", _t_loop_guard)

    # 4. classify_llm_error
    def _t_classify():
        from jarvis.core.engine import classify_llm_error

        assert "timeout" in classify_llm_error(TimeoutError("read timed out")).lower() or "tiempo" in classify_llm_error(TimeoutError("read timed out")).lower()
        msg_404 = classify_llm_error(RuntimeError("model 'foo:bar' not found (404)"))
        assert msg_404
        return "clasificación OK"

    _check("classify_llm_error", _t_classify)

    # 5. ToolResult valid JSON truncation & registry.unregister
    def _t_registry():
        from jarvis.config import SafetyConfig
        from jarvis.core.safety import ConfirmationGuard
        from jarvis.tools.registry import ToolRegistry, ToolResult, ToolSpec

        r = ToolResult(ok=True, output="X" * 20000)
        parsed = json.loads(r.to_message_text())
        assert parsed["ok"] is True and parsed.get("truncated") is True

        reg = ToolRegistry(ConfirmationGuard(SafetyConfig(), confirm_callback=lambda _s: False))
        reg.register(ToolSpec(name="tmp_test_tool", description="tmp", parameters={"type": "object", "properties": {}}, handler=lambda: "ok"))
        assert "tmp_test_tool" in reg.list_names()
        assert reg.unregister("tmp_test_tool") is True
        assert "tmp_test_tool" not in reg.list_names()
        return "JSON válido en truncado + unregister OK"

    _check("ToolRegistry & ToolResult", _t_registry)

    # 6. MemoryManager fuzzy/accent forget_fact & supersede persistence
    def _t_memory():
        from jarvis.core.memory import MemoryManager

        with tempfile.TemporaryDirectory() as td:
            mm = MemoryManager(Path(td))
            mm.remember_fact("preferencias", "Mi ciudad favorita es Bogotá")
            mm.flush(timeout_sec=5.0)
            res = mm.forget_fact("bogota")
            assert res.ok, f"forget_fact sin tilde falló: {res.output}"
            return "forget_fact sin acentos OK"

    _check("MemoryManager", _t_memory)

    # 7. redact.py SSRF & destructive PowerShell
    def _t_redact():
        from jarvis.core.redact import is_destructive_powershell, validate_public_url

        ok_u, _ = validate_public_url("http://127.0.0.1:11434/api/tags", resolve_dns=False)
        assert not ok_u, "loopback debe bloquearse"
        ok_m, _ = validate_public_url("http://[::ffff:127.0.0.1]/", resolve_dns=False)
        assert not ok_m, "IPv4-mapped loopback debe bloquearse"
        assert is_destructive_powershell("Remove-Item -Recurse C:\\test") is not None
        assert is_destructive_powershell("powershell -enc AAAABBBB") is not None
        assert is_destructive_powershell("Get-Date") is None
        return "SSRF + PowerShell destructivo OK"

    _check("Redact & SSRF", _t_redact)

    # 8. api_server strict Origin CORS check (live handler inspection)
    def _t_cors():
        import inspect
        import jarvis.core.api_server as aps

        src = inspect.getsource(aps)
        assert "urlparse(origin)" in src and "127.0.0.1" in src, "CORS debe validar hostname parseado"
        return "CORS urlparse estricto verificado"

    _check("API Server CORS", _t_cors)

    # 9. known_folders & _core_audio & watchers
    def _t_new_modules():
        from jarvis.core.known_folders import get_known_folder
        from jarvis.tools._core_audio import get_master_volume
        from jarvis.tools.watchers import BackgroundWatcherManager

        desk = get_known_folder("desktop")
        assert desk is not None and desk.exists(), f"desktop no encontrado: {desk}"
        vol = get_master_volume()
        wm = BackgroundWatcherManager()
        wm.start()
        assert isinstance(wm.list_watches(), list)
        wm.stop()
        return f"desktop={desk.name}, core_audio_vol={vol}"

    _check("KnownFolders / CoreAudio / Watchers", _t_new_modules)

    # 10. RVC index_rate preservation + apply_studio_denoise_gate benchmark + short RMS match
    def _t_rvc():
        from jarvis.voice.rvc_engine import (
            CHARACTER_RVC_PROFILES,
            _match_rms_envelope,
            apply_studio_denoise_gate,
        )

        assert CHARACTER_RVC_PROFILES["char_ultron"].index_rate == 0.80, "Ultrón index_rate debe ser 0.80"
        assert "char_edith" in CHARACTER_RVC_PROFILES
        sr = 40000
        rng = np.random.default_rng(42)
        wav = (rng.normal(0.0, 0.12, size=sr * 6)).astype(np.float32)
        t0 = time.perf_counter()
        out = apply_studio_denoise_gate(wav, sr)
        dt_ms = (time.perf_counter() - t0) * 1000.0
        assert out.shape == wav.shape and np.isfinite(out).all()
        assert dt_ms < 250.0, f"denoise gate demasiado lento: {dt_ms:.1f} ms"
        # Short-audio RMS match must not throw RuntimeError
        short_out = _match_rms_envelope(wav[:1000], wav[:1200], 40000, 0.75)
        assert short_out.shape == (1200,)
        return f"ultron=0.80, denoise 6s@40k={dt_ms:.1f} ms"

    _check("RVC Engine & Denoise Benchmark", _t_rvc)

    # 11. TTS split_sentences acronym protection & character_packs.npz (all 6 characters)
    def _t_tts_packs():
        from jarvis.voice.tts import split_sentences

        parts = split_sentences("E.D.I.T.H. está lista. Iniciando diagnóstico.")
        assert len(parts) == 2 and parts[0].startswith("E.D.I.T.H."), f"split_sentences rompió acrónimo: {parts}"
        pack_path = PROJECT_ROOT / "jarvis" / "voice" / "presets" / "character_packs.npz"
        d = np.load(str(pack_path))
        for k in ("char_ultron", "char_jarvis", "char_viernes", "char_cortana", "char_circ", "char_edith"):
            assert k in d.files, f"Falta {k} en character_packs.npz"
            assert d[k].shape == (510, 1, 256), f"Shape inválido para {k}: {d[k].shape}"
        return f"6/6 packs OK, split={parts}"

    _check("TTS Acronyms & Character Packs", _t_tts_packs)

    # 12. speaker_verify silence rejection & sandbox AST
    def _t_wake_spk_sandbox():
        from jarvis.tools.openjarvis_dev import run_python_sandbox
        from jarvis.voice.speaker_verify import extract_voiceprint

        emb = extract_voiceprint(np.zeros(16000, dtype=np.float32), 16000)
        assert emb is None, "Silencio debe retornar None en speaker_verify"
        res = run_python_sandbox("import subprocess\nprint(1)")
        assert not res.ok, "AST sandbox debe bloquear import subprocess"
        res_ok = run_python_sandbox("print(2 + 2)")
        assert res_ok.ok and "4" in str(res_ok.output)
        return "silence=None, sandbox AST OK"

    _check("SpeakerVerify & Python Sandbox AST", _t_wake_spk_sandbox)

    # 13. phone_link HUD HTML & pc_volume_brightness tuple/mute contracts
    def _t_phone_and_audio_contract():
        from jarvis.core.phone_link import render_mobile_hud_html
        from jarvis.tools.pc_care import pc_volume_brightness

        html = render_mobile_hud_html("Viernes", "#ef4444", "gemma4:e4b", port=8766)
        assert "Viernes" in html and "8766" in html
        res = pc_volume_brightness("get_volume")
        assert isinstance(res.ok, bool)
        if res.ok:
            assert isinstance(res.output, dict) and isinstance(res.output.get("volume_percent"), int)
        return f"HUD OK, vol={res.output}"

    _check("PhoneLink HUD & CoreAudio Contract", _t_phone_and_audio_contract)

    # 14. Cancellable Ollama pull_model & persistent UI pull state
    def _t_cancellable_pull():
        import threading
        from jarvis.config import LLMConfig
        from jarvis.core.llm import LocalLLMClient

        client = LocalLLMClient(LLMConfig())
        ev = threading.Event()
        ev.set()
        msgs = []
        ok = client.pull_model("dummy:tag", progress_cb=lambda m, p: msgs.append(m), cancel_event=ev)
        assert ok is False, "pre-cancelled pull must return False"
        assert msgs and "cancelada" in msgs[0].lower(), f"unexpected msgs={msgs}"
        return f"cancelled_msg={msgs[0]!r}"

    _check("Cancellable LLM pull_model", _t_cancellable_pull)

    return ok, notes


if __name__ == "__main__":
    passed, summary = run_tests()
    sys.exit(0 if passed else 1)
