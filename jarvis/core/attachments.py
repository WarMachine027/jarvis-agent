"""Procesamiento local de archivos adjuntos multimodales (imágenes, videos, documentos, código y binarios)."""

from __future__ import annotations

import base64
import io
import logging
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Optional

from PIL import Image

logger = logging.getLogger(__name__)

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff"}
VIDEO_EXTS = {".mp4", ".mkv", ".avi", ".mov", ".webm", ".wmv", ".m4v"}
AUDIO_EXTS = {".mp3", ".wav", ".ogg", ".m4a", ".flac", ".opus", ".aac"}
TEXT_EXTS = {
    ".txt", ".md", ".csv", ".tsv", ".json", ".yaml", ".yml", ".xml", ".html", ".htm",
    ".css", ".js", ".ts", ".tsx", ".jsx", ".py", ".pyw", ".c", ".cpp", ".cc", ".h", ".hpp",
    ".ino", ".java", ".cs", ".go", ".rs", ".sql", ".sh", ".ps1", ".bat", ".cmd", ".vbs",
    ".log", ".ini", ".cfg", ".toml", ".env", ".gitignore", ".dockerfile", ".tex", ".rst",
}

MAX_TEXT_CHARS = 14000
MAX_IMAGE_SIDE = 1280
MAX_VIDEO_FRAMES = 5
MAX_VIDEO_SIDE = 960


@dataclass
class PreparedAttachments:
    context_text: str = ""
    images_b64: list[str] = field(default_factory=list)
    summaries: list[str] = field(default_factory=list)


def _human_size(num_bytes: int) -> str:
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024.0 or unit == "GB":
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024.0
    return f"{num_bytes} B"


def _encode_pil_jpeg_b64(img: Image.Image, max_side: int) -> tuple[str, int, int]:
    rgb = img.convert("RGB")
    w, h = rgb.size
    if max(w, h) > max_side:
        scale = max_side / float(max(w, h))
        rgb = rgb.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.LANCZOS)
    buf = io.BytesIO()
    rgb.save(buf, format="JPEG", quality=85, optimize=True)
    return base64.b64encode(buf.getvalue()).decode("ascii"), w, h


def _process_image(path: Path, allow_vision: bool = True) -> tuple[str, list[str], str]:
    with Image.open(path) as img:
        b64, w, h = _encode_pil_jpeg_b64(img, MAX_IMAGE_SIDE)
    size_str = _human_size(path.stat().st_size)
    if not allow_vision:
        ocr_txt = ""
        try:
            from jarvis.tools.desktop import _run_windows_ocr

            ocr_txt = _run_windows_ocr(path)
        except Exception:
            pass
        body = ocr_txt if ocr_txt else "(No se detectó texto legible con OCR local en la imagen.)"
        ctx = (
            f"[IMAGEN ADJUNTA (Modo OCR — el modelo actual no tiene visión nativa): {path.name} | {w}x{h}px | {size_str} | Ruta: {path}]\n"
            f"Texto extraído por OCR local de Windows 11:\n{body}"
        )
        return ctx, [], f"🖼 {path.name} (OCR)"
    ctx = (
        f"[IMAGEN ADJUNTA: {path.name} | {w}x{h}px | {size_str} | Ruta: {path}]\n"
        "La imagen ya está adjunta visualmente en este mensaje. Analízala directamente."
    )
    return ctx, [b64], f"🖼 {path.name} ({w}x{h})"


