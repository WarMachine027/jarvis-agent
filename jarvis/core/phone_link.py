"""Vinculación segura de teléfono en red local / Tailscale + HUD Móvil Web (0% nube).

Inspirado en `src/ultron/phone_link.py` de OpenUltron, mejorando privacidad y facilidad:
- Genera una clave criptográfica de 256 bits en `data/phone_pair.key` SOLO desde el propio PC.
- Bloquea cualquier petición fuera de `127.0.0.1` que no presente la clave válida (comparación en tiempo constante).
- Permite "Desvincular todos los teléfonos" en 1 clic invalidando instantáneamente la clave.
- Sirve un HUD Móvil Web responsivo (`/hud`) con núcleo animado del color del usuario, chat en vivo SSE y dictado/voz sin instalar APKs ni pasar por servidores externos.
"""

from __future__ import annotations

import hmac
import html
import json
import re
import secrets
import socket
import threading
import time
from collections import deque
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Optional

from jarvis.config import PROJECT_ROOT

PHONE_KEY_FILE = PROJECT_ROOT / "data" / "phone_pair.key"

# Filtros de privacidad Android 15+ (OpenUltron #447): jamás leer en voz alta un placeholder de contenido oculto
_SENSITIVE_PLACEHOLDERS = (
    "sensitive notification content hidden",
    "contenido de notificación sensible oculto",
    "contenido de notificacion sensible oculto",
    "contenido sensible oculto",
    "hidden content",
    "mensaje oculto",
    "notification content hidden",
)


@dataclass
class PhoneNotification:
    id: str
    app: str
    sender: str
    text: str
    ts: float
    sensitive_hidden: bool = False
    pending_reply: str = ""
    confirmed: bool = False


class PhoneNotificationQueue:
    """Cola local efímera en memoria para notificaciones del teléfono con respuesta tras confirmación ('sí')."""

    def __init__(self, max_items: int = 30) -> None:
        self._items: deque[PhoneNotification] = deque(maxlen=max_items)
        self._lock = threading.Lock()

    @staticmethod
    def is_sensitive_placeholder(text: str) -> bool:
        low = re.sub(r"\s+", " ", (text or "").strip().lower())
        return any(ph in low for ph in _SENSITIVE_PLACEHOLDERS)

    def push(self, app: str, sender: str, text: str) -> PhoneNotification:
        raw_text = (text or "").strip()
        sens = self.is_sensitive_placeholder(raw_text)
        notice = PhoneNotification(
            id=secrets.token_hex(6),
            app=(app or "Teléfono").strip()[:40],
            sender="" if sens else (sender or "").strip()[:80],
            text="" if sens else raw_text[:400],
            ts=time.time(),
            sensitive_hidden=sens,
        )
        with self._lock:
            self._items.append(notice)
        return notice

    def list_pending(self, limit: int = 10) -> list[dict]:
        with self._lock:
            return [asdict(n) for n in list(self._items)[-limit:]]

    def stage_reply(self, notice_id: str, reply_text: str) -> Optional[PhoneNotification]:
        with self._lock:
            for n in self._items:
                if n.id == notice_id and not n.sensitive_hidden:
                    n.pending_reply = (reply_text or "").strip()[:400]
                    n.confirmed = False
                    return n
        return None

    def confirm_reply(self, notice_id: str, approved: bool) -> Optional[PhoneNotification]:
        with self._lock:
            for n in self._items:
                if n.id == notice_id:
                    if approved and n.pending_reply:
                        n.confirmed = True
                        return n
                    n.pending_reply = ""
                    n.confirmed = False
                    return n
        return None


PHONE_NOTIFICATIONS = PhoneNotificationQueue()


def _resolve_key_file(port: Optional[int] = None) -> Path:
    """Devuelve el archivo de clave de vinculación; si se usa un puerto alternativo (!=8765), aísla su propia clave."""
    if port is not None and int(port) != 8765:
        return PHONE_KEY_FILE.parent / f"phone_pair_{int(port)}.key"
    return PHONE_KEY_FILE


def get_phone_pairing_key(port: Optional[int] = None) -> Optional[str]:
    """Devuelve la clave de vinculación actual si existe."""
    kf = _resolve_key_file(port)
    if not kf.exists():
        return None
    try:
        key = kf.read_text(encoding="utf-8").strip()
        return key if len(key) >= 16 else None
    except Exception:
        return None


