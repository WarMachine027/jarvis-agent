"""Conectores locales sin cuenta/clave (Clima Open-Meteo, RSS/Atom, Calendario .ics, Morning Brief y puente Telegram opt-in).

Inspirado en `connectors/` y `agents/morning_digest.py` de Stanford OpenJarvis y `morning_brief` de OpenUltron:
- 0 claves API para clima (Open-Meteo), titulares RSS y calendarios `.ics` locales o URL privada.
- Todos los accesos HTTP pasan por protección SSRF (`validate_public_url`).
- Puente opcional de Telegram 100% controlado por el usuario (desactivado por defecto, token en variable de entorno y lista blanca de `allowed_chat_ids`).
"""

from __future__ import annotations

import logging
import os
import re
import threading
import time
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import quote_plus, urljoin

import httpx

from jarvis.core.redact import redact_secrets, validate_public_url
from jarvis.tools.pc_care import list_reminders, pc_system_health
from jarvis.tools.registry import ToolRegistry, ToolResult, ToolSpec

logger = logging.getLogger(__name__)


def _safe_http_get(url: str, timeout: float = 12.0, max_bytes: int = 2 * 1024 * 1024, headers: Optional[dict[str, str]] = None) -> bytes:
    """Descarga HTTP/HTTPS con verificación SSRF en cada salto de redirección y límite de bytes."""
    ok_u, reason = validate_public_url(url, resolve_dns=True)
    if not ok_u:
        raise ValueError(f"URL bloqueada por seguridad SSRF: {reason}")
    current = url
    with httpx.Client(headers=headers or {"User-Agent": "Mozilla/5.0"}, timeout=timeout, follow_redirects=False) as client:
        for _ in range(6):
            with client.stream("GET", current) as resp:
                if resp.status_code in (301, 302, 303, 307, 308):
                    loc = (resp.headers.get("location") or "").strip()
                    if not loc:
                        break
                    nxt = urljoin(current, loc)
                    ok_hop, reason_hop = validate_public_url(nxt, resolve_dns=True)
                    if not ok_hop:
                        raise ValueError(f"Redirección bloqueada por seguridad SSRF: {reason_hop}")
                    current = nxt
                    continue
                resp.raise_for_status()
                chunks: list[bytes] = []
                total = 0
                for chunk in resp.iter_bytes():
                    total += len(chunk)
                    if total > max_bytes:
                        raise ValueError(f"La respuesta excede el límite seguro de {max_bytes // 1024} KB.")
                    chunks.append(chunk)
                return b"".join(chunks)
    raise ValueError("Demasiadas redirecciones HTTP.")

_WMO_ES = {
    0: "despejado", 1: "mayormente despejado", 2: "parcialmente nublado", 3: "nublado",
    45: "niebla", 48: "niebla helada", 51: "llovizna ligera", 53: "llovizna", 55: "llovizna intensa",
    61: "lluvia ligera", 63: "lluvia moderada", 65: "lluvia fuerte", 71: "nevada ligera",
    80: "chubascos ligeros", 81: "chubascos", 82: "chubascos fuertes", 95: "tormenta eléctrica",
}


def weather_forecast(city: str = "", default_city: str = "Bogotá") -> ToolResult:
    """Consulta el clima actual y pronóstico usando Open-Meteo (sin API key ni cuenta)."""
    target_city = (city or default_city or "Bogotá").strip()
    try:
        geo = httpx.get(
            "https://geocoding-api.open-meteo.com/v1/search",
            params={"name": target_city, "count": 1, "language": "es", "format": "json"},
            timeout=10.0,
        )
        geo.raise_for_status()
        results = geo.json().get("results") or []
        if not results:
            return ToolResult(ok=False, output=f"No encontré coordenadas para la ciudad '{target_city}'.")
        loc = results[0]
        lat, lon = loc["latitude"], loc["longitude"]
        resolved_name = f"{loc.get('name', target_city)}, {loc.get('country', '')}".strip(", ")

        wx = httpx.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": lat,
                "longitude": lon,
                "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m",
                "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max",
                "timezone": "auto",
                "forecast_days": 2,
            },
            timeout=10.0,
        )
        wx.raise_for_status()
        data = wx.json()
        cur = data.get("current") or {}
        daily = data.get("daily") or {}
        code = int(cur.get("weather_code") or 0)
        return ToolResult(
            ok=True,
            output={
                "city": resolved_name,
                "temp_c": cur.get("temperature_2m"),
                "feels_like_c": cur.get("apparent_temperature"),
                "humidity_pct": cur.get("relative_humidity_2m"),
                "wind_kmh": cur.get("wind_speed_10m"),
                "condition": _WMO_ES.get(code, f"código {code}"),
                "today_max_c": (daily.get("temperature_2m_max") or [None])[0],
                "today_min_c": (daily.get("temperature_2m_min") or [None])[0],
                "rain_prob_pct": (daily.get("precipitation_probability_max") or [None])[0],
            },
        )
    except Exception as exc:
        return ToolResult(ok=False, output=f"No pude obtener el clima de '{target_city}': {exc}")


