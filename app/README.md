# `app/` — Local Interactive Acoustic Studio & Mobile Capture Server

Lightweight Python HTTP/JSON server (`app/server.py`) and zero-build web UI (`app/index.html`) for interactively exploring treatments, window leakage, and smartphone room capture.

## Files
- **`server.py`** — Local web server (`python3 app/server.py --port 8765`) providing:
  - Live ROM zone toggling (~50 ms updates), exact open/tilted window radiated power ($P_{\text{out}}$), and one-click full `deal.II` verification (`POST /api/verify`).
  - Guided floorplan + roof sanity-check editor with live `validate_room.py` feedback and adjoint top-2 sensitivity material questions.
  - Phone Wi-Fi handoff (`GET /mobile-upload`) with photo upload (`POST /api/upload-photos`), Farina exponential sine-sweep playback (`GET /api/sweep.wav`), and instant `.wav` deconvolution (`POST /api/upload-audio`).
  - Pure-Python VTU reader (`read_dealii_vtu_pure`) — no `vtk` system dependency required.
- **`index.html`** — Single-page Acoustic Studio UI with Consumer View / Engineer View toggle, side-by-side Before/After/Delta heatmaps, Echo Comfort Gauge, Window Open/Tilted/Closed toggle, and VLM privacy onboarding.
- **`export_static_demo.py`** — Precomputes ROM/RT60 combinations from `living_room_gable` into `docs/demo_data.json` for the zero-install GitHub Pages demo.
