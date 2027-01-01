"""Ejecuta todas las pruebas de verificación de Jarvis y muestra un reporte consolidado."""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from tests import (
    test_automation,
    test_llm_tools,
    test_openjarvis_upgrades,
    test_realtime_voice_2027,
    test_voice_id_and_wake_2027,
    test_voice_pipeline,
    test_year_end_hardening,
)


def main() -> int:
    suites = [
        ("Pipeline de Voz (Mic / Piper TTS / Whisper STT / WakeWord)", test_voice_pipeline.run_tests),
        ("Modelo Local (Ollama Gemma 4 E4B / Tool Calling / Visión)", test_llm_tools.run_tests),
        ("Automatización (Windows / UIA / Edge Persistente / Seguridad / Tray)", test_automation.run_tests),
        ("Mejoras OpenJarvis / OpenUltron (Seguridad / SSRF / API / Telemetría / Doctor / VoiceID)", test_openjarvis_upgrades.run_tests),
        ("Endurecimiento 2026→2027 (Regresiones Core / Voz / RVC / Watchers / CoreAudio)", test_year_end_hardening.run_tests),
        ("Arquitectura Voz Tiempo Real 2027 (Silero VAD / Barge-in / Leveler / Latency / Realtime WS)", test_realtime_voice_2027.run_tests),
        ("Voice ID Neural CAM++ & Wake Word DTW + STT Hotwords", test_voice_id_and_wake_2027.run_tests),
    ]

    all_ok = True
    report: list[tuple[str, bool, list[str]]] = []

    for title, fn in suites:
        print("\n" + "=" * 76)
        print(f"EJECUTANDO SUITE: {title}")
        print("=" * 76)
        try:
            ok, notes = fn()
        except Exception as exc:
            ok = False
            notes = [f"FAIL: Excepción no controlada: {exc}"]
        report.append((title, ok, notes))
        if not ok:
            all_ok = False

    print("\n" + "=" * 76)
    print("REPORTE FINAL DE VERIFICACIÓN DE JARVIS")
    print("=" * 76)
    for title, ok, notes in report:
        status = "PASS" if ok else "FAIL"
        print(f"\n[{status}] {title}")
        for n in notes:
            print(f"  - {n}")

    print("\nRESULTADO GLOBAL:", "TODO APROBADO" if all_ok else "FALLOS DETECTADOS")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