def news_briefing(topic_or_rss_url: str = "", max_items: int = 6) -> ToolResult:
    """Obtiene titulares recientes vía RSS/Atom (sin API keys) con validación SSRF."""
    q = (topic_or_rss_url or "").strip()
    if q.startswith(("http://", "https://")):
        feed_url = q
    elif q:
        feed_url = f"https://news.google.com/rss/search?q={quote_plus(q)}&hl=es-419&gl=CO&ceid=CO:es-419"
    else:
        feed_url = "https://news.google.com/rss?hl=es-419&gl=CO&ceid=CO:es-419"

    ok_url, reason = validate_public_url(feed_url, resolve_dns=True)
    if not ok_url:
        return ToolResult(ok=False, output=f"Feed RSS bloqueado por seguridad SSRF: {reason}")

    try:
        raw_bytes = _safe_http_get(feed_url, timeout=12.0, headers={"User-Agent": "Mozilla/5.0"})
        root = ET.fromstring(raw_bytes)
        items: list[dict[str, str]] = []
        limit = max(1, min(15, int(max_items)))

        # RSS 2.0 (<item>) o Atom (<entry>)
        for elem in root.iter():
            tag = elem.tag.rsplit("}", 1)[-1].lower()
            if tag not in ("item", "entry"):
                continue
            title = ""
            link = ""
            pub = ""
            for child in elem:
                ctag = child.tag.rsplit("}", 1)[-1].lower()
                if ctag == "title" and child.text:
                    title = child.text.strip()
                elif ctag == "link":
                    link = (child.text or child.attrib.get("href") or "").strip()
                elif ctag in ("pubdate", "published", "updated") and child.text:
                    raw_pub = child.text.strip()
                    # OpenJarvis #1563: normalizar fechas RSS/Atom a UTC ISO consistente
                    try:
                        from email.utils import parsedate_to_datetime
                        from datetime import timezone
                        dt = parsedate_to_datetime(raw_pub)
                        if dt.tzinfo is None:
                            dt = dt.replace(tzinfo=timezone.utc)
                        pub = dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
                    except Exception:
                        pub = raw_pub
            if title:
                items.append({"title": title, "url": link, "published": pub})
                if len(items) >= limit:
                    break
        return ToolResult(ok=True, output={"feed": feed_url, "count": len(items), "headlines": items})
    except Exception as exc:
        return ToolResult(ok=False, output=f"Error leyendo titulares RSS: {exc}")


def parse_ics_events(ics_text: str, start_day: date, num_days: int = 2) -> list[dict[str, str]]:
    """Parser ligero de eventos VEVENT en formato iCalendar (.ics) sin librerías externas."""
    unfolded = re.sub(r"\r?\n[ \t]", "", ics_text or "")
    end_day = start_day + timedelta(days=max(1, num_days))
    events: list[dict[str, str]] = []

    for block in re.findall(r"BEGIN:VEVENT(.*?)END:VEVENT", unfolded, flags=re.S | re.I):
        summary = ""
        dtstart = ""
        location = ""
        for line in block.splitlines():
            if ":" not in line:
                continue
            k, v = line.split(":", 1)
            ku = k.split(";", 1)[0].strip().upper()
            val = v.strip()
            if ku == "SUMMARY":
                summary = val
            elif ku == "DTSTART":
                dtstart = val
            elif ku == "LOCATION":
                location = val
        if not summary or not dtstart:
            continue
        m_dt = re.match(r"^(\d{4})(\d{2})(\d{2})(?:T(\d{2})(\d{2}))?", dtstart)
        if not m_dt:
            continue
        ev_date = date(int(m_dt.group(1)), int(m_dt.group(2)), int(m_dt.group(3)))
        if start_day <= ev_date < end_day:
            hhmm = f"{m_dt.group(4)}:{m_dt.group(5)}" if m_dt.group(4) else "Todo el día"
            events.append({"date": ev_date.isoformat(), "time": hhmm, "title": summary, "location": location})

    events.sort(key=lambda e: (e["date"], e["time"]))
    return events