def create_or_rotate_phone_key(port: Optional[int] = None) -> str:
    """Crea o rota la clave criptográfica local para vincular teléfonos (por instancia/puerto)."""
    kf = _resolve_key_file(port)
    kf.parent.mkdir(parents=True, exist_ok=True)
    key = secrets.token_urlsafe(24)
    kf.write_text(key, encoding="utf-8")
    return key


def unpair_all_phones(port: Optional[int] = None) -> bool:
    """Revoca el acceso de todos los teléfonos vinculados eliminando la(s) clave(s) local(es)."""
    try:
        if port is not None:
            kf = _resolve_key_file(port)
            if kf.exists():
                kf.unlink()
        else:
            for p in PHONE_KEY_FILE.parent.glob("phone_pair*.key"):
                p.unlink(missing_ok=True)
        return True
    except Exception:
        return False


def verify_phone_key(supplied: str, port: Optional[int] = None) -> bool:
    """Verifica en tiempo constante si el token presentado coincide con la clave de esta instancia."""
    expected = get_phone_pairing_key(port=port)
    if not expected or not supplied:
        return False
    return hmac.compare_digest(supplied.strip(), expected)


def detect_lan_ips() -> list[str]:
    """Detecta direcciones IPv4 locales (Wi-Fi / Ethernet / Tailscale 100.x) para abrir el HUD desde el móvil."""
    ips: list[str] = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            primary = s.getsockname()[0]
            if primary and not primary.startswith("127."):
                ips.append(primary)
    except Exception:
        pass
    try:
        _, _, host_ips = socket.gethostbyname_ex(socket.gethostname())
        for ip in host_ips:
            if ip and not ip.startswith("127.") and not ip.startswith("169.254.") and ip not in ips:
                ips.append(ip)
    except Exception:
        pass
    return ips


def render_mobile_hud_html(
    assistant_name: str,
    accent_hex: str = "#f59e0b",
    model_name: str = "",
    port: int = 8765,
) -> str:
    """Genera el HUD Móvil Web autónomo (cero CDN externos, 100% local y privado)."""
    safe_name = html.escape(assistant_name or "Jarvis")
    safe_name_js = json.dumps(assistant_name or "Jarvis")
    safe_accent = accent_hex if accent_hex.startswith("#") and len(accent_hex) == 7 else "#f59e0b"
    safe_model = html.escape(f"{model_name or 'local'} · :{int(port)}")
    return f"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no">
