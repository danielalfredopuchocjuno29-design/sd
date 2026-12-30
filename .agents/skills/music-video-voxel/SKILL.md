---
name: music-video-voxel
description: Genera videos musicales verticales (9:16, 1080x1920) sincronizados con audio y letra en estética bloque/voxel, tipografía grande en zona segura, cortes al ritmo y remates visuales. Obliga a construir primero un timeline.json validado, reutilizar planos/semillas/keyframes por estrofa y ejecutar QA automático con ffmpeg/ffprobe.
---

# Music Video Voxel (9:16)

Skill reutilizable para producir videos musicales verticales (`1080x1920`, `9:16`) con estética bloque/voxel (shading de 3 caras, skyline/escenarios cúbicos, baja resolución escalada con `NEAREST` para bloques nítidos), tipografía grande de alto contraste, cortes al ritmo y remates visuales.

## 1. Entradas aceptadas

Antes de empezar, reúne o confirma estas entradas:

| Entrada | Obligatoria | Formatos / Valores | Notas |
| --- | --- | --- | --- |
| `audio` | Sí (salvo `--mock`) | `.wav`, `.mp3`, `.m4a`, `.ogg`, `.flac` | Si no hay audio disponible en el repo, usar `--mock` o `assets/sample/sample_beat.wav`. |
| `letra` | No | `.srt`, `.lrc`, `.txt` o cadena vacía | `.srt`/`.lrc` respetan timestamps reales; `.txt` distribuye versos sobre el ritmo (`bpm`). |
| `estilo` / `paleta` | No | `voxel_neon` (default), `voxel_sunset`, `voxel_forest`, `voxel_cyber`, `voxel_retro` | También acepta override hex en `paleta` dentro de `timeline.json`. |
| `bpm` | No | Número entre `40` y `240` (default `120`) | Se usa para alinear cortes y transiciones al pulso. |
| `fps` | No | `12`–`60` (default `24`) | `24` fps ofrece estética ágil y tiempos de render cortos en CI/cloud. |

## 2. Regla obligatoria: generar primero `timeline.json`

**Nunca renderices video directamente desde audio y letra sin pasar antes por `timeline.json`.**

1. Genera el archivo `timeline.json` con `scripts/build_timeline.py`.
2. Valídalo contra [timeline.schema.json](references/timeline.schema.json) (campos obligatorios en cada segmento: `start`, `end`, `frase`, `escena`, `transicion`, `efecto`, `camara`).
3. Revisa que:
   - No existan huecos temporales negativos ni solapamientos (`start < end`, orden ascendente).
   - La suma de segmentos cubra la duración total del audio (`meta.duration`).
   - Todas las frases sean legibles en pantalla vertical (ideal ≤ 6–8 palabras por corte; saltos automáticos si son largas).
4. Solo cuando `timeline.json` sea válido, ejecuta el renderizado (`scripts/render_video.py`).

Este paso separa la dirección creativa/sincronización del motor de render, haciendo el pipeline auditable, editable por humanos/agentes y reproducible.

## 3. Estrategia de consistencia visual (reutilizar en vez de regenerar)

Para evitar parpadeos incoherentes, saltos de estilo o gasto excesivo de cómputo/tokens:

- **Semilla y keyframe por estrofa**: cada `estrofa` (agrupación de versos consecutivos o bloque de 2–4 cortes) comparte exactamente la misma `escena.semilla` y la misma `escena.keyframe_ref`.
- **Caché de planos base**: `render_video.py` genera un único keyframe voxel base por cada `keyframe_ref` y lo almacena en caché (en disco y memoria).
- **Variación barata y controlada**: los cambios dentro de una misma estrofa no regeneran el mundo voxel desde cero; solo aplican `camara`, `efecto`, pulso al ritmo, partículas de remate y la nueva `frase`.
- **Cambio de mundo solo al cambiar de estrofa**: reserva los cambios de `semilla` y paleta principal para nuevas estrofas, puentes o drops (`remate: true`).

