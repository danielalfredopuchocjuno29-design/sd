#!/usr/bin/env python3
"""QA automático para videos musicales verticales (9:16, 1080x1920).

Verifica:
1. Existencia y tamaño del archivo de video.
2. Pista de video y resolución exacta 1080x1920.
3. Presencia de pista de audio (salvo --allow-silent).
4. Duración comparada con timeline.json (si se proporciona).
5. Detección básica de frames en negro con ffmpeg (blackdetect).
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

EXPECTED_WIDTH = 1080
EXPECTED_HEIGHT = 1920


def probe_media(ffprobe_bin: str, video_path: Path) -> dict[str, Any]:
    cmd = [
        ffprobe_bin,
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(video_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"ffprobe falló: {proc.stderr.strip()}")
    return json.loads(proc.stdout)


def detect_black_segments(
    ffmpeg_bin: str,
    video_path: Path,
    min_duration: float = 0.2,
    pix_th: float = 0.06,
) -> list[dict[str, float]]:
    cmd = [
        ffmpeg_bin,
        "-hide_banner",
        "-i",
        str(video_path),
        "-vf",
        f"blackdetect=d={min_duration:.2f}:pix_th={pix_th:.2f}",
        "-an",
        "-f",
        "null",
        "-",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg blackdetect falló: {proc.stderr.strip()}")

    pattern = re.compile(
        r"black_start:(?P<start>[0-9.]+)\s+black_end:(?P<end>[0-9.]+)\s+black_duration:(?P<dur>[0-9.]+)"
    )
    results: list[dict[str, float]] = []
    for match in pattern.finditer(proc.stderr):
        results.append(
            {
                "start": float(match.group("start")),
                "end": float(match.group("end")),
                "duration": float(match.group("dur")),
            }
        )
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Ejecuta QA automático sobre el video generado.")
    parser.add_argument("--video", type=str, required=True, help="Ruta al archivo .mp4 a verificar.")
    parser.add_argument("--timeline", type=str, default=None, help="Ruta opcional a timeline.json.")
    parser.add_argument("--report", type=str, default=None, help="Ruta opcional para guardar reporte JSON.")
    parser.add_argument("--duration-tolerance", type=float, default=0.6)
    parser.add_argument("--max-black-ratio", type=float, default=0.05)
    parser.add_argument("--allow-silent", action="store_true")
    args = parser.parse_args()

    ffmpeg_bin = shutil.which("ffmpeg")
    ffprobe_bin = shutil.which("ffprobe")
    missing = [name for name, path in (("ffmpeg", ffmpeg_bin), ("ffprobe", ffprobe_bin)) if not path]
    if missing:
        print(
            f"[ERROR] Faltan dependencias críticas para QA: {', '.join(missing)}.\n"
            "  Instala con: sudo apt-get install -y ffmpeg (o pkg install ffmpeg en Termux).",
            file=sys.stderr,
        )
        return 2

    video_path = Path(args.video)
    checks: list[dict[str, Any]] = []

    def record(name: str, passed: bool, detail: str) -> None:
        checks.append({"check": name, "passed": passed, "detail": detail})
        status = "PASS" if passed else "FAIL"
        print(f"[{status}] {name}: {detail}")

    if not video_path.exists():
        record("archivo_existe", False, f"No encontrado: {video_path}")
        return 1

    size_bytes = video_path.stat().st_size
    record("archivo_no_vacio", size_bytes > 0, f"{size_bytes} bytes")

    assert ffprobe_bin and ffmpeg_bin
    info = probe_media(ffprobe_bin, video_path)
    streams = info.get("streams", [])
    fmt = info.get("format", {})

    v_streams = [s for s in streams if s.get("codec_type") == "video"]
    a_streams = [s for s in streams if s.get("codec_type") == "audio"]

    record("pista_video", len(v_streams) >= 1, f"{len(v_streams)} pista(s) de video")
    if v_streams:
        vs = v_streams[0]
        w = int(vs.get("width", 0))
        h = int(vs.get("height", 0))
        codec = vs.get("codec_name", "desconocido")
        record(
            "resolucion_9_16",
            w == EXPECTED_WIDTH and h == EXPECTED_HEIGHT,
            f"{w}x{h} (esperado {EXPECTED_WIDTH}x{EXPECTED_HEIGHT}, codec={codec})",
        )

    if args.allow_silent:
        record("pista_audio", True, f"{len(a_streams)} pista(s) (--allow-silent activo)")
    else:
        audio_detail = (
            f"{len(a_streams)} pista(s), codec={a_streams[0].get('codec_name', '?')}"
            if a_streams
            else "sin pista de audio"
        )
        record("pista_audio", len(a_streams) >= 1, audio_detail)

    actual_duration = float(fmt.get("duration", 0.0) or 0.0)
    expected_duration: float | None = None
    if args.timeline:
        tl_path = Path(args.timeline)
        if tl_path.exists():
            tl = json.loads(tl_path.read_text(encoding="utf-8"))
            expected_duration = float(tl["meta"]["duration"])
            diff = abs(actual_duration - expected_duration)
            record(
                "duracion",
                diff <= args.duration_tolerance,
                f"real={actual_duration:.3f}s, esperada={expected_duration:.3f}s, dif={diff:.3f}s",
            )
        else:
            record("duracion", False, f"timeline.json no encontrado: {tl_path}")
    else:
        record("duracion", actual_duration > 0.0, f"real={actual_duration:.3f}s")

    black_segs = detect_black_segments(ffmpeg_bin, video_path)
    total_black = sum(seg["duration"] for seg in black_segs)
    black_ratio = total_black / max(0.001, actual_duration)
    black_ok = black_ratio <= args.max_black_ratio
    record(
        "frames_en_negro",
        black_ok,
        f"total_negro={total_black:.3f}s ({black_ratio * 100:.1f}%, máximo={args.max_black_ratio * 100:.1f}%, tramos={len(black_segs)})",
    )

    overall_pass = all(c["passed"] for c in checks)
    report_data = {
        "video": str(video_path),
        "passed": overall_pass,
        "duration": actual_duration,
        "expected_duration": expected_duration,
        "size_bytes": size_bytes,
        "black_segments": black_segs,
        "checks": checks,
    }

    if args.report:
        rp = Path(args.report)
        rp.parent.mkdir(parents=True, exist_ok=True)
        rp.write_text(json.dumps(report_data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"[INFO] Reporte QA guardado en: {rp}")

    return 0 if overall_pass else 1


if __name__ == "__main__":
    raise SystemExit(main())
