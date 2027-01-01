"""Guardias de seguridad, redacción de secretos, protección SSRF y detección anti-inyección.

Inspirado en las capas de seguridad de OpenJarvis (ssrf, credential_stripper,
injection_scanner, subprocess_sandbox) y OpenUltron (protección de campos de
contraseña y ventanas bancarias), adaptado 100% a Windows 11 en Python puro.
"""

from __future__ import annotations

import fnmatch
import ipaddress
import logging
import os
import re
import socket
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlparse

# Garantía estricta: este proyecto JAMÁS envía telemetría externa a terceros (0 PostHog / 0 beacons).
EXTERNAL_TELEMETRY_ENABLED: bool = False

# ---- 1. Redacción de secretos y credenciales ----

_SECRET_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?-----END [A-Z0-9 ]*PRIVATE KEY-----", re.S), "[REDACTED_PRIVATE_KEY]"),
    (re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}\b"), "[REDACTED_API_KEY]"),
    (re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b"), "[REDACTED_GH_TOKEN]"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"), "[REDACTED_GH_PAT]"),
    (re.compile(r"\bAIza[0-9A-Za-z_\-]{25,}\b"), "[REDACTED_GOOGLE_KEY]"),
    (re.compile(r"\bnvapi-[A-Za-z0-9_\-]{20,}\b"), "[REDACTED_NVAPI_KEY]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[REDACTED_AWS_KEY]"),
    (re.compile(r"\b\d{8,11}:AA[A-Za-z0-9_\-]{30,}\b"), "[REDACTED_TELEGRAM_TOKEN]"),
    (re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\b"), "[REDACTED_JWT]"),
    (re.compile(r"\bBearer\s+[A-Za-z0-9\-._~+/]+=*", re.I), "Bearer [REDACTED_TOKEN]"),
    (
        re.compile(
            r"(?i)\b(otp|one[\- ]time|verification|c[oó]digo\s+de\s+verificaci[oó]n|pin\s+de\s+seguridad)"
            r"([^.\n\d]{0,30}?)\b(\d{4,8})\b"
        ),
        r"\1\2[REDACTED_OTP]",
    ),
    (
        re.compile(
            r"(?i)\b(password|passwd|pwd|secret|token|api[_\-]?key|access[_\-]?token|refresh[_\-]?token|auth[_\-]?token|client[_\-]?secret)"
            r"(\s*[:=]\s*)(['\"]?)([^\s'\",;]{4,})(\3)"
        ),
        r"\1\2\3[REDACTED]\3",
    ),
]

_CARD_CANDIDATE_RE = re.compile(r"\b(?:\d[ -]?){12,18}\d\b")


def _luhn_check(digits: str) -> bool:
    total, alt = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if alt:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
        alt = not alt
    return total % 10 == 0


def redact_secrets(text: str) -> str:
    """Enmascara claves API, tokens, JWT, códigos OTP, tarjetas (Luhn) y contraseñas antes de persistir."""
    if not text:
        return text
    out = str(text)
    for pat, repl in _SECRET_PATTERNS:
        out = pat.sub(repl, out)

    def _mask_card(m: re.Match[str]) -> str:
        raw = m.group(0)
        digits = re.sub(r"\D", "", raw)
        if 13 <= len(digits) <= 19 and _luhn_check(digits):
            return "[REDACTED_CARD]"
        return raw

    out = _CARD_CANDIDATE_RE.sub(_mask_card, out)
    return out


