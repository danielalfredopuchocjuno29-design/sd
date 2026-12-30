#!/usr/bin/env python3
"""Construye y valida timeline.json para videos musicales verticales voxel (9:16).

Soporta:
- Audio real (.wav con lectura nativa por stdlib, u otros formatos vía ffprobe).
- Letra en .srt, .lrc, .txt (o ausente para cortes instrumentales al ritmo).
- Modo --mock cuando aún no hay audio disponible en el repositorio.

Valida la salida contra .agents/skills/music-video-voxel/references/timeline.schema.json
(usa jsonschema si está instalado y siempre ejecuta un validador estructural nativo).
"""

from __future__ import annotations

import argparse
import json
import math
import re
import shutil
import subprocess
import sys
import wave
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "1.0.0"
DEFAULT_SCHEMA_PATH = (
    Path(__file__).resolve().parent.parent
    / ".agents"
    / "skills"
    / "music-video-voxel"
    / "references"
    / "timeline.schema.json"
)

PALETTES: dict[str, dict[str, str]] = {
    "voxel_neon": {
        "cielo_top": "#0D102B",
        "cielo_bottom": "#2E1A5E",
        "primario": "#00E5FF",
        "secundario": "#FF2E88",
        "acento": "#FFE600",
        "texto": "#FFFFFF",
        "sombra": "#070918",
    },
    "voxel_sunset": {
        "cielo_top": "#1E1436",
        "cielo_bottom": "#E85D4A",
        "primario": "#FF9F1C",
        "secundario": "#9B226B",
        "acento": "#FFF07C",
        "texto": "#FFFFFF",
        "sombra": "#120A20",
    },
    "voxel_forest": {
        "cielo_top": "#0F2A2E",
        "cielo_bottom": "#2C6E5B",
        "primario": "#52B788",
        "secundario": "#40916C",
        "acento": "#F4D35E",
        "texto": "#F8FFE5",
        "sombra": "#081C15",
    },
    "voxel_cyber": {
        "cielo_top": "#0A0A0F",
        "cielo_bottom": "#1C2541",
        "primario": "#39FF14",
        "secundario": "#00BBF9",
        "acento": "#F15BB5",
        "texto": "#F0FFF1",
        "sombra": "#050508",
    },
    "voxel_retro": {
        "cielo_top": "#1B263B",
        "cielo_bottom": "#415A77",
        "primario": "#E07A5F",
        "secundario": "#81B29A",
        "acento": "#F2CC8F",
        "texto": "#F4F1DE",
        "sombra": "#0D1B2A",
    },
}

TRANSICIONES = [
    "corte_duro",
    "flash",
    "wipe_izq",
    "wipe_der",
    "slide_arriba",
    "fade",
    "glitch_cut",
]
EFECTOS = [
    "ninguno",
    "punch_zoom",
    "glitch",
    "flash_blanco",
    "shake",
    "rgb_split",
    "bloom_pulse",
    "pixelate",
]
CAMARAS = [
    "estatica",
    "zoom_in",
    "zoom_out",
    "pan_izq",
    "pan_der",
    "tilt_arriba",
    "tilt_abajo",
    "orbita_sutil",
]
TIPOS_PLANO = ["general", "medio", "primer_plano", "picado", "contrapicado"]

SCENE_TEMPLATES = [
    {
        "descripcion": "Horizonte de torres voxel con sol cúbico brillante y grilla de piso",
        "elementos": ["torres_voxel", "sol_cubo", "piso_damero", "estrellas_pixel"],
    },
    {
        "descripcion": "Cañón de bloques flotantes en contrapicado con nubes escalonadas",
        "elementos": ["bloques_flotantes", "nubes_voxel", "piso_damero", "particulas"],
    },
    {
        "descripcion": "Avenida central simétrica de cubos luminosos hacia el punto de fuga",
        "elementos": ["torres_voxel", "avenida_cubos", "piso_damero", "arcos_neon"],
    },
    {
        "descripcion": "Pirámide escalonada de voxeles con anillos de partículas al pulso",
        "elementos": ["piramide_voxel", "particulas", "sol_cubo", "bloques_flotantes"],
    },
]

