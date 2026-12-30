# sd — Skill `music-video-voxel` (9:16)

Skill reutilizable y pipeline auditable para generar videos musicales verticales (`1080x1920`, `9:16`) sincronizados con audio y letra, en estética bloque/voxel con tipografía grande, cortes al ritmo y remates visuales.

## Estructura

- `.agents/skills/music-video-voxel/SKILL.md`: instrucciones para agentes (entradas, regla obligatoria de `timeline.json` primero, consistencia por estrofa, efectos y QA).
- `.agents/skills/music-video-voxel/references/timeline.schema.json`: JSON Schema Draft 2020-12 con `start`, `end`, `frase`, `escena`, `transicion`, `efecto` y `camara`.
- `scripts/build_timeline.py`: genera y valida `timeline.json` desde audio + letra (`.srt`/`.lrc`/`.txt`) o modo `--mock`.
- `scripts/render_video.py`: renderiza el `.mp4` `9:16` reutilizando keyframes voxel por estrofa (`Pillow` + `ffmpeg`, con fallback limpio a `ffmpeg` puro si falta `Pillow`).
- `scripts/qa_video.py`: verifica tamaño, resolución `1080x1920`, pista de audio, duración y detección de frames en negro (`blackdetect`).
- `assets/sample/`: audio sintético original de 8 s (`sample_beat.wav`, 120 BPM, sin licencias externas) y letra sincronizada (`sample_lyrics.lrc`).
- `.github/workflows/test-music-video-skill.yml`: prueba de extremo a extremo en GitHub Actions y subida de los `.mp4` como artefactos.

## Uso rápido

```bash
python3 scripts/build_timeline.py \
  --audio assets/sample/sample_beat.wav \
  --lyrics assets/sample/sample_lyrics.lrc \
  --estilo voxel_neon --bpm 120 --output out/timeline.json

python3 scripts/render_video.py \
  --timeline out/timeline.json \
  --audio assets/sample/sample_beat.wav \
  --output out/video_voxel.mp4

python3 scripts/qa_video.py \
  --video out/video_voxel.mp4 \
  --timeline out/timeline.json \
  --report out/qa_report.json
```

Sin audio local, puedes probar con `--mock`:

```bash
python3 scripts/build_timeline.py --mock --duration 8 --output out/timeline_mock.json
python3 scripts/render_video.py --timeline out/timeline_mock.json --dry-run
```

## Cómo probar desde Android con Remote Agents

1. Abre este repositorio en tu sesión móvil de **Remote Agents** (o desde GitHub en el navegador de Android).
2. Pide al agente: *"Ejecuta el workflow `test-music-video-skill.yml` (o los 3 scripts con `assets/sample/sample_beat.wav`) y pásame el estado de QA"*.
3. Si quieres probar otra paleta sin tocar código, ve a **Actions → Test Music Video Voxel Skill → Run workflow** y elige `estilo` (`voxel_neon`, `voxel_sunset`, `voxel_forest`, `voxel_cyber`, `voxel_retro`).
4. Al terminar el run, descarga el artefacto `music-video-voxel-output` desde la app/web de GitHub para reproducir `video_voxel.mp4`, `video_voxel_fallback.mp4` y revisar `qa_report.json` desde tu Android.

## Limitaciones del runner de GitHub (`ubuntu-latest`)

- **Sin GPU**: el render es 100 % CPU; por eso el pipeline genera keyframes voxel reutilizables a `270x480` escalados con `NEAREST` a `1080x1920` (rápido y nítido) y usa `24 fps` con `libx264 -preset veryfast`.
- **Dependencias no preinstaladas**: `ffmpeg`, `fonts-dejavu-core`, `pillow` y `jsonschema` se instalan en cada ejecución del workflow (sin `ffmpeg` el render se detiene reportando el binario faltante; sin `pillow` cae al modo `ffmpeg-fallback` más simple).
- **Retención y vista previa**: GitHub Actions conserva el artefacto por 14 días (`retention-days: 14`) y lo entrega comprimido en `.zip`, por lo que en Android conviene descargarlo o usar un gestor de archivos para abrir el `.mp4`.
- **Sin audio con voz ni generación de modelos pesados**: la prueba de CI usa el fixture sintético ligero de `assets/sample/`; para canciones completas de varios minutos conviene subir el timeout del job o renderizar por estrofas cacheadas.
