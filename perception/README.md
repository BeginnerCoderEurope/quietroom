# `perception/` — Tier 1: Photos to Validated 3D `room.json`

The **only probabilistic AI tier** in QuietRoom. Converts 1–5 consumer room photos + 1 reference wall/ceiling dimension into a deterministic, schema-validated `room.json` ready for 3D meshing.

## Files
- **`extract_room.py`** — Multimodal VLM extractor (supports Gemini, OpenAI, local Ollama, and `--dry-run`). Rescales geometry to the user's reference length, applies wall-construction priors (`ADR 002`), and runs an automatic `validate_room.py` self-repair loop.
- **`validate_room.py`** — Strict validator combining `jsonschema` (`schemas/room.schema.json`) with 3D geometric sanity checks (self-intersecting polygons, overlapping patches/furniture, roof-piercing elements, probes/sources trapped inside furniture).
- **`generate_synth_benchmark.py`** — Generates a 24-room synthetic sloped-roof (flat/shed/gable) & furnished VLM perception benchmark pack + prediction evaluator.

## Quick Commands
```bash
python3 -m perception.validate_room examples/gable_living_room/room.json
python3 -m perception.extract_room --images photo1.jpg photo2.jpg --ref-dim 2.5 --wall-type brick_concrete --out data/02_perception/my_room/room.json
```