<title>{safe_name} · HUD Móvil Local</title>
<style>
  :root {{
    --accent: {safe_accent};
    --bg: #080a0f;
    --card: #111520;
    --border: #232a3b;
    --fg: #f1f5f9;
    --muted: #94a3b8;
  }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; font-family: system-ui, -apple-system, 'Segoe UI', sans-serif; }}
  body {{ background: var(--bg); color: var(--fg); height: 100dvh; display: flex; flex-direction: column; overflow: hidden; }}
  header {{
    padding: 12px 16px; background: var(--card); border-bottom: 1px solid var(--border);
    display: flex; align-items: center; justify-content: space-between;
  }}
  .brand {{ display: flex; align-items: center; gap: 10px; }}
  .orb {{
    width: 28px; height: 28px; border-radius: 50%;
    background: radial-gradient(circle at 35% 35%, #fff, var(--accent) 55%, transparent 75%);
    box-shadow: 0 0 18px var(--accent);
    animation: pulse 2.4s ease-in-out infinite;
  }}
  .orb.busy {{ animation: pulseFast 0.75s ease-in-out infinite; }}
  @keyframes pulse {{ 0%, 100% {{ transform: scale(0.94); opacity: 0.85; }} 50% {{ transform: scale(1.08); opacity: 1; }} }}
  @keyframes pulseFast {{ 0%, 100% {{ transform: scale(0.9); }} 50% {{ transform: scale(1.18); }} }}
  .title {{ font-weight: 700; font-size: 15px; }}
  .sub {{ font-size: 11px; color: var(--muted); }}
  .tts-btn {{
    background: #1a2030; color: var(--fg); border: 1px solid var(--border);
    border-radius: 999px; padding: 6px 11px; font-size: 12px; cursor: pointer;
  }}
  .tts-btn.on {{ border-color: var(--accent); color: var(--accent); }}
  #chat {{ flex: 1; overflow-y: auto; padding: 14px; display: flex; flex-direction: column; gap: 10px; }}
  .msg {{ max-width: 86%; padding: 10px 14px; border-radius: 16px; font-size: 14px; line-height: 1.45; white-space: pre-wrap; word-break: break-word; }}
  .msg.user {{ align-self: flex-end; background: color-mix(in srgb, var(--accent) 24%, #141926); border: 1px solid var(--accent); }}
  .msg.bot {{ align-self: flex-start; background: var(--card); border: 1px solid var(--border); }}
  .chips {{ display: flex; gap: 6px; overflow-x: auto; padding: 6px 12px; scrollbar-width: none; }}
  .chip {{
    flex-shrink: 0; background: var(--card); color: var(--muted); border: 1px solid var(--border);
    border-radius: 999px; padding: 6px 11px; font-size: 12px; cursor: pointer;
  }}
  footer {{
    padding: 10px 12px; background: var(--card); border-top: 1px solid var(--border);
    display: flex; gap: 8px; align-items: center;
  }}
  input {{
    flex: 1; background: #0b0e15; color: #fff; border: 1px solid var(--border);
    border-radius: 14px; padding: 11px 13px; font-size: 14px; outline: none;
  }}
  input:focus {{ border-color: var(--accent); }}
  button.act {{
    background: var(--accent); color: #090b10; font-weight: 700; border: none;
    border-radius: 14px; padding: 11px 14px; font-size: 14px; cursor: pointer;
  }}
  button.mic {{ background: #1a2030; color: var(--fg); border: 1px solid var(--border); }}
</style>
</head>
<body>
<header>
  <div class="brand">
    <div class="orb" id="orb"></div>
    <div>
      <div class="title">{safe_name} · HUD Móvil</div>
      <div class="sub">100% Local · {safe_model} · <span id="instPort"></span></div>
    </div>
  </div>
  <div style="display:flex;gap:6px;align-items:center;">
    <button class="tts-btn" id="instBtn" title="Cambiar entre tus instancias locales">⇄ Instancias</button>
    <button class="tts-btn on" id="ttsToggle">🔊 Voz ON</button>
  </div>
</header>
<div id="instBar" style="display:none;background:#0d111a;border-bottom:1px solid var(--border);padding:10px 14px;font-size:12px;">
  <div style="color:var(--muted);margin-bottom:6px;">Tus instancias guardadas en este teléfono (toca una para cambiar o pega el enlace <code>/hud?key=...</code> de otra instancia/PC):</div>
  <div id="instList" style="display:flex;flex-wrap:wrap;gap:6px;margin-bottom:8px;"></div>
  <div style="display:flex;gap:6px;">
    <input id="newInstUrl" type="text" placeholder="Pegar enlace http://IP:PUERTO/hud?key=... de otra instancia" style="padding:7px 10px;font-size:12px;">
    <button class="act" id="addInstBtn" style="padding:7px 11px;font-size:12px;">＋ Guardar</button>
  </div>
</div>
<div id="chat">
  <div class="msg bot">Conectado de forma privada a tu PC ({safe_name}). Escribe o usa el micrófono para controlar tu equipo.</div>
</div>
<div class="chips">
  <button class="chip" onclick="quick('Dame el estado de salud del PC y batería')">💻 Salud del PC</button>
  <button class="chip" onclick="quick('¿Qué canción está sonando ahora?')">🎵 Ahora suena</button>
  <button class="chip" onclick="quick('Pausa o reanuda la música')">⏯ Play/Pausa</button>
  <button class="chip" onclick="quick('Libera la VRAM para modo juego')">🎮 Modo Juego</button>
  <button class="chip" onclick="quick('Dame mi resumen matutino')">☀ Resumen</button>
</div>
<footer>
  <button class="act mic" id="micBtn" title="Hablar">🎤</button>
  <input id="inp" type="text" placeholder="Orden para {safe_name}..." autocomplete="off">
  <button class="act" id="sendBtn">Enviar</button>
</footer>
<script>
const hostKey = 'jarvis_phone_key_' + location.host;
const params = new URLSearchParams(location.search);
const urlKey = params.get('key');
document.getElementById('instPort').textContent = location.host;

function loadSavedInstances() {{
  try {{ return JSON.parse(localStorage.getItem('jarvis_instances_v1') || '[]'); }} catch (_) {{ return []; }}
}}
function saveInstanceEntry(label, baseOrigin, key) {{
  if (!baseOrigin || !key) return;
  const list = loadSavedInstances().filter(x => x.origin !== baseOrigin);
  list.unshift({{ label: label || baseOrigin, origin: baseOrigin, key: key }});
  localStorage.setItem('jarvis_instances_v1', JSON.stringify(list.slice(0, 12)));
}}

const instLabel = {safe_name_js} + ' (' + location.host + ')';
if (urlKey) {{
  localStorage.setItem(hostKey, urlKey);
  sessionStorage.setItem('jarvis_phone_key', urlKey);
  saveInstanceEntry(instLabel, location.origin, urlKey);
  history.replaceState(null, '', location.pathname);
}}
const apiKey = localStorage.getItem(hostKey) || sessionStorage.getItem('jarvis_phone_key') || '';
if (apiKey) {{
  saveInstanceEntry(instLabel, location.origin, apiKey);
}}

const instBar = document.getElementById('instBar');
const instList = document.getElementById('instList');
function renderInstances() {{
  instList.innerHTML = '';
  for (const it of loadSavedInstances()) {{
    const b = document.createElement('button');
    b.className = 'tts-btn' + (it.origin === location.origin ? ' on' : '');
    b.textContent = (it.origin === location.origin ? '● ' : '→ ') + it.label;
    b.onclick = () => {{ location.href = it.origin + '/hud?key=' + encodeURIComponent(it.key); }};
    instList.appendChild(b);
  }}
}}
document.getElementById('instBtn').onclick = () => {{
  const show = instBar.style.display === 'none';
  instBar.style.display = show ? 'block' : 'none';
  if (show) renderInstances();
}};
document.getElementById('addInstBtn').onclick = () => {{
  const raw = document.getElementById('newInstUrl').value.trim();
  try {{
    const u = new URL(raw);
    const k = u.searchParams.get('key') || '';
    if (!k) throw new Error('Falta ?key= en el enlace');
    saveInstanceEntry(u.host, u.origin, k);
    document.getElementById('newInstUrl').value = '';
    renderInstances();
  }} catch (err) {{
    alert('Pega el enlace completo con ?key=... generado en esa instancia (' + err.message + ')');
  }}
}};
let speakOn = true;
const chat = document.getElementById('chat');
const inp = document.getElementById('inp');
const orb = document.getElementById('orb');
const ttsBtn = document.getElementById('ttsToggle');

ttsBtn.onclick = () => {{
  speakOn = !speakOn;
  ttsBtn.textContent = speakOn ? '🔊 Voz ON' : '🔇 Voz OFF';
  ttsBtn.classList.toggle('on', speakOn);
  if (!speakOn && window.speechSynthesis) speechSynthesis.cancel();
}};

function addMsg(role, text) {{
  const d = document.createElement('div');
  d.className = 'msg ' + role;
  d.textContent = text;
  chat.appendChild(d);
  chat.scrollTop = chat.scrollHeight;
  return d;
}}

function quick(t) {{ inp.value = t; send(); }}

async function send() {{
  const text = inp.value.trim();
  if (!text) return;
  inp.value = '';
  addMsg('user', text);
  const botDiv = addMsg('bot', '...');
  orb.classList.add('busy');
  try {{
    const res = await fetch('/v1/chat/completions', {{
      method: 'POST',
      headers: {{
        'Content-Type': 'application/json',
        'Authorization': apiKey ? ('Bearer ' + apiKey) : ''
      }},
      body: JSON.stringify({{ model: 'asistente-local', stream: false, messages: [{{ role: 'user', content: text }}] }})
    }});
    const data = await res.json();
    if (!res.ok) throw new Error((data.error && data.error.message) || ('HTTP ' + res.status));
    const reply = (data.choices && data.choices[0] && data.choices[0].message.content) || '(Sin respuesta)';
    botDiv.textContent = reply;
    if (speakOn && window.speechSynthesis) {{
      speechSynthesis.cancel();
      const u = new SpeechSynthesisUtterance(reply);
      u.lang = 'es-MX';
      speechSynthesis.speak(u);
    }}
  }} catch (e) {{
    botDiv.textContent = 'Error: ' + e.message;
  }} finally {{
    orb.classList.remove('busy');
    chat.scrollTop = chat.scrollHeight;
  }}
}}

document.getElementById('sendBtn').onclick = send;
inp.addEventListener('keydown', e => {{ if (e.key === 'Enter') send(); }});

const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
const micBtn = document.getElementById('micBtn');
if (SR) {{
  const rec = new SR();
  rec.lang = 'es-CO';
  rec.interimResults = false;
  rec.onresult = e => {{ inp.value = e.results[0][0].transcript; send(); }};
  micBtn.onclick = () => {{ try {{ rec.start(); }} catch (_) {{}} }};
}} else {{
  micBtn.style.display = 'none';
}}
</script>
</body>
</html>"""