def _process_video(path: Path, allow_vision: bool = True) -> tuple[str, list[str], str]:
    size_str = _human_size(path.stat().st_size)
    frames_b64: list[str] = []
    meta_parts: list[str] = []
    try:
        import av  # type: ignore

        with av.open(str(path)) as container:
            vstream = next((s for s in container.streams if s.type == "video"), None)
            duration_sec = 0.0
            if container.duration:
                duration_sec = container.duration / 1_000_000.0
            elif vstream and vstream.duration and vstream.time_base:
                duration_sec = float(vstream.duration * vstream.time_base)

            if vstream is not None:
                meta_parts.append(f"{vstream.width}x{vstream.height}")
                if vstream.average_rate:
                    meta_parts.append(f"{float(vstream.average_rate):.1f} fps")
            if duration_sec > 0:
                meta_parts.append(f"{duration_sec:.1f}s")

            # Extraer fotogramas espaciados uniformemente (solo si el modelo soporta visión)
            if vstream is not None and allow_vision:
                if duration_sec > 1.0:
                    timestamps = [
                        duration_sec * (i + 0.5) / MAX_VIDEO_FRAMES
                        for i in range(MAX_VIDEO_FRAMES)
                    ]
                    for ts in timestamps:
                        try:
                            target_pts = int(ts * 1_000_000)
                            container.seek(target_pts, any_frame=False, backward=True)
                            for frame in container.decode(vstream):
                                b64, _, _ = _encode_pil_jpeg_b64(frame.to_image(), MAX_VIDEO_SIDE)
                                frames_b64.append(b64)
                                break
                        except Exception:
                            continue
                else:
                    for idx, frame in enumerate(container.decode(vstream)):
                        if idx % 10 == 0:
                            b64, _, _ = _encode_pil_jpeg_b64(frame.to_image(), MAX_VIDEO_SIDE)
                            frames_b64.append(b64)
                            if len(frames_b64) >= MAX_VIDEO_FRAMES:
                                break
    except Exception as exc:
        logger.warning("No se pudieron extraer fotogramas de %s: %s", path, exc)

    meta_str = " | ".join(meta_parts) if meta_parts else "video"
    if not allow_vision:
        ctx = (
            f"[VIDEO ADJUNTO (Modelo actual sin visión nativa): {path.name} | {meta_str} | {size_str} | Ruta: {path}]\n"
            "El modelo actual es de solo texto, por lo que solo se incluyen los metadatos del video."
        )
        return ctx, [], f"🎬 {path.name} (meta)"
    ctx = (
        f"[VIDEO ADJUNTO: {path.name} | {meta_str} | {size_str} | Ruta: {path}]\n"
        f"Se extrajeron {len(frames_b64)} fotogramas representativos del video y se adjuntaron visualmente. "
        "Puedes analizarlos directamente o usar herramientas locales sobre la ruta del archivo."
    )
    return ctx, frames_b64, f"🎬 {path.name} ({len(frames_b64)} frames)"


def _process_pdf(path: Path) -> tuple[str, list[str], str]:
    from pypdf import PdfReader  # type: ignore

    reader = PdfReader(str(path))
    total_pages = len(reader.pages)
    chunks: list[str] = []
    char_count = 0
    for idx, page in enumerate(reader.pages, start=1):
        txt = (page.extract_text() or "").strip()
        if not txt:
            continue
        block = f"--- Página {idx}/{total_pages} ---\n{txt}"
        if char_count + len(block) > MAX_TEXT_CHARS:
            remaining = MAX_TEXT_CHARS - char_count
            if remaining > 200:
                chunks.append(block[:remaining] + "\n...[truncado]")
            break
        chunks.append(block)
        char_count += len(block)

    body = "\n\n".join(chunks) if chunks else "(El PDF no contiene texto seleccionable; podría ser escaneado.)"
    ctx = (
        f"[DOCUMENTO PDF: {path.name} | {total_pages} páginas | {_human_size(path.stat().st_size)} | Ruta: {path}]\n"
        f"{body}"
    )
    return ctx, [], f"📄 {path.name} ({total_pages} págs)"


def _process_docx(path: Path) -> tuple[str, list[str], str]:
    import docx  # type: ignore

    doc = docx.Document(str(path))
    lines: list[str] = []
    for p in doc.paragraphs:
        if p.text.strip():
            lines.append(p.text.strip())
    for table in doc.tables:
        for row in table.rows:
            cells = [c.text.strip().replace("\n", " ") for c in row.cells]
            if any(cells):
                lines.append(" | ".join(cells))
    text = "\n".join(lines)
    if len(text) > MAX_TEXT_CHARS:
        text = text[:MAX_TEXT_CHARS] + "\n...[truncado]"
    ctx = (
        f"[DOCUMENTO WORD: {path.name} | {_human_size(path.stat().st_size)} | Ruta: {path}]\n"
        f"{text or '(Documento vacío)'}"
    )
    return ctx, [], f"📝 {path.name}"


def _process_xlsx(path: Path) -> tuple[str, list[str], str]:
    import openpyxl  # type: ignore

    wb = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
    parts: list[str] = []
    sheet_names = list(wb.sheetnames)
    char_count = 0
    try:
        for sheet_name in sheet_names[:6]:
            ws = wb[sheet_name]
            rows_txt: list[str] = [f"--- Hoja: {sheet_name} ---"]
            for r_idx, row in enumerate(ws.iter_rows(values_only=True), start=1):
                if r_idx > 60:
                    rows_txt.append("...[más filas en la hoja]")
                    break
                vals = ["" if v is None else str(v) for v in row[:20]]
                if any(v.strip() for v in vals):
                    rows_txt.append(" | ".join(vals))
            block = "\n".join(rows_txt)
            if char_count + len(block) > MAX_TEXT_CHARS:
                parts.append(block[: max(200, MAX_TEXT_CHARS - char_count)] + "\n...[truncado]")
                break
            parts.append(block)
            char_count += len(block)
    finally:
        wb.close()
    ctx = (
        f"[HOJA DE CÁLCULO EXCEL: {path.name} | Hojas: {', '.join(sheet_names)} | Ruta: {path}]\n"
        + "\n\n".join(parts)
    )
    return ctx, [], f"📊 {path.name}"