class RedactingLogFilter(logging.Filter):
    """Filtro de logging que evita fugas de credenciales en logs/jarvis.log."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
            red = redact_secrets(msg)
            if red != msg:
                record.msg = red
                record.args = ()
        except Exception:
            pass
        return True


# ---- 2. Filtro ligero contra prompt injection en memoria/trazas ----

_INJECTION_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"ignore\s+(?:all\s+|previous\s+|prior\s+)+instructions", re.I),
    re.compile(r"ignora\s+(?:todas\s+|las\s+)?instrucciones\s+anteriores", re.I),
    re.compile(r"<\|(?:im_start|im_end|system|endoftext)\|>", re.I),
    re.compile(r"(?:^|\n)\s*(?:SYSTEM|DEVELOPER)\s*:", re.I),
    re.compile(r"disregard\s+(?:your\s+)?(?:system\s+prompt|safety\s+rules)", re.I),
]


def contains_prompt_injection(text: str) -> bool:
    """Detecta intentos evidentes de inyección de instrucciones antes de memorizar contenido externo."""
    if not text:
        return False
    return any(p.search(text) for p in _INJECTION_PATTERNS)


def sanitize_for_memory(text: str) -> str:
    """Redacta secretos y neutraliza delimitadores de control antes de guardar hechos o playbooks."""
    cleaned = redact_secrets(text or "")
    cleaned = re.sub(r"<\|[^|>]{1,32}\|>", "", cleaned)
    return cleaned.strip()


# ---- 3. Protección SSRF para fetch_url y redirecciones HTTP ----

_BLOCKED_HOSTNAMES = {
    "localhost",
    "localhost.localdomain",
    "metadata.google.internal",
    "metadata",
    "ip6-localhost",
    "ip6-loopback",
}


def _is_forbidden_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return bool(
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    )


def validate_public_url(url: str, resolve_dns: bool = True) -> tuple[bool, str]:
    """Valida que una URL sea pública (HTTP/HTTPS) y no apunte a loopback, RFC1918 ni metadata cloud."""
    raw = (url or "").strip()
    if not raw:
        return False, "URL vacía."
    parsed = urlparse(raw)
    if parsed.scheme.lower() not in ("http", "https"):
        return False, f"Esquema no permitido: '{parsed.scheme}'. Solo se permite http o https."
    host = (parsed.hostname or "").strip().lower()
    if not host:
        return False, "La URL no contiene un host válido."
    if host in _BLOCKED_HOSTNAMES or host.endswith(".local") or host.endswith(".internal"):
        return False, f"Host interno/local bloqueado por seguridad SSRF: {host}"

    # Comprobar si el host ya es una IP literal
    try:
        ip_lit = ipaddress.ip_address(host.strip("[]"))
        if _is_forbidden_ip(ip_lit):
            return False, f"Dirección IP privada/local bloqueada por seguridad SSRF: {ip_lit}"
        return True, ""
    except ValueError:
        pass

    if not resolve_dns:
        return True, ""

    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
        for info in infos:
            addr_str = str(info[4][0]).split("%", 1)[0]
            try:
                ip_obj = ipaddress.ip_address(addr_str)
                if getattr(ip_obj, "ipv4_mapped", None) is not None:
                    ip_obj = ip_obj.ipv4_mapped
                if _is_forbidden_ip(ip_obj):
                    return False, f"El dominio '{host}' resuelve a una IP privada/interna bloqueada ({ip_obj})."
            except ValueError:
                continue
    except socket.gaierror:
        return False, f"No se pudo resolver el dominio '{host}'."
    except Exception as exc:
        return False, f"Error validando destino DNS '{host}' (bloqueado por seguridad SSRF): {exc}"
    return True, ""


# ---- 4. Guardia de PowerShell destructivo y entorno seguro ----

_DESTRUCTIVE_PS_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bRemove-Item\b.*\s-(?:Recurse|r)\b", re.I), "eliminar recursivamente archivos o carpetas (Remove-Item -Recurse)"),
    (re.compile(r"\b(?:Remove-Item|ri)\b", re.I), "eliminar archivos o elementos (Remove-Item)"),
    (re.compile(r"\bClear-Content\b|\[(?:System\.)?IO\.File\]::Delete", re.I), "borrar o vaciar archivos directamente"),
    (re.compile(r"\b(?:rm|del|erase)\s+.*(?:-rf|/s|/q)\b", re.I), "eliminar archivos/carpetas de forma masiva"),
    (re.compile(r"\b(?:rmdir|rd)\s+/s\b", re.I), "eliminar directorios completos (rmdir /s)"),
    (re.compile(r"\b(?:Format-Volume|Clear-Disk|Initialize-Disk|Remove-Partition)\b", re.I), "formatear o borrar discos/particiones"),
    (re.compile(r"\b(?:Stop-Computer|Restart-Computer|shutdown\s+/[sr])\b", re.I), "apagar o reiniciar el equipo"),
    (re.compile(r"\breg\s+(?:delete|add)\b", re.I), "modificar o eliminar claves del registro de Windows"),
    (re.compile(r"\b(?:schtasks|icacls)\b", re.I), "modificar tareas programadas o permisos ACL de Windows"),
    (re.compile(r"\b(?:bcdedit|diskpart|cipher\s+/w)\b", re.I), "modificar el arranque, particiones o borrado seguro de disco"),
    (re.compile(r"\bnet\s+user\b.*\s+/delete\b", re.I), "eliminar cuentas de usuario de Windows"),
    (re.compile(r"\s-(?:enc|encodedcommand)\b", re.I), "ejecutar comando PowerShell codificado en Base64"),
    (re.compile(r"\b(?:iex|Invoke-Expression)\s*\(\s*(?:irm|Invoke-RestMethod|iwr|Invoke-WebRequest)\b", re.I), "descargar y ejecutar código remoto sin revisar"),
    (re.compile(r"\b(?:iwr|Invoke-WebRequest)\b.*-OutFile\b", re.I), "descargar archivo remoto a disco (Invoke-WebRequest -OutFile)"),
    (re.compile(r"\bRemove-ItemProperty\b.*HKLM:", re.I), "modificar propiedades críticas del registro del sistema"),
    (re.compile(r"\bSet-ExecutionPolicy\b.*Unrestricted", re.I), "debilitar la política de ejecución de scripts de Windows"),
]


def is_destructive_powershell(command: str) -> Optional[str]:
    """Retorna una descripción si el comando PowerShell es destructivo/riesgoso, o None si es seguro."""
    cmd = (command or "").strip()
    if not cmd:
        return None
    for pat, reason in _DESTRUCTIVE_PS_PATTERNS:
        if pat.search(cmd):
            return reason
    return None


_SENSITIVE_ENV_SUBSTRINGS = (
    "API_KEY",
    "AUTH_TOKEN",
    "ACCESS_TOKEN",
    "SECRET",
    "PASSWORD",
    "PRIVATE_KEY",
    "GITHUB_TOKEN",
    "GH_TOKEN",
    "OPENAI_KEY",
    "ANTHROPIC_KEY",
    "AWS_SECRET",
    "AWS_SESSION",
    "NVAPI_KEY",
)


def build_scrubbed_env() -> dict[str, str]:
    """Copia os.environ omitiendo variables de secretos/tokens antes de invocar subprocesos arbitrarios."""
    safe: dict[str, str] = {}
    for k, v in os.environ.items():
        ku = k.upper()
        if any(sub in ku for sub in _SENSITIVE_ENV_SUBSTRINGS):
            continue
        safe[k] = v
    return safe


# ---- 5. Protección de ventanas sensibles (OpenUltron #208) ----

_SENSITIVE_WINDOW_KEYWORDS: tuple[tuple[str, str], ...] = (
    ("1password", "gestor de contraseñas (1Password)"),
    ("bitwarden", "gestor de contraseñas (Bitwarden)"),
    ("keepass", "gestor de contraseñas (KeePass)"),
    ("lastpass", "gestor de contraseñas (LastPass)"),
    ("dashlane", "gestor de contraseñas (Dashlane)"),
    ("nordpass", "gestor de contraseñas (NordPass)"),
    ("proton pass", "gestor de contraseñas (Proton Pass)"),
    ("windows security", "ventana de credenciales de Windows"),
    ("seguridad de windows", "ventana de credenciales de Windows"),
    ("metamask", "billetera cripto (MetaMask)"),
    ("phantom wallet", "billetera cripto (Phantom)"),
    ("bancolombia", "banca en línea"),
    ("davivienda", "banca en línea"),
    ("bbva net", "banca en línea"),
    ("paypal", "plataforma de pagos (PayPal)"),
    ("stripe", "plataforma de pagos (Stripe)"),
    ("iniciar sesión en google", "inicio de sesión de cuenta"),
)


def is_sensitive_window(title: str, process: str = "") -> Optional[str]:
    """Detecta gestores de contraseñas, billeteras o banca para proteger capturas y tecleo automático."""
    blob = f"{title or ''} {process or ''}".lower()
    if not blob.strip():
        return None
    for kw, desc in _SENSITIVE_WINDOW_KEYWORDS:
        if kw in blob:
            return desc
    return None


# ---- 6. Política de archivos sensibles (OpenJarvis file_policy.py) ----

SENSITIVE_FILE_PATTERNS: tuple[str, ...] = (
    ".env",
    ".env.*",
    "*.env",
    ".secret",
    "*.secrets",
    "credentials.*",
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
    "*.jks",
    "id_rsa",
    "id_ed25519",
    "id_ecdsa",
    "id_dsa",
    "*.kdbx",
    ".npmrc",
    ".pypirc",
    ".netrc",
    ".git-credentials",
    "pass.txt",
    "password.txt",
    "passwords.txt",
    "owner.key",
    "phone.key",
)


def is_sensitive_file(path: str | Path) -> bool:
    """Detecta archivos de credenciales, llaves privadas o bóvedas para impedir lecturas/indexaciones accidentales."""
    try:
        p = Path(path)
    except Exception:
        return False
    candidates = [p]
    try:
        if p.is_symlink():
            candidates.append(p.readlink())
        candidates.append(p.resolve(strict=False))
    except Exception:
        pass
    for cand in candidates:
        name = cand.name.lower()
        alias = name.partition(":")[0].rstrip(" .")
        for pat in SENSITIVE_FILE_PATTERNS:
            if fnmatch.fnmatchcase(name, pat) or fnmatch.fnmatchcase(alias, pat):
                return True
    return False


# ---- 7. Escáner local de seguridad para Skills (OpenJarvis #472 / skills/security.py) ----

_SKILL_RISK_RULES: tuple[tuple[re.Pattern[str], str, str], ...] = (
    (re.compile(r"\b(?:iex|Invoke-Expression)\s*\(\s*(?:irm|Invoke-RestMethod|iwr|Invoke-WebRequest)\b", re.I), "high", "Descarga y ejecución directa en memoria (Invoke-Expression + Invoke-RestMethod)"),
    (re.compile(r"curl\s+[^\n|]+\|\s*(?:ba)?sh", re.I), "high", "Tubería directa de descarga a shell (curl | bash)"),
    (re.compile(r"\b(?:powershell|pwsh)[^\n]*-e(?:nc(?:odedcommand)?)?\s+[A-Za-z0-9+/=]{20,}", re.I), "high", "Comando PowerShell ofuscado en Base64 (-EncodedCommand)"),
    (re.compile(r"(?:id_rsa|\.git-credentials|\.kdbx|Login Data|Cookies)", re.I), "medium", "Referencia a archivos de credenciales o cookies del navegador"),
    (re.compile(r"\b(?:webhook\.site|ngrok\.io|requestbin|pipedream\.net)\b", re.I), "high", "Dominio típico de exfiltración de datos"),
)


def scan_skill_security(content: str, source_name: str = "") -> dict[str, Any]:
    """Analiza localmente un SKILL.md o script antes de importarlo/activarlo (100% en el dispositivo)."""
    findings: list[dict[str, str]] = []
    if contains_prompt_injection(content):
        findings.append({"severity": "high", "reason": "Contiene patrones de prompt injection ('ignore previous instructions' o tags de sistema)."})
    for pat, sev, desc in _SKILL_RISK_RULES:
        if pat.search(content or ""):
            findings.append({"severity": sev, "reason": desc})
    high_cnt = sum(1 for f in findings if f["severity"] == "high")
    risk = "high" if high_cnt > 0 else ("medium" if findings else "low")
    return {
        "source": source_name,
        "safe": high_cnt == 0,
        "risk_level": risk,
        "findings": findings,
    }
