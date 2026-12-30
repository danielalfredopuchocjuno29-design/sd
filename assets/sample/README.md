# Fixtures de prueba (`assets/sample/`)

- `sample_beat.wav`: audio sintético original de **8.0 s a 120 BPM** (mono, 22050 Hz, 16-bit PCM, ~345 KB) generado matemáticamente con Python (`wave`, `struct`, `math`). Sin muestras externas ni restricciones de licencia (CC0 / dominio público).
- `sample_lyrics.lrc`: letra de prueba sincronizada con los 4 compases de `sample_beat.wav`.

Estos archivos permiten validar de punta a punta el pipeline (`build_timeline.py` → `render_video.py` → `qa_video.py`) tanto en local como en GitHub Actions.