def calendar_ics_events(ics_source: str = "", day: str = "today", days: int = 2) -> ToolResult:
    """Lee eventos del calendario del usuario desde un archivo `.ics` local o su URL iCal privada."""
    src = (ics_source or "").strip()
    if not src:
        return ToolResult(
            ok=False,
            output="No hay archivo o URL `.ics` configurado. Configúralo en la pestaña Sistema / Conectores o pasa la ruta.",
        )

    today = date.today()
    d_low = (day or "today").strip().lower()
    if d_low in ("tomorrow", "mañana", "manana"):
        start_d = today + timedelta(days=1)
    elif re.match(r"^\d{4}-\d{2}-\d{2}$", d_low):
        start_d = date.fromisoformat(d_low)
    else:
        start_d = today

    try:
        if src.startswith(("http://", "https://")):
            raw_ics = _safe_http_get(src, timeout=12.0).decode("utf-8", errors="replace")
        else:
            p = Path(src).expanduser()
            if not p.exists():
                return ToolResult(ok=False, output=f"No existe el archivo .ics local: {p}")
            raw_ics = p.read_text(encoding="utf-8", errors="replace")

        evs = parse_ics_events(raw_ics, start_day=start_d, num_days=max(1, min(14, int(days))))
        return ToolResult(ok=True, output={"start_date": start_d.isoformat(), "count": len(evs), "events": evs})
    except Exception as exc:
        return ToolResult(ok=False, output=f"Error leyendo calendario .ics: {exc}")


def morning_brief(city: str = "", default_city: str = "Bogotá", ics_source: str = "") -> ToolResult:
    """Recopila en una sola llamada local todo el Resumen del Día (fecha, clima, calendario .ics, recordatorios, titulares y PC)."""
    now = datetime.now()
    wx = weather_forecast(city=city, default_city=default_city)
    rems = list_reminders()
    news = news_briefing("", max_items=4)
    health = pc_system_health()
    cal_out: Any = "No configurado"
    if (ics_source or "").strip():
        cal = calendar_ics_events(ics_source=ics_source, day="today", days=1)
        cal_out = cal.output if cal.ok else str(cal.output)

    return ToolResult(
        ok=True,
        output={
            "datetime": now.strftime("%Y-%m-%d %H:%M (%A)"),
            "weather": wx.output if wx.ok else None,
            "calendar_today": cal_out,
            "pending_reminders": (rems.output or {}).get("reminders", []),
            "top_headlines": (news.output or {}).get("headlines", []) if news.ok else [],
            "pc_health": {
                "cpu_percent": (health.output or {}).get("cpu_percent"),
                "ram_percent": (health.output or {}).get("ram_percent"),
                "disk_free_gb": (health.output or {}).get("disk_free_gb"),
                "battery": (health.output or {}).get("battery"),
            },
        },
    )


