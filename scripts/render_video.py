#!/usr/bin/env python3
"""Renderiza un video musical vertical (9:16, 1080x1920) estilo bloque/voxel
a partir de un timeline.json validado y una pista de audio.

Estrategia de renderizado:
1. Motor principal: Pillow (genera keyframes base voxel reutilizables por estrofa a
   540x960 escalados con NEAREST para bloques nítidos + tipografía grande a 1080x1920)
   enviando frames rawvideo por pipe a ffmpeg.
2. Fallback limpio si falta Pillow o fuente TrueType: renderiza con filtros nativos
   de ffmpeg (drawbox + drawtext) y reporta exactamente qué dependencia opcional faltó.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import math
import os
import random
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

# Importar validador nativo compartido
SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))
from build_timeline import DEFAULT_SCHEMA_PATH, validate_timeline_with_schema  # noqa: E402

WIDTH = 1080
HEIGHT = 1920
VOXEL_W = 270
VOXEL_H = 480

FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
    "/system/fonts/Roboto-Bold.ttf",  # Android / Termux
]


def hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def shade(rgb: tuple[int, int, int], factor: float) -> tuple[int, int, int]:
    return (
        max(0, min(255, int(rgb[0] * factor))),
        max(0, min(255, int(rgb[1] * factor))),
        max(0, min(255, int(rgb[2] * factor))),
    )


def lerp_rgb(
    a: tuple[int, int, int], b: tuple[int, int, int], t: float
) -> tuple[int, int, int]:
    t = max(0.0, min(1.0, t))
    return (
        int(a[0] + (b[0] - a[0]) * t),
        int(a[1] + (b[1] - a[1]) * t),
        int(a[2] + (b[2] - a[2]) * t),
    )


def find_bold_font() -> str | None:
    for candidate in FONT_CANDIDATES:
        if Path(candidate).exists():
            return candidate
    fc_match = shutil.which("fc-match")
    if fc_match:
        proc = subprocess.run(
            [fc_match, "-f", "%{file}", "sans:bold"],
            capture_output=True,
            text=True,
            check=False,
        )
        font_path = proc.stdout.strip()
        if proc.returncode == 0 and font_path and Path(font_path).exists():
            return font_path
    return None


def ffmpeg_has_filter(ffmpeg_bin: str, filter_name: str) -> bool:
    proc = subprocess.run(
        [ffmpeg_bin, "-hide_banner", "-filters"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        return False
    for line in proc.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1] == filter_name:
            return True
    return False


def check_dependencies() -> dict[str, Any]:
    ffmpeg_bin = shutil.which("ffmpeg")
    ffprobe_bin = shutil.which("ffprobe")
    has_pillow = importlib.util.find_spec("PIL") is not None
    has_jsonschema = importlib.util.find_spec("jsonschema") is not None
    font_path = find_bold_font()
    has_drawtext = bool(ffmpeg_bin and ffmpeg_has_filter(ffmpeg_bin, "drawtext"))
    return {
        "ffmpeg": ffmpeg_bin,
        "ffprobe": ffprobe_bin,
        "pillow": has_pillow,
        "jsonschema": has_jsonschema,
        "font": font_path,
        "ffmpeg_drawtext": has_drawtext,
    }


def draw_voxel_cube(
    draw: Any,
    x: int,
    y: int,
    w: int,
    h: int,
    d: int,
    base_rgb: tuple[int, int, int],
    outline_rgb: tuple[int, int, int] | None = None,
) -> None:
    """Dibuja un bloque/voxel pseudo-isométrico con sombreado de 3 caras."""
    front = base_rgb
    top = shade(base_rgb, 1.28)
    side = shade(base_rgb, 0.62)

    # Cara frontal
    draw.rectangle([x, y, x + w, y + h], fill=front, outline=outline_rgb)
    # Cara superior
    top_poly = [(x, y), (x + d, y - d), (x + w + d, y - d), (x + w, y)]
    draw.polygon(top_poly, fill=top, outline=outline_rgb)
    # Cara lateral derecha
    side_poly = [(x + w, y), (x + w + d, y - d), (x + w + d, y + h - d), (x + w, y + h)]
    draw.polygon(side_poly, fill=side, outline=outline_rgb)


def generate_voxel_keyframe(
    escena: dict[str, Any], paleta: dict[str, str]
) -> Any:
    """Genera un keyframe base bloque/voxel reutilizable por estrofa (270x480 -> NEAREST 1080x1920)."""
    from PIL import Image, ImageDraw

    rng = random.Random(int(escena["semilla"]))
    img = Image.new("RGB", (VOXEL_W, VOXEL_H))
    draw = ImageDraw.Draw(img)

    sky_top = hex_to_rgb(paleta["cielo_top"])
    sky_bot = hex_to_rgb(paleta["cielo_bottom"])
    primario = hex_to_rgb(paleta["primario"])
    secundario = hex_to_rgb(paleta["secundario"])
    acento = hex_to_rgb(paleta["acento"])
    sombra = hex_to_rgb(paleta.get("sombra", "#070918"))

    horizon_y = int(VOXEL_H * 0.64)

    # Cielo con bandas escalonadas (look voxel/retro)
    band_h = 8
    for by in range(0, horizon_y, band_h):
        t = by / max(1, horizon_y)
        col = lerp_rgb(sky_top, sky_bot, t)
        draw.rectangle([0, by, VOXEL_W, by + band_h], fill=col)

    elementos = set(escena.get("elementos", []))

    # Estrellas pixel
    if "estrellas_pixel" in elementos or rng.random() < 0.7:
        for _ in range(36):
            sx = rng.randrange(4, VOXEL_W - 4, 4)
            sy = rng.randrange(8, horizon_y - 40, 4)
            sz = 2 if rng.random() < 0.7 else 4
            col = acento if rng.random() < 0.2 else (240, 245, 255)
            draw.rectangle([sx, sy, sx + sz, sy + sz], fill=col)

    # Sol/Luna bloque (debajo del badge HUD superior)
    if "sol_cubo" in elementos or True:
        sun_sz = 46 if escena.get("tipo_plano") != "primer_plano" else 64
        sun_x = (VOXEL_W - sun_sz) // 2 + rng.randint(-28, 28)
        sun_y = int(VOXEL_H * rng.uniform(0.24, 0.30))
        draw_voxel_cube(draw, sun_x, sun_y, sun_sz, sun_sz, 10, acento, outline_rgb=shade(acento, 0.45))

    # Nubes voxel escalonadas
    if "nubes_voxel" in elementos or rng.random() < 0.5:
        for _ in range(4):
            cx = rng.randrange(-10, VOXEL_W - 30, 8)
            cy = rng.randrange(30, int(VOXEL_H * 0.36), 8)
            cw = rng.randrange(32, 68, 8)
            cloud_col = lerp_rgb(sky_bot, (255, 255, 255), 0.35)
            draw_voxel_cube(draw, cx, cy, cw, 10, 4, cloud_col)
            draw_voxel_cube(draw, cx + 8, cy - 8, cw // 2, 8, 4, shade(cloud_col, 1.08))

    # Piso de grilla / damero en perspectiva
    floor_base = lerp_rgb(sombra, sky_bot, 0.25)
    draw.rectangle([0, horizon_y, VOXEL_W, VOXEL_H], fill=floor_base)
    tile_colors = [shade(floor_base, 1.25), shade(floor_base, 0.78)]
    row_y = horizon_y
    row_idx = 0
    while row_y < VOXEL_H:
        row_h = 8 + row_idx * 3
        cols = 9
        col_w = VOXEL_W // cols + 1
        for c in range(cols):
            tc = tile_colors[(c + row_idx) % 2]
            draw.rectangle([c * col_w, row_y, (c + 1) * col_w, row_y + row_h], fill=tc)
        # Línea luminosa horizontal
        if row_idx % 2 == 0:
            grid_col = lerp_rgb(floor_base, primario, 0.45)
            draw.rectangle([0, row_y, VOXEL_W, row_y + 1], fill=grid_col)
        row_y += row_h
        row_idx += 1

    # Torres / pirámide voxel según elementos
    if "piramide_voxel" in elementos:
        steps = 6
        for s in range(steps):
            bw = 180 - s * 24
            bh = 20
            bx = (VOXEL_W - bw) // 2
            by = horizon_y + 10 - (s + 1) * bh
            col = primario if s % 2 == 0 else secundario
            draw_voxel_cube(draw, bx, by, bw, bh, 8, col, outline_rgb=sombra)
    else:
        # Skyline de torres voxel con ventanas iluminadas
        n_towers = 9
        spacing = VOXEL_W // n_towers
        for i in range(n_towers):
            dist_center = abs(i - (n_towers - 1) / 2.0)
            tw = rng.randrange(22, 34, 2)
            # Dejar corredor central más despejado para la tipografía
            th = int(rng.randrange(55, 110) + dist_center * 22)
            tx = i * spacing + rng.randint(-4, 4)
            ty = horizon_y + 18 - th
            col = primario if (i % 2 == 0) else secundario
            col = lerp_rgb(col, sombra, rng.uniform(0.08, 0.35))
            draw_voxel_cube(draw, tx, ty, tw, th, 7, col, outline_rgb=sombra)
            # Ventanas voxel
            for wy in range(ty + 8, ty + th - 14, 12):
                for wx in range(tx + 4, tx + tw - 5, 8):
                    if rng.random() < 0.45:
                        wcol = acento if rng.random() < 0.3 else (235, 250, 255)
                        draw.rectangle([wx, wy, wx + 4, wy + 5], fill=wcol)

    # Bloques flotantes de acento
    n_float = 8 if "bloques_flotantes" in elementos else 4
    for _ in range(n_float):
        fx = rng.randrange(6, VOXEL_W - 26, 4)
        fy = rng.randrange(40, VOXEL_H - 90, 4)
        # Evitar tapar demasiado el centro del texto
        if 150 < fy < 310 and 50 < fx < 200:
            continue
        fs = rng.choice([10, 14, 18])
        fcol = rng.choice([primario, secundario, acento])
        draw_voxel_cube(draw, fx, fy, fs, fs, max(3, fs // 3), fcol, outline_rgb=sombra)

    # Marco voxel sutil en bordes laterales
    bar_w = 5
    draw.rectangle([0, 0, bar_w, VOXEL_H], fill=shade(primario, 0.45))
    draw.rectangle([VOXEL_W - bar_w, 0, VOXEL_W, VOXEL_H], fill=shade(secundario, 0.45))

    return img


def wrap_text(draw: Any, text: str, font: Any, max_width: int) -> list[str]:
    words = text.split()
    if not words:
        return []
    lines: list[str] = []
    current = words[0]
    for word in words[1:]:
        candidate = f"{current} {word}"
        bbox = draw.textbbox((0, 0), candidate, font=font)
        if bbox[2] - bbox[0] <= max_width:
            current = candidate
        else:
            lines.append(current)
            current = word
    lines.append(current)
    return lines


def load_font(font_path: str | None, size: int) -> Any:
    from PIL import ImageFont

    if font_path and Path(font_path).exists():
        return ImageFont.truetype(font_path, size=size)
    return ImageFont.load_default()


def apply_camera(
    base_hi: Any,
    camara: str,
    progress: float,
    beat_pulse: float,
    punch_extra: float = 0.0,
) -> Any:
    """Aplica zoom/pan/órbita suave sobre el keyframe 1080x1920."""
    from PIL import Image

    scale = 1.04 + beat_pulse * 0.035 + punch_extra
    dx = 0.0
    dy = 0.0
    if camara == "zoom_in":
        scale += progress * 0.14
    elif camara == "zoom_out":
        scale += (1.0 - progress) * 0.14
    elif camara == "pan_izq":
        scale += 0.10
        dx = (0.5 - progress) * 70
    elif camara == "pan_der":
        scale += 0.10
        dx = (progress - 0.5) * 70
    elif camara == "tilt_arriba":
        scale += 0.10
        dy = (0.5 - progress) * 90
    elif camara == "tilt_abajo":
        scale += 0.10
        dy = (progress - 0.5) * 90
    elif camara == "orbita_sutil":
        scale += 0.11
        dx = math.sin(progress * math.tau) * 35
        dy = math.cos(progress * math.tau) * 28

    crop_w = int(WIDTH / scale)
    crop_h = int(HEIGHT / scale)
    cx = WIDTH / 2.0 + dx
    cy = HEIGHT / 2.0 + dy
    left = max(0, min(WIDTH - crop_w, int(cx - crop_w / 2.0)))
    top = max(0, min(HEIGHT - crop_h, int(cy - crop_h / 2.0)))
    return base_hi.crop((left, top, left + crop_w, top + crop_h)).resize(
        (WIDTH, HEIGHT), Image.NEAREST
    )


def apply_effect(
    frame: Any,
    efecto: str,
    progress: float,
    local_frame: int,
    beat_pulse: float,
    remate: bool,
    paleta: dict[str, str],
) -> Any:
    from PIL import Image, ImageChops, ImageEnhance

    if efecto == "shake" and beat_pulse > 0.45:
        ox = int(math.sin(local_frame * 2.7) * 14 * beat_pulse)
        oy = int(math.cos(local_frame * 3.1) * 10 * beat_pulse)
        frame = ImageChops.offset(frame, ox, oy)
    elif efecto in ("glitch", "rgb_split") and (local_frame < 6 or beat_pulse > 0.72):
        r, g, b = frame.split()
        shift = 14 if efecto == "rgb_split" else 22
        r = ImageChops.offset(r, shift, 0)
        b = ImageChops.offset(b, -shift, 0)
        frame = Image.merge("RGB", (r, g, b))
        if efecto == "glitch":
            # Desplazar dos franjas horizontales
            rng = random.Random(local_frame * 31)
            for _ in range(3):
                sy = rng.randint(120, HEIGHT - 220)
                sh = rng.randint(24, 68)
                strip = frame.crop((0, sy, WIDTH, sy + sh))
                frame.paste(ImageChops.offset(strip, rng.choice([-36, 36]), 0), (0, sy))
    elif efecto == "bloom_pulse" and beat_pulse > 0.25:
        frame = ImageEnhance.Brightness(frame).enhance(1.0 + 0.16 * beat_pulse)
    elif efecto == "pixelate" and local_frame < 8:
        factor = max(2, 10 - local_frame)
        small = frame.resize((WIDTH // factor, HEIGHT // factor), Image.NEAREST)
        frame = small.resize((WIDTH, HEIGHT), Image.NEAREST)
    elif efecto == "flash_blanco" and local_frame < 3:
        alpha = max(0.0, 0.72 - local_frame * 0.24)
        white = Image.new("RGB", (WIDTH, HEIGHT), (255, 255, 255))
        frame = Image.blend(frame, white, alpha)

    if remate and local_frame < 4:
        # Borde de acento tipo remate visual
        from PIL import ImageDraw

        d = ImageDraw.Draw(frame)
        accent = hex_to_rgb(paleta["acento"])
        border = 20 - local_frame * 4
        d.rectangle([0, 0, WIDTH - 1, HEIGHT - 1], outline=accent, width=max(2, border))

    return frame


def apply_transition(prev_frame: Any, curr_frame: Any, transicion: str, local_frame: int) -> Any:
    from PIL import Image

    trans_len = 6
    if prev_frame is None or local_frame >= trans_len or transicion == "corte_duro":
        return curr_frame

    t = (local_frame + 1) / float(trans_len)
    if transicion == "fade":
        return Image.blend(prev_frame, curr_frame, t)
    if transicion == "flash":
        if local_frame < 2:
            white = Image.new("RGB", (WIDTH, HEIGHT), (255, 255, 255))
            return Image.blend(curr_frame, white, 0.65 - local_frame * 0.25)
        return curr_frame
    if transicion == "wipe_izq":
        split_x = int(WIDTH * t)
        out = prev_frame.copy()
        out.paste(curr_frame.crop((0, 0, split_x, HEIGHT)), (0, 0))
        return out
    if transicion == "wipe_der":
        split_x = int(WIDTH * (1.0 - t))
        out = prev_frame.copy()
        out.paste(curr_frame.crop((split_x, 0, WIDTH, HEIGHT)), (split_x, 0))
        return out
    if transicion == "slide_arriba":
        offset_y = int(HEIGHT * (1.0 - t))
        out = prev_frame.copy()
        out.paste(curr_frame.crop((0, 0, WIDTH, HEIGHT - offset_y)), (0, offset_y))
        return out
    if transicion == "glitch_cut":
        from PIL import ImageChops

        return ImageChops.offset(curr_frame, int((1.0 - t) * 48), 0)
    return curr_frame


def draw_safe_typography(
    frame: Any,
    frase: str,
    meta: dict[str, Any],
    seg: dict[str, Any],
    paleta: dict[str, str],
    font_path: str | None,
    local_frame: int,
    beat_pulse: float,
    total_progress: float,
) -> None:
    """Tipografía grande bold en zona segura 9:16 con sombra de bloque y barra de progreso."""
    from PIL import ImageDraw

    draw = ImageDraw.Draw(frame)
    primario = hex_to_rgb(paleta["primario"])
    secundario = hex_to_rgb(paleta["secundario"])
    acento = hex_to_rgb(paleta["acento"])
    texto_col = hex_to_rgb(paleta["texto"])
    sombra_col = hex_to_rgb(paleta.get("sombra", "#070918"))

    # Etiqueta superior sutil de estrofa/escena (fuera del borde superior de UI)
    hud_font = load_font(font_path, 34)
    badge = f"ESTROFA {seg['escena']['estrofa']:02d}  •  {meta['bpm']:.0f} BPM"
    bbox_b = draw.textbbox((0, 0), badge, font=hud_font)
    bw = bbox_b[2] - bbox_b[0] + 44
    bx = (WIDTH - bw) // 2
    by = 290
    draw.rectangle([bx + 6, by + 6, bx + bw + 6, by + 64 + 6], fill=sombra_col)
    draw.rectangle([bx, by, bx + bw, by + 64], fill=secundario if seg.get("remate") else primario)
    draw.text((bx + 22, by + 13), badge, font=hud_font, fill=sombra_col)

    # Barra de progreso vertical-friendly tipo bloques al final de zona segura
    bar_margin = 100
    bar_y = 1480
    bar_w = WIDTH - bar_margin * 2
    draw.rectangle([bar_margin + 5, bar_y + 5, bar_margin + bar_w + 5, bar_y + 24 + 5], fill=sombra_col)
    draw.rectangle([bar_margin, bar_y, bar_margin + bar_w, bar_y + 24], fill=shade(sombra_col, 1.5))
    fill_w = max(8, int(bar_w * total_progress))
    draw.rectangle([bar_margin, bar_y, bar_margin + fill_w, bar_y + 24], fill=acento)

    # Ecualizador voxel decorativo reactivo al beat
    n_bars = 12
    eq_w = bar_w // n_bars - 10
    eq_base_y = 1448
    for i in range(n_bars):
        wave_val = abs(math.sin(total_progress * 18.0 + i * 0.7))
        bh = int(16 + (wave_val * 0.65 + beat_pulse * 0.55) * 90)
        ex = bar_margin + i * (eq_w + 10)
        ecol = acento if (i % 3 == 0) else (primario if i % 2 == 0 else secundario)
        draw.rectangle([ex + 4, eq_base_y - bh + 4, ex + eq_w + 4, eq_base_y + 4], fill=sombra_col)
        draw.rectangle([ex, eq_base_y - bh, ex + eq_w, eq_base_y], fill=ecol)

    if not frase.strip():
        return

    # Pop-in rápido de tipografía al inicio de cada corte
    pop_scale = 1.0 + max(0.0, (4 - local_frame) * 0.045) + beat_pulse * 0.04
    base_size = 112 if len(frase) <= 18 else (94 if len(frase) <= 30 else 78)
    font_size = int(base_size * pop_scale)
    font = load_font(font_path, font_size)
    max_text_w = WIDTH - 180  # 90px de margen lateral mínimo
    lines = wrap_text(draw, frase.upper(), font, max_text_w)
    if len(lines) > 4:
        font = load_font(font_path, max(54, int(font_size * 0.78)))
        lines = wrap_text(draw, frase.upper(), font, max_text_w)

    line_heights = []
    line_widths = []
    for ln in lines:
        bb = draw.textbbox((0, 0), ln, font=font)
        line_widths.append(bb[2] - bb[0])
        line_heights.append(bb[3] - bb[1])

    gap = 22
    total_h = sum(line_heights) + gap * max(0, len(lines) - 1)
    y = int(HEIGHT * 0.48 - total_h / 2)

    # Caja semitransparente/sólida sutil estilo bloque detrás del texto para máximo contraste
    pad_x, pad_y = 38, 28
    box_w = min(WIDTH - 120, max(line_widths) + pad_x * 2)
    box_x = (WIDTH - box_w) // 2
    draw.rectangle(
        [box_x + 12, y - pad_y + 12, box_x + box_w + 12, y + total_h + pad_y + 12],
        fill=sombra_col,
    )
    frame_border = acento if seg.get("remate") else primario
    draw.rectangle(
        [box_x, y - pad_y, box_x + box_w, y + total_h + pad_y],
        fill=shade(sombra_col, 1.3),
        outline=frame_border,
        width=6,
    )

    for ln, lw, lh in zip(lines, line_widths, line_heights):
        lx = (WIDTH - lw) // 2
        # Sombra dura tipo voxel
        draw.text((lx + 8, y + 8), ln, font=font, fill=sombra_col)
        # Texto principal con borde grueso
        draw.text(
            (lx, y),
            ln,
            font=font,
            fill=acento if seg.get("remate") else texto_col,
            stroke_width=4,
            stroke_fill=sombra_col,
        )
        y += lh + gap


def render_with_pillow(
    timeline: dict[str, Any],
    audio_path: Path | None,
    output_path: Path,
    ffmpeg_bin: str,
    font_path: str | None,
    cache_dir: Path,
) -> dict[str, Any]:
    from PIL import Image

    meta = timeline["meta"]
    fps = int(meta["fps"])
    bpm = float(meta["bpm"])
    duration = float(meta["duration"])
    beat_sec = 60.0 / bpm
    total_frames = max(1, int(round(duration * fps)))
    segmentos = timeline["segmentos"]

    cache_dir.mkdir(parents=True, exist_ok=True)
    keyframe_cache: dict[str, Any] = {}
    cache_hits = 0
    cache_misses = 0

    def get_keyframe(escena: dict[str, Any], paleta: dict[str, str]) -> Any:
        nonlocal cache_hits, cache_misses
        ref = escena["keyframe_ref"]
        if ref in keyframe_cache:
            cache_hits += 1
            return keyframe_cache[ref]
        cache_misses += 1
        base_small = generate_voxel_keyframe(escena, paleta)
        base_small.save(cache_dir / f"{ref}.png")
        base_hi = base_small.resize((WIDTH, HEIGHT), Image.NEAREST)
        keyframe_cache[ref] = base_hi
        return base_hi

    output_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg_bin,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "rawvideo",
        "-vcodec",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        f"{WIDTH}x{HEIGHT}",
        "-r",
        str(fps),
        "-i",
        "pipe:0",
    ]
    if audio_path is not None:
        cmd.extend(["-i", str(audio_path)])
    else:
        cmd.extend(
            [
                "-f",
                "lavfi",
                "-t",
                f"{duration:.3f}",
                "-i",
                "anullsrc=channel_layout=stereo:sample_rate=44100",
            ]
        )

    cmd.extend(
        [
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "21",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-movflags",
            "+faststart",
            "-shortest",
            str(output_path),
        ]
    )

    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdin is not None

    prev_frame: Any = None
    last_seg_idx = -1
    local_frame = 0
    seg_idx = 0

    try:
        for f_idx in range(total_frames):
            t = f_idx / float(fps)
            while seg_idx + 1 < len(segmentos) and t >= segmentos[seg_idx]["end"]:
                seg_idx += 1
            seg = segmentos[seg_idx]
            if seg_idx != last_seg_idx:
                local_frame = 0
                last_seg_idx = seg_idx

            paleta = seg["escena"].get("paleta_override") or meta["paleta"]
            base_hi = get_keyframe(seg["escena"], paleta)

            seg_dur = max(0.001, seg["end"] - seg["start"])
            progress = max(0.0, min(1.0, (t - seg["start"]) / seg_dur))
            beat_phase = (t % beat_sec) / beat_sec
            beat_pulse = math.exp(-beat_phase * 5.0)
            punch_extra = (
                max(0.0, 0.14 - local_frame * 0.025)
                if (seg["efecto"] == "punch_zoom" or seg.get("remate"))
                else 0.0
            )

            frame = apply_camera(base_hi, seg["camara"], progress, beat_pulse, punch_extra)
            frame = apply_effect(
                frame,
                seg["efecto"],
                progress,
                local_frame,
                beat_pulse,
                bool(seg.get("remate")),
                paleta,
            )
            frame = apply_transition(prev_frame, frame, seg["transicion"], local_frame)
            draw_safe_typography(
                frame,
                seg["frase"],
                meta,
                seg,
                paleta,
                font_path,
                local_frame,
                beat_pulse,
                t / max(0.001, duration),
            )

            proc.stdin.write(frame.tobytes())
            prev_frame = frame
            local_frame += 1
    finally:
        if proc.stdin:
            proc.stdin.close()

    stderr_out = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
    rc = proc.wait()
    if rc != 0:
        raise RuntimeError(f"ffmpeg falló (código {rc}): {stderr_out.strip()}")

    return {
        "engine": "pillow+ffmpeg",
        "frames": total_frames,
        "keyframes_generated": cache_misses,
        "frame_cache_hits": cache_hits,
    }


def escape_drawtext(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace(":", "\\:")
        .replace("'", "\\'")
        .replace("%", "\\%")
    )


def render_with_ffmpeg_fallback(
    timeline: dict[str, Any],
    audio_path: Path | None,
    output_path: Path,
    ffmpeg_bin: str,
    font_path: str | None,
    has_drawtext: bool,
) -> dict[str, Any]:
    """Fallback limpio en ffmpeg puro cuando Pillow no está disponible."""
    meta = timeline["meta"]
    fps = int(meta["fps"])
    duration = float(meta["duration"])
    paleta = meta["paleta"]
    segmentos = timeline["segmentos"]

    bg_color = paleta["cielo_bottom"].replace("#", "0x")
    prim_color = paleta["primario"].replace("#", "0x")
    sec_color = paleta["secundario"].replace("#", "0x")
    acc_color = paleta["acento"].replace("#", "0x")
    txt_color = paleta["texto"].replace("#", "0x")

    filters = [
        # Fondo voxel en franjas y bloques decorativos
        f"drawbox=x=0:y=0:w={WIDTH}:h=560:color={paleta['cielo_top'].replace('#', '0x')}:t=fill",
        f"drawbox=x=0:y=1240:w={WIDTH}:h=680:color={paleta.get('sombra', '#070918').replace('#', '0x')}:t=fill",
        f"drawbox=x=60:y=920:w=220:h=340:color={prim_color}@0.85:t=fill",
        f"drawbox=x=800:y=860:w=220:h=400:color={sec_color}@0.85:t=fill",
        f"drawbox=x=420:y=360:w=240:h=240:color={acc_color}@0.9:t=fill",
    ]

    for seg in segmentos:
        s = seg["start"]
        e = seg["end"]
        frase = seg["frase"].strip().upper()
        # Bloque de acento al ritmo
        col = acc_color if seg.get("remate") else prim_color
        filters.append(
            f"drawbox=x=90:y=1460:w=900:h=28:color={col}:t=fill:enable='between(t,{s:.3f},{e:.3f})'"
        )
        if has_drawtext and frase:
            font_opt = f":fontfile='{escape_drawtext(font_path)}'" if font_path else ""
            safe_txt = escape_drawtext(frase)
            filters.append(
                f"drawtext=text='{safe_txt}'{font_opt}:fontsize=82:fontcolor={txt_color}"
                f":borderw=6:bordercolor=black:x=(w-text_w)/2:y=(h-text_h)/2"
                f":enable='between(t,{s:.3f},{e:.3f})'"
            )

    filter_chain = ",".join(filters)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    cmd = [
        ffmpeg_bin,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        f"color=c={bg_color}:s={WIDTH}x{HEIGHT}:r={fps}:d={duration:.3f}",
    ]
    if audio_path is not None:
        cmd.extend(["-i", str(audio_path)])
    else:
        cmd.extend(
            [
                "-f",
                "lavfi",
                "-t",
                f"{duration:.3f}",
                "-i",
                "anullsrc=channel_layout=stereo:sample_rate=44100",
            ]
        )

    cmd.extend(
        [
            "-vf",
            filter_chain,
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "23",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-movflags",
            "+faststart",
            "-shortest",
            str(output_path),
        ]
    )

    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg fallback falló: {proc.stderr.strip()}")

    return {
        "engine": "ffmpeg-fallback",
        "drawtext_enabled": has_drawtext,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Renderiza un video 9:16 (1080x1920) voxel desde timeline.json + audio."
    )
    parser.add_argument("--timeline", type=str, required=True, help="Ruta a timeline.json.")
    parser.add_argument("--audio", type=str, default=None, help="Audio opcional (sobrescribe meta.audio).")
    parser.add_argument("--output", type=str, default="out/video_voxel.mp4")
    parser.add_argument("--schema", type=str, default=str(DEFAULT_SCHEMA_PATH))
    parser.add_argument("--cache-dir", type=str, default=None, help="Directorio de caché de keyframes.")
    parser.add_argument("--dry-run", action="store_true", help="Valida timeline y dependencias sin renderizar.")
    parser.add_argument(
        "--force-ffmpeg-fallback",
        action="store_true",
        help="Fuerza el motor fallback en ffmpeg puro (útil para pruebas).",
    )
    args = parser.parse_args()

    timeline_path = Path(args.timeline)
    if not timeline_path.exists():
        print(f"[ERROR] No existe timeline.json en: {timeline_path}", file=sys.stderr)
        return 2

    timeline = json.loads(timeline_path.read_text(encoding="utf-8"))
    errors, validator_used = validate_timeline_with_schema(timeline, Path(args.schema))
    if errors:
        print("[ERROR] timeline.json no pasó la validación obligatoria:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    deps = check_dependencies()
    missing_optional: list[str] = []
    if not deps["pillow"]:
        missing_optional.append("Pillow (pip install pillow)")
    if not deps["jsonschema"]:
        missing_optional.append("jsonschema (pip install jsonschema)")
    if not deps["font"]:
        missing_optional.append("fuente TrueType bold (ej. fonts-dejavu-core)")
    if deps["ffmpeg"] and not deps["ffmpeg_drawtext"]:
        missing_optional.append("filtro ffmpeg drawtext (libfreetype)")

    keyframes_unicos = sorted({seg["escena"]["keyframe_ref"] for seg in timeline["segmentos"]})
    print(
        f"[INFO] Timeline válido ({validator_used}) | "
        f"segmentos={len(timeline['segmentos'])} | keyframes_unicos={len(keyframes_unicos)}"
    )
    if missing_optional:
        print("[WARN] Dependencias opcionales ausentes:")
        for dep in missing_optional:
            print(f"  - {dep}")

    if not deps["ffmpeg"]:
        print(
            "[ERROR] Falta dependencia crítica: binario 'ffmpeg' no encontrado en PATH.\n"
            "  Instalación recomendada:\n"
            "    Ubuntu/Debian/CI: sudo apt-get update && sudo apt-get install -y ffmpeg\n"
            "    Android/Termux:   pkg install ffmpeg",
            file=sys.stderr,
        )
        return 3

    audio_arg = args.audio or timeline["meta"].get("audio")
    audio_path: Path | None = None
    if audio_arg:
        candidate = Path(audio_arg)
        if not candidate.exists():
            print(f"[ERROR] Audio no encontrado: {candidate}", file=sys.stderr)
            return 2
        audio_path = candidate
    else:
        print("[WARN] Sin audio configurado; se generará una pista silenciosa AAC (anullsrc).")

    if args.dry_run:
        engine = "ffmpeg-fallback" if (args.force_ffmpeg_fallback or not deps["pillow"]) else "pillow+ffmpeg"
        print(f"[OK] Dry-run completado | motor previsto={engine} | audio={audio_path or 'silencio'}")
        return 0

    output_path = Path(args.output)
    use_pillow = deps["pillow"] and not args.force_ffmpeg_fallback

    if use_pillow:
        if args.cache_dir:
            stats = render_with_pillow(
                timeline, audio_path, output_path, deps["ffmpeg"], deps["font"], Path(args.cache_dir)
            )
        else:
            with tempfile.TemporaryDirectory(prefix="voxel_kf_") as tmp_dir:
                stats = render_with_pillow(
                    timeline, audio_path, output_path, deps["ffmpeg"], deps["font"], Path(tmp_dir)
                )
        print(
            f"[OK] Video renderizado: {output_path} | motor={stats['engine']} | "
            f"frames={stats['frames']} | keyframes_generados={stats['keyframes_generated']} | "
            f"reutilizaciones_cache={stats['frame_cache_hits']}"
        )
    else:
        reason = "flag --force-ffmpeg-fallback" if args.force_ffmpeg_fallback else "falta módulo opcional 'Pillow'"
        print(f"[WARN] Usando fallback ffmpeg puro ({reason}).")
        if not deps["ffmpeg_drawtext"]:
            print("[WARN] El filtro 'drawtext' no está disponible en esta build de ffmpeg; se omitirá texto en pantalla.")
        stats = render_with_ffmpeg_fallback(
            timeline,
            audio_path,
            output_path,
            deps["ffmpeg"],
            deps["font"],
            deps["ffmpeg_drawtext"],
        )
        print(
            f"[OK] Video renderizado: {output_path} | motor={stats['engine']} | "
            f"drawtext={stats['drawtext_enabled']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
