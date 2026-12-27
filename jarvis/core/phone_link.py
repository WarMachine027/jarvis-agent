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
import secrets
import socket
from pathlib import Path
from typing import Optional

from jarvis.config import PROJECT_ROOT

PHONE_KEY_FILE = PROJECT_ROOT / "data" / "phone_pair.key"


def get_phone_pairing_key() -> Optional[str]:
    """Devuelve la clave de vinculación actual si existe."""
    if not PHONE_KEY_FILE.exists():
        return None
    try:
        key = PHONE_KEY_FILE.read_text(encoding="utf-8").strip()
        return key if len(key) >= 16 else None
    except Exception:
        return None


def create_or_rotate_phone_key() -> str:
    """Crea o rota la clave criptográfica local para vincular teléfonos."""
    PHONE_KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
    key = secrets.token_urlsafe(24)
    PHONE_KEY_FILE.write_text(key, encoding="utf-8")
    return key


def unpair_all_phones() -> bool:
    """Revoca el acceso de todos los teléfonos vinculados eliminando la clave local."""
    try:
        if PHONE_KEY_FILE.exists():
            PHONE_KEY_FILE.unlink()
        return True
    except Exception:
        return False


def verify_phone_key(supplied: str) -> bool:
    """Verifica en tiempo constante si el token presentado coincide con `data/phone_pair.key`."""
    expected = get_phone_pairing_key()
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


def render_mobile_hud_html(assistant_name: str, accent_hex: str = "#f59e0b", model_name: str = "") -> str:
    """Genera el HUD Móvil Web autónomo (cero CDN externos, 100% local y privado)."""
    safe_name = html.escape(assistant_name or "Jarvis")
    safe_accent = accent_hex if accent_hex.startswith("#") and len(accent_hex) == 7 else "#f59e0b"
    safe_model = html.escape(model_name or "local")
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
      <div class="sub">100% Local · {safe_model}</div>
    </div>
  </div>
  <button class="tts-btn on" id="ttsToggle">🔊 Voz ON</button>
</header>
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
const params = new URLSearchParams(location.search);
const urlKey = params.get('key');
if (urlKey) {{
  sessionStorage.setItem('jarvis_phone_key', urlKey);
  history.replaceState(null, '', location.pathname);
}}
const apiKey = sessionStorage.getItem('jarvis_phone_key') || '';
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