class LocalTelegramBridge:
    """Puente opcional de Telegram por long-polling local (0 puertos abiertos, solo responde a `allowed_chat_ids`)."""

    def __init__(
        self,
        bot_token_env: str,
        allowed_chat_ids: list[str],
        on_message: Callable[[str], str],
    ) -> None:
        self.bot_token_env = (bot_token_env or "JARVIS_TELEGRAM_BOT_TOKEN").strip()
        self.allowed_chat_ids = {str(x).strip() for x in allowed_chat_ids if str(x).strip()}
        self.on_message = on_message
        self._stop_ev = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._offset = 0

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> tuple[bool, str]:
        if self.is_running:
            return True, "Puente Telegram ya activo"
        token = os.environ.get(self.bot_token_env, "").strip()
        if not token:
            return False, f"Variable de entorno '{self.bot_token_env}' vacía"
        if not self.allowed_chat_ids:
            return False, "Debes definir al menos tu Chat ID en `allowed_chat_ids` por seguridad"
        self._stop_ev.clear()
        self._thread = threading.Thread(target=self._poll_loop, args=(token,), name="JarvisTelegramBridge", daemon=True)
        self._thread.start()
        return True, f"Telegram activo para {len(self.allowed_chat_ids)} chat(s) autorizado(s)"

    def stop(self) -> None:
        self._stop_ev.set()
        t = self._thread
        self._thread = None
        if t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=2.0)

    def _poll_loop(self, token: str) -> None:
        logging.getLogger("httpx").setLevel(logging.WARNING)
        base = f"https://api.telegram.org/bot{token}"
        with httpx.Client(timeout=22.0) as client:
            while not self._stop_ev.is_set():
                try:
                    r = client.get(
                        f"{base}/getUpdates",
                        params={"offset": self._offset, "timeout": 15},
                    )
                    if r.status_code != 200:
                        self._stop_ev.wait(5.0)
                        continue
                    for upd in r.json().get("result") or []:
                        self._offset = max(self._offset, int(upd.get("update_id", 0)) + 1)
                        msg = upd.get("message") or {}
                        chat_id = str((msg.get("chat") or {}).get("id") or "")
                        text = (msg.get("text") or "").strip()
                        if not text or chat_id not in self.allowed_chat_ids:
                            continue
                        reply = redact_secrets(self.on_message(text) or "Listo.")
                        client.post(
                            f"{base}/sendMessage",
                            json={"chat_id": chat_id, "text": reply[:3900]},
                            timeout=12.0,
                        )
                except Exception as exc:
                    logger.debug("Error en polling Telegram: %s", redact_secrets(str(exc)))
                    self._stop_ev.wait(4.0)


def register_local_connector_tools(
    registry: ToolRegistry,
    get_home_city: Callable[[], str],
    get_ics_source: Callable[[], str],
) -> None:
    registry.register(
        ToolSpec(
            name="weather_forecast",
            description="Consulta el clima actual y pronóstico de cualquier ciudad sin requerir API key (Open-Meteo).",
            parameters={
                "type": "object",
                "properties": {"city": {"type": "string", "description": "Ciudad (vacío = ciudad del usuario)."}},
                "required": [],
            },
            handler=lambda city="": weather_forecast(city=city, default_city=get_home_city()),
        )
    )
    registry.register(
        ToolSpec(
            name="news_briefing",
            description="Obtiene titulares recientes de noticias por tema o URL RSS/Atom.",
            parameters={
                "type": "object",
                "properties": {
                    "topic_or_rss_url": {"type": "string", "description": "Tema a buscar o URL de feed RSS (vacío = titulares del día)."},
                    "max_items": {"type": "integer", "description": "Cantidad de titulares (predeterminado 6)."},
                },
                "required": [],
            },
            handler=news_briefing,
        )
    )
    registry.register(
        ToolSpec(
            name="calendar_ics_events",
            description="Consulta los eventos del calendario del usuario desde su archivo o URL `.ics` configurada.",
            parameters={
                "type": "object",
                "properties": {
                    "day": {"type": "string", "description": "'today', 'tomorrow' o 'YYYY-MM-DD'."},
                    "days": {"type": "integer", "description": "Días a consultar (predeterminado 2)."},
                },
                "required": [],
            },
            handler=lambda day="today", days=2: calendar_ics_events(ics_source=get_ics_source(), day=day, days=days),
        )
    )
    registry.register(
        ToolSpec(
            name="morning_brief",
            description="Genera todos los datos del Resumen Matutino (clima, eventos de hoy, recordatorios, noticias y salud del PC).",
            parameters={
                "type": "object",
                "properties": {"city": {"type": "string", "description": "Ciudad opcional."}},
                "required": [],
            },
            handler=lambda city="": morning_brief(city=city, default_city=get_home_city(), ics_source=get_ics_source()),
        )
    )