def _process_zip(path: Path) -> tuple[str, list[str], str]:
    with zipfile.ZipFile(path, "r") as zf:
        names = zf.namelist()
    preview = "\n".join(f"  - {n}" for n in names[:80])
    if len(names) > 80:
        preview += f"\n  ... (+{len(names) - 80} archivos más)"
    ctx = (
        f"[ARCHIVO ZIP: {path.name} | {len(names)} elementos | {_human_size(path.stat().st_size)} | Ruta: {path}]\n"
        f"Contenido:\n{preview}"
    )
    return ctx, [], f"🗜 {path.name} ({len(names)} ítems)"


def _process_text(path: Path) -> tuple[str, list[str], str]:
    total_size = path.stat().st_size
    max_read_bytes = 512_000
    with path.open("rb") as f:
        raw = f.read(max_read_bytes)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("latin-1", errors="replace")
    truncated = len(text) > MAX_TEXT_CHARS or total_size > max_read_bytes
    if truncated:
        text = text[:MAX_TEXT_CHARS] + "\n...[truncado; usa read_text_file para leer el resto]"
    ctx = (
        f"[ARCHIVO DE TEXTO/CÓDIGO: {path.name} | {_human_size(total_size)} | Ruta: {path}]\n"
        f"```\n{text}\n```"
    )
    return ctx, [], f"📃 {path.name}"


def prepare_attachments(paths: Iterable[str | Path], allow_vision: bool = True) -> PreparedAttachments:
    """Procesa una lista de archivos locales para inyectarlos al agente (texto + imágenes base64 si allow_vision)."""
    result = PreparedAttachments()
    blocks: list[str] = []

    for raw_p in paths:
        p = Path(raw_p)
        if not p.exists() or not p.is_file():
            blocks.append(f"[ARCHIVO NO ENCONTRADO: {p}]")
            continue

        ext = p.suffix.lower()
        try:
            if ext in IMAGE_EXTS:
                ctx, imgs, summ = _process_image(p, allow_vision=allow_vision)
            elif ext in VIDEO_EXTS:
                ctx, imgs, summ = _process_video(p, allow_vision=allow_vision)
            elif ext == ".pdf":
                ctx, imgs, summ = _process_pdf(p)
            elif ext == ".docx":
                ctx, imgs, summ = _process_docx(p)
            elif ext in (".xlsx", ".xlsm"):
                ctx, imgs, summ = _process_xlsx(p)
            elif ext == ".zip":
                ctx, imgs, summ = _process_zip(p)
            elif ext in TEXT_EXTS:
                ctx, imgs, summ = _process_text(p)
            elif ext in AUDIO_EXTS:
                ctx = (
                    f"[ARCHIVO DE AUDIO ADJUNTO: {p.name} | {_human_size(p.stat().st_size)} | Ruta: {p}]\n"
                    "Puedes inspeccionarlo, reproducirlo o transcribirlo con herramientas locales."
                )
                imgs = []
                summ = f"🎵 {p.name}"
            else:
                ctx = (
                    f"[ARCHIVO ADJUNTO: {p.name} | Tipo: {ext or 'sin extensión'} | "
                    f"{_human_size(p.stat().st_size)} | Ruta: {p}]\n"
                    "Tienes acceso completo a esta ruta con tus herramientas de archivos y sistema."
                )
                imgs = []
                summ = f"📎 {p.name}"

            blocks.append(ctx)
            result.images_b64.extend(imgs)
            result.summaries.append(summ)
        except Exception as exc:
            logger.warning("Error procesando adjunto %s: %s", p, exc)
            blocks.append(
                f"[ARCHIVO ADJUNTO: {p.name} | Ruta: {p}] (No se pudo previsualizar: {exc}. "
                "Puedes inspeccionarlo con tus herramientas locales.)"
            )
            result.summaries.append(f"📎 {p.name}")

    if blocks:
        result.context_text = "=== ARCHIVOS ADJUNTOS POR EL USUARIO ===\n\n" + "\n\n".join(blocks)
    return result