MOCK_LYRICS = [
    "Sube el bloque",
    "Corta al ritmo",
    "Luces voxel",
    "Cae el golpe",
]


def detect_audio_duration(audio_path: Path) -> float:
    """Obtiene la duración del audio usando wave (para .wav) o ffprobe."""
    if not audio_path.exists():
        raise FileNotFoundError(f"Audio no encontrado: {audio_path}")

    if audio_path.suffix.lower() == ".wav":
        with wave.open(str(audio_path), "rb") as wf:
            frames = wf.getnframes()
            rate = wf.getframerate()
            if rate <= 0:
                raise ValueError(f"Frecuencia de muestreo inválida en {audio_path}")
            return round(frames / float(rate), 3)

    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        raise RuntimeError(
            "Falta dependencia 'ffprobe' para leer duración de archivos no-WAV "
            f"({audio_path.suffix}). Instala ffmpeg o usa un .wav."
        )

    cmd = [
        ffprobe,
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(audio_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"ffprobe falló leyendo {audio_path}: {proc.stderr.strip()}")
    return round(float(proc.stdout.strip()), 3)


def parse_timestamp_srt(raw: str) -> float:
    # HH:MM:SS,mmm o HH:MM:SS.mmm
    match = re.match(r"^\s*(\d+):(\d{2}):(\d{2})[,.](\d{1,3})\s*$", raw)
    if not match:
        raise ValueError(f"Timestamp SRT inválido: {raw!r}")
    h, m, s, ms = match.groups()
    ms = ms.ljust(3, "0")
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000.0


def parse_srt(content: str) -> list[tuple[float, float | None, str]]:
    blocks = re.split(r"\r?\n\s*\r?\n", content.strip())
    entries: list[tuple[float, float | None, str]] = []
    for block in blocks:
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if not lines:
            continue
        time_idx = 1 if (len(lines) >= 2 and lines[0].isdigit()) else 0
        if time_idx >= len(lines) or "-->" not in lines[time_idx]:
            continue
        start_str, end_str = [part.strip() for part in lines[time_idx].split("-->", 1)]
        start_t = parse_timestamp_srt(start_str)
        end_t = parse_timestamp_srt(end_str.split()[0])
        text = " ".join(lines[time_idx + 1 :]).strip()
        if text:
            entries.append((start_t, end_t, text))
    return entries


def parse_lrc(content: str) -> list[tuple[float, float | None, str]]:
    entries: list[tuple[float, float | None, str]] = []
    pattern = re.compile(r"\[(\d{1,2}):(\d{2})(?:[.:](\d{1,3}))?\]")
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        matches = list(pattern.finditer(line))
        if not matches:
            continue
        text = pattern.sub("", line).strip()
        for m in matches:
            mins = int(m.group(1))
            secs = int(m.group(2))
            frac_str = m.group(3) or "0"
            frac = int(frac_str) / (10 ** len(frac_str))
            ts = mins * 60 + secs + frac
            entries.append((ts, None, text))
    entries.sort(key=lambda item: item[0])
    return entries


def parse_txt(content: str) -> list[str]:
    return [ln.strip() for ln in content.splitlines() if ln.strip()]


def snap_to_beat(value: float, beat_sec: float) -> float:
    return round(round(value / beat_sec) * beat_sec, 3)


def build_segments(
    duration: float,
    bpm: float,
    base_seed: int,
    timed_entries: list[tuple[float, float | None, str]] | None,
    plain_lines: list[str] | None,
) -> list[dict[str, Any]]:
    beat_sec = 60.0 / bpm
    segmentos: list[dict[str, Any]] = []

    raw_spans: list[tuple[float, float, str]] = []
    if timed_entries:
        # Limpiar y ajustar a duración total
        cleaned = [
            (max(0.0, s), e, txt)
            for s, e, txt in timed_entries
            if s < duration and txt is not None
        ]
        if not cleaned:
            cleaned = [(0.0, duration, "")]
        if cleaned[0][0] > 0.25:
            raw_spans.append((0.0, cleaned[0][0], ""))
        for idx, (s, e, txt) in enumerate(cleaned):
            if e is None:
                next_s = cleaned[idx + 1][0] if idx + 1 < len(cleaned) else duration
                e = next_s
            e = min(duration, e)
            if raw_spans and s < raw_spans[-1][1]:
                s = raw_spans[-1][1]
            if e <= s:
                continue
            raw_spans.append((round(s, 3), round(e, 3), txt))
        if raw_spans and raw_spans[-1][1] < duration - 0.05:
            raw_spans.append((raw_spans[-1][1], round(duration, 3), ""))
    else:
        lines = plain_lines or MOCK_LYRICS
        beats_total = max(1, int(round(duration / beat_sec)))
        n_lines = max(1, len(lines))
        # Distribuir versos intentando alinear al pulso
        beats_per_line = max(1, beats_total // n_lines)
        cursor = 0.0
        for idx, txt in enumerate(lines):
            if idx == n_lines - 1:
                end_t = duration
            else:
                end_t = min(duration, round((idx + 1) * beats_per_line * beat_sec, 3))
            if end_t <= cursor:
                continue
            raw_spans.append((round(cursor, 3), round(end_t, 3), txt))
            cursor = end_t
        if raw_spans and raw_spans[-1][1] < duration - 0.01:
            last_s, _, last_txt = raw_spans[-1]
            raw_spans[-1] = (last_s, round(duration, 3), last_txt)

    # Estrategia de consistencia visual: 1 estrofa = cada 2 segmentos (misma semilla y keyframe_ref)
    for idx, (start_t, end_t, frase) in enumerate(raw_spans):
        estrofa = (idx // 2) + 1
        semilla = base_seed + (estrofa - 1) * 101
        keyframe_ref = f"estrofa_{estrofa:02d}_seed_{semilla}"
        tpl = SCENE_TEMPLATES[(estrofa - 1) % len(SCENE_TEMPLATES)]

        is_first = idx == 0
        is_estrofa_change = idx > 0 and ((idx % 2) == 0)
        is_remate = (idx == len(raw_spans) - 1) or (idx > 0 and idx % 4 == 3)

        if is_first:
            transicion = "fade"
        elif is_remate:
            transicion = "flash"
        elif is_estrofa_change:
            transicion = "glitch_cut" if estrofa % 2 == 0 else "corte_duro"
        else:
            transicion = ["wipe_izq", "slide_arriba", "corte_duro", "wipe_der"][idx % 4]

        if is_remate:
            efecto = "punch_zoom" if idx % 2 == 1 else "flash_blanco"
        elif is_estrofa_change:
            efecto = "rgb_split" if estrofa % 2 == 0 else "bloom_pulse"
        else:
            efecto = ["bloom_pulse", "shake", "ninguno", "glitch"][idx % 4]

        camara = [
            "zoom_in",
            "pan_der",
            "orbita_sutil",
            "zoom_out",
            "pan_izq",
            "tilt_arriba",
        ][idx % 6]

        tipo_plano = TIPOS_PLANO[(estrofa - 1) % len(TIPOS_PLANO)]
        beat_index = max(0, int(round(start_t / beat_sec)))

        segmentos.append(
            {
                "start": round(start_t, 3),
                "end": round(end_t, 3),
                "frase": frase,
                "escena": {
                    "id": f"e{estrofa:02d}_p{(idx % 2) + 1:02d}",
                    "estrofa": estrofa,
                    "descripcion": tpl["descripcion"],
                    "semilla": semilla,
                    "keyframe_ref": keyframe_ref,
                    "tipo_plano": tipo_plano,
                    "elementos": list(tpl["elementos"]),
                },
                "transicion": transicion,
                "efecto": efecto,
                "camara": camara,
                "remate": bool(is_remate),
                "beat_index": beat_index,
            }
        )

    return segmentos


def validate_timeline_basic(timeline: dict[str, Any]) -> list[str]:
    """Validador nativo independiente de jsonschema para auditar timeline.json."""
    errors: list[str] = []
    for key in ("version", "meta", "segmentos"):
        if key not in timeline:
            errors.append(f"Falta clave raíz obligatoria: '{key}'")
    if errors:
        return errors

    if timeline["version"] != SCHEMA_VERSION:
        errors.append(f"version debe ser '{SCHEMA_VERSION}', se recibió {timeline['version']!r}")

    meta = timeline["meta"]
    if meta.get("aspect_ratio") != "9:16":
        errors.append("meta.aspect_ratio debe ser '9:16'")
    if meta.get("width") != 1080 or meta.get("height") != 1920:
        errors.append("meta.width y meta.height deben ser 1080 y 1920")
    if not isinstance(meta.get("duration"), (int, float)) or meta["duration"] <= 0:
        errors.append("meta.duration debe ser un número > 0")
    if not isinstance(meta.get("bpm"), (int, float)) or not (40 <= meta["bpm"] <= 240):
        errors.append("meta.bpm debe estar entre 40 y 240")

    segs = timeline["segmentos"]
    if not isinstance(segs, list) or len(segs) == 0:
        errors.append("segmentos debe ser una lista no vacía")
        return errors

    hex_re = re.compile(r"^#[0-9A-Fa-f]{6}$")
    pal = meta.get("paleta", {})
    for pk in ("cielo_top", "cielo_bottom", "primario", "secundario", "acento", "texto"):
        if not isinstance(pal.get(pk), str) or not hex_re.match(pal[pk]):
            errors.append(f"meta.paleta.{pk} debe ser color hex #RRGGBB")

    prev_end = 0.0
    for i, seg in enumerate(segs):
        for req in ("start", "end", "frase", "escena", "transicion", "efecto", "camara"):
            if req not in seg:
                errors.append(f"segmentos[{i}] carece de campo obligatorio '{req}'")
        s = seg.get("start")
        e = seg.get("end")
        if not isinstance(s, (int, float)) or not isinstance(e, (int, float)):
            errors.append(f"segmentos[{i}] start/end deben ser numéricos")
            continue
        if s < 0 or e <= s:
            errors.append(f"segmentos[{i}] rango inválido start={s}, end={e}")
        if s < prev_end - 0.005:
            errors.append(f"segmentos[{i}] se solapa con segmento anterior ({s} < {prev_end})")
        prev_end = e

        if seg.get("transicion") not in TRANSICIONES:
            errors.append(f"segmentos[{i}].transicion inválida: {seg.get('transicion')!r}")
        if seg.get("efecto") not in EFECTOS:
            errors.append(f"segmentos[{i}].efecto inválido: {seg.get('efecto')!r}")
        if seg.get("camara") not in CAMARAS:
            errors.append(f"segmentos[{i}].camara inválida: {seg.get('camara')!r}")

        esc = seg.get("escena", {})
        for ek in ("id", "estrofa", "descripcion", "semilla", "keyframe_ref", "tipo_plano", "elementos"):
            if ek not in esc:
                errors.append(f"segmentos[{i}].escena carece de '{ek}'")

    if abs(prev_end - meta["duration"]) > 0.25:
        errors.append(
            f"Último segmento termina en {prev_end:.3f}s pero meta.duration es {meta['duration']:.3f}s"
        )
    return errors


def validate_timeline_with_schema(timeline: dict[str, Any], schema_path: Path) -> tuple[list[str], str]:
    errors = validate_timeline_basic(timeline)
    validator_used = "nativo"
    if not schema_path.exists():
        return errors, validator_used

    try:
        import jsonschema  # type: ignore

        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        jsonschema.validate(instance=timeline, schema=schema)
        validator_used = "nativo+jsonschema"
    except ImportError:
        validator_used = "nativo (jsonschema opcional no instalado)"
    except Exception as exc:  # jsonschema.ValidationError u otros
        errors.append(f"Error de esquema JSON Schema: {exc}")
        validator_used = "nativo+jsonschema"
    return errors, validator_used


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Genera y valida timeline.json para videos musicales verticales voxel (9:16)."
    )
    parser.add_argument("--audio", type=str, default=None, help="Ruta al archivo de audio (.wav, .mp3, etc.).")
    parser.add_argument("--lyrics", type=str, default=None, help="Ruta a archivo de letra (.srt, .lrc o .txt).")
    parser.add_argument("--estilo", choices=sorted(PALETTES.keys()), default="voxel_neon")
    parser.add_argument("--bpm", type=float, default=120.0)
    parser.add_argument("--fps", type=int, default=24)
    parser.add_argument("--duration", type=float, default=None, help="Duración forzada en segundos (usada en --mock).")
    parser.add_argument("--titulo", type=str, default="Voxel Beat Demo")
    parser.add_argument("--seed", type=int, default=42, help="Semilla base determinista.")
    parser.add_argument("--mock", action="store_true", help="Genera timeline sintético sin requerir archivo de audio.")
    parser.add_argument("--output", type=str, default="out/timeline.json")
    parser.add_argument("--schema", type=str, default=str(DEFAULT_SCHEMA_PATH))
    args = parser.parse_args()

    if not args.mock and not args.audio:
        print(
            "[ERROR] Debes indicar --audio <ruta> o activar --mock para generar un timeline de prueba.",
            file=sys.stderr,
        )
        return 2

    audio_rel: str | None = None
    if args.mock:
        duration = float(args.duration if args.duration is not None else 8.0)
    else:
        audio_path = Path(args.audio)
        duration = float(args.duration) if args.duration is not None else detect_audio_duration(audio_path)
        audio_rel = args.audio

    timed_entries: list[tuple[float, float | None, str]] | None = None
    plain_lines: list[str] | None = None
    fuente_letra = "mock" if args.mock else "ninguna"

    if args.lyrics:
        lyrics_path = Path(args.lyrics)
        if not lyrics_path.exists():
            print(f"[ERROR] Archivo de letra no encontrado: {lyrics_path}", file=sys.stderr)
            return 2
        content = lyrics_path.read_text(encoding="utf-8")
        ext = lyrics_path.suffix.lower()
        if ext == ".srt":
            timed_entries = parse_srt(content)
            fuente_letra = "srt"
        elif ext == ".lrc":
            timed_entries = parse_lrc(content)
            fuente_letra = "lrc"
        else:
            plain_lines = parse_txt(content)
            fuente_letra = "txt"
    elif not args.mock:
        # Sin letra: generar cortes rítmicos instrumentales cada 2 o 4 beats
        beat_sec = 60.0 / args.bpm
        step_beats = 4 if duration >= beat_sec * 8 else 2
        step_sec = beat_sec * step_beats
        n_cuts = max(1, int(math.ceil(duration / step_sec)))
        plain_lines = ["" for _ in range(n_cuts)]
        fuente_letra = "ninguna"

    segmentos = build_segments(
        duration=duration,
        bpm=args.bpm,
        base_seed=args.seed,
        timed_entries=timed_entries,
        plain_lines=plain_lines,
    )

    timeline: dict[str, Any] = {
        "version": SCHEMA_VERSION,
        "meta": {
            "titulo": args.titulo,
            "aspect_ratio": "9:16",
            "width": 1080,
            "height": 1920,
            "fps": args.fps,
            "bpm": round(args.bpm, 2),
            "duration": round(duration, 3),
            "audio": audio_rel,
            "estilo": args.estilo,
            "paleta": dict(PALETTES[args.estilo]),
            "fuente_letra": fuente_letra,
            "modo_mock": bool(args.mock),
        },
        "segmentos": segmentos,
    }

    errors, validator_used = validate_timeline_with_schema(timeline, Path(args.schema))
    if errors:
        print("[ERROR] timeline.json inválido:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(timeline, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    keyframes = sorted({seg["escena"]["keyframe_ref"] for seg in segmentos})
    print(
        f"[OK] timeline.json generado: {out_path} | "
        f"duración={duration:.2f}s | segmentos={len(segmentos)} | "
        f"keyframes_unicos={len(keyframes)} (reutilizados por estrofa) | "
        f"validador={validator_used}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