## 4. Tipografía, cortes, transiciones y efectos

- **Zona segura 9:16 (`1080x1920`)**: mantiene texto centrado con márgenes laterales `≥ 90px` y evita los `260px` superiores y `380px` inferiores para no chocar con UI de Shorts/Reels/TikTok.
- **Legibilidad**: tipografía bold grande (`≥ 64px`, escalado dinámico), sombra sólida tipo bloque o trazo grueso de alto contraste sobre el fondo voxel.
- **Cortes al ritmo (`transicion`)**:
  - `corte_duro`: impacto limpio al beat (preferido en estribillos y drops).
  - `flash`: destello breve de entrada para remates.
  - `wipe_izq` / `wipe_der` / `slide_arriba`: barridos rápidos entre frases de la misma estrofa.
  - `fade`: apertura/cierre de estrofa o intro/outro.
  - `glitch_cut`: corte con desplazamiento RGB/horizontal en cambios bruscos.
- **Efectos y remates (`efecto`)**:
  - `ninguno`: movimiento base limpio.
  - `punch_zoom`: golpe de zoom elástico en el inicio del pulso (`remate: true`).
  - `shake`: sacudida breve en percusión/drop.
  - `flash_blanco`: destello de impacto de 2–3 frames.
  - `glitch` / `rgb_split`: separación de canales o rebanadas horizontales.
  - `bloom_pulse`: pulso de brillo/saturación en cada beat.
  - `pixelate`: bloqueado extra transitorio de transición retro.
- **Movimiento de cámara (`camara`)**: `estatica`, `zoom_in`, `zoom_out`, `pan_izq`, `pan_der`, `tilt_arriba`, `tilt_abajo`, `orbita_sutil`.

## 5. Flujo ejecutable estándar

Ejecuta estos tres pasos desde la raíz del repositorio:

```bash
# 1) Construir y validar timeline.json (reemplaza por tu audio/letra o usa --mock)
python3 scripts/build_timeline.py \
  --audio assets/sample/sample_beat.wav \
  --lyrics assets/sample/sample_lyrics.lrc \
  --estilo voxel_neon \
  --bpm 120 \
  --output out/timeline.json

# 2) Renderizar video 9:16 (usa Pillow + ffmpeg; si falta Pillow cae a ffmpeg puro)
python3 scripts/render_video.py \
  --timeline out/timeline.json \
  --audio assets/sample/sample_beat.wav \
  --output out/video_voxel.mp4

# 3) QA automático (duración, audio, resolución 1080x1920, frames negros)
python3 scripts/qa_video.py \
  --video out/video_voxel.mp4 \
  --timeline out/timeline.json \
  --report out/qa_report.json
```

### Modo sin audio (`--mock`) y diagnóstico

```bash
python3 scripts/build_timeline.py --mock --duration 8 --output out/timeline.json
python3 scripts/render_video.py --timeline out/timeline.json --dry-run
```

## 6. QA automático obligatorio

Un render no se considera terminado hasta que `scripts/qa_video.py` devuelva código `0` verificando:

1. **Existencia y tamaño**: el `.mp4` existe y no está vacío.
2. **Resolución y formato**: exactamente `1080x1920` (`9:16`) con pista de video válida.
3. **Pista de audio**: presente y decodificable (salvo cuando se pasa explícitamente `--allow-silent` en pruebas sin audio).
4. **Duración**: coincide con `meta.duration` de `timeline.json` dentro de la tolerancia (`±0.5s` por defecto).
5. **Frames en negro**: usa `blackdetect` de `ffmpeg` para fallar o alertar si hay tramos en negro prolongados.

Si falta `ffmpeg`, `ffprobe`, `Pillow` o una fuente del sistema, el script debe **reportar exactamente qué dependencia faltó** y el comando mínimo para instalarla, sin fallar en silencio.
