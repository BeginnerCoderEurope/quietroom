#!/usr/bin/env python3
"""ISS-02: VLM photo-to-`room.json` perception pipeline with self-repair validation.

Takes 1–5 room photos, 1 user reference dimension, and an optional wall-construction
prior (ADR 002: drywall | brick_concrete | unknown), prompts a Vision-Language Model
(Gemini, OpenAI, or local Ollama via REST; or `--provider dry-run` offline), validates
the extracted geometry with `perception/validate_room.py` (with automatic error-feedback
repair retries), and writes a validated `room.json` ready for `meshing/auto_zones.py`
and `meshing/build_room.py`.
"""

import argparse
import base64
import json
import mimetypes
import os
import re
import sys
from pathlib import Path

import requests

from perception.validate_room import validate_room
from quietroom_common.materials import MATERIAL_CATALOG


SYSTEM_PROMPT = f"""You are QuietRoom's 3D acoustic geometry perception module.
Given 1–5 indoor room photos, a user-provided reference dimension, and an optional
wall construction hint, output ONLY a single valid JSON object conforming to
QuietRoom's `room.schema.json`. Do not output markdown prose outside the JSON.

Allowed material names ONLY: {sorted(MATERIAL_CATALOG.keys())}

Rules:
1. All coordinates and sizes are in METERS (m), Z-up, floor at z = 0.
2. `footprint_m`: ordered 2D CCW polygon vertices [[x, y], ...] starting near [0, 0].
3. `roof`:
   - Flat ceiling: {{"type": "flat", "height_m": <m>}}
   - Single-slope roof: {{"type": "shed", "eaves_height_m": <m>, "ridge_height_m": <m>, "slope_axis": "x"|"y"}}
   - Pitched gable roof: {{"type": "gable", "eaves_height_m": <m>, "ridge_height_m": <m>, "slope_axis": "x"|"y"}}
4. `floor_patches`: thin 2D carpets/rugs on z=0. Must NOT overlap floor-resting furniture.
5. `wall_patches`: windows (`glass_window`), curtains/shades (`heavy_curtains`), doors (`wood_door`) lying strictly on a room wall and below the roof height.
6. `furniture`: ONLY large solid/absorptive volumes (sofas, beds, wardrobes, bookshelves). Ignore small chairs/coffee tables.
7. `sources` and `probes`: place at least 1 speaker (`sources`) and 1 listening seat (`probes`) strictly inside the air volume and outside all furniture.
8. `material_confidence`: object mapping surface names ("floor", "walls", "roof", etc.) to confidence in [0.0, 1.0]. Use <= 0.6 for painted walls when drywall vs. concrete cannot be visually distinguished.
"""


def encode_image_b64(img_path: Path) -> tuple[str, str]:
    mime, _ = mimetypes.guess_type(str(img_path))
    mime = mime or "image/jpeg"
    data = base64.b64encode(img_path.read_bytes()).decode("ascii")
    return mime, data


def extract_json_object(raw_text: str) -> dict:
    cleaned = raw_text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, flags=re.DOTALL)
    if fence:
        cleaned = fence.group(1)
    else:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end != -1:
            cleaned = cleaned[start : end + 1]
    return json.loads(cleaned)


def call_vlm(provider: str, model: str, images: list[Path], user_prompt: str) -> str:
    if provider == "gemini":
        api_key = os.environ.get("GEMINI_API_KEY")
        if not api_key:
            raise RuntimeError("GEMINI_API_KEY environment variable is not set.")
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
        parts = [{"text": SYSTEM_PROMPT + "\n\n" + user_prompt}]
        for img in images:
            mime, b64 = encode_image_b64(img)
            parts.append({"inline_data": {"mime_type": mime, "data": b64}})
        payload = {
            "contents": [{"parts": parts}],
            "generationConfig": {"temperature": 0.1, "responseMimeType": "application/json"},
        }
        resp = requests.post(url, json=payload, timeout=120)
        resp.raise_for_status()
        return resp.json()["candidates"][0]["content"]["parts"][0]["text"]

    if provider == "openai":
        api_key = os.environ.get("OPENAI_API_KEY")
        if not api_key:
            raise RuntimeError("OPENAI_API_KEY environment variable is not set.")
        content = [{"type": "text", "text": user_prompt}]
        for img in images:
            mime, b64 = encode_image_b64(img)
            content.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}})
        payload = {
            "model": model,
            "temperature": 0.1,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": content},
            ],
        }
        resp = requests.post(
            "https://api.openai.com/v1/chat/completions",
            headers={"Authorization": f"Bearer {api_key}"},
            json=payload,
            timeout=120,
        )
        resp.raise_for_status()
        return resp.json()["choices"][0]["message"]["content"]

    if provider == "ollama":
        host = os.environ.get("OLLAMA_HOST", "http://localhost:11434")
        b64_list = [encode_image_b64(img)[1] for img in images]
        payload = {
            "model": model,
            "stream": False,
            "format": "json",
            "prompt": SYSTEM_PROMPT + "\n\n" + user_prompt,
            "images": b64_list,
        }
        resp = requests.post(f"{host}/api/generate", json=payload, timeout=180)
        resp.raise_for_status()
        return resp.json()["response"]

    raise ValueError(f"Unsupported provider: {provider}")


def apply_priors_and_scale(room: dict, wall_type: str, ref_length_m: float | None) -> dict:
    room["wall_construction"] = wall_type
    defaults = room.setdefault("default_materials", {})
    conf = room.setdefault("material_confidence", {})

    # Apply ADR 002 wall-construction prior when user specifies it
    if wall_type == "brick_concrete":
        defaults["walls"] = "brick_concrete"
        conf["walls"] = max(float(conf.get("walls", 0.5)), 0.85)
    elif wall_type == "drywall":
        defaults["walls"] = "painted_gypsum"
        conf["walls"] = max(float(conf.get("walls", 0.5)), 0.85)

    # Optional uniform XY rescaling to match user-provided room length along x
    if ref_length_m and ref_length_m > 0:
        xs = [p[0] for p in room["footprint_m"]]
        cur_lx = max(xs) - min(xs)
        if cur_lx > 1e-3 and abs(cur_lx - ref_length_m) / ref_length_m > 0.01:
            scale = ref_length_m / cur_lx
            room["footprint_m"] = [[round(p[0] * scale, 3), round(p[1] * scale, 3)] for p in room["footprint_m"]]
            for fp in room.get("floor_patches", []):
                fp["origin_m"] = [round(fp["origin_m"][0] * scale, 3), round(fp["origin_m"][1] * scale, 3)]
                fp["size_m"] = [round(fp["size_m"][0] * scale, 3), round(fp["size_m"][1] * scale, 3)]
            for wp in room.get("wall_patches", []):
                wp["wall_coord_m"] = round(wp["wall_coord_m"] * scale, 3)
                wp["u_origin_m"] = round(wp["u_origin_m"] * scale, 3)
                wp["width_m"] = round(wp["width_m"] * scale, 3)
            for furn in room.get("furniture", []):
                furn["origin_m"][0] = round(furn["origin_m"][0] * scale, 3)
                furn["origin_m"][1] = round(furn["origin_m"][1] * scale, 3)
                furn["size_m"][0] = round(furn["size_m"][0] * scale, 3)
                furn["size_m"][1] = round(furn["size_m"][1] * scale, 3)
            for grp in ("sources", "probes"):
                for item in room.get(grp, []):
                    item["position_m"][0] = round(item["position_m"][0] * scale, 3)
                    item["position_m"][1] = round(item["position_m"][1] * scale, 3)
    return room


def dry_run_sample(room_name: str, ref_length_m: float | None, wall_type: str) -> dict:
    """Offline deterministic fixture simulating a VLM extraction for pipeline testing."""
    lx = ref_length_m or 5.2
    ly = round(lx * 0.78, 2)
    room = {
        "room_name": room_name,
        "mesh_element_size_m": 0.35,
        "footprint_m": [[0.0, 0.0], [lx, 0.0], [lx, ly], [0.0, ly]],
        "default_materials": {"floor": "hardwood_floor", "walls": "painted_gypsum", "roof": "timber_roof"},
        "wall_construction": wall_type,
        "material_confidence": {"floor": 0.90, "walls": 0.55, "roof": 0.80, "curtains": 0.85},
        "roof": {"type": "gable", "eaves_height_m": 2.25, "ridge_height_m": 3.35, "slope_axis": "y"},
        "floor_patches": [
            {"name": "center_rug", "material": "carpet_thick", "origin_m": [1.0, 0.9], "size_m": [2.2, 2.0]}
        ],
        "wall_patches": [
            {
                "name": "curtained_window",
                "material": "heavy_curtains",
                "wall_axis": "x",
                "wall_coord_m": 0.0,
                "u_origin_m": 0.9,
                "z_origin_m": 0.7,
                "width_m": 2.1,
                "height_m": 1.4,
                "treatable": False,
            },
            {
                "name": "room_door",
                "material": "wood_door",
                "wall_axis": "y",
                "wall_coord_m": 0.0,
                "u_origin_m": 0.35,
                "z_origin_m": 0.0,
                "width_m": 0.9,
                "height_m": 2.0,
                "treatable": False,
            },
        ],
        "furniture": [
            {"name": "living_sofa", "material": "upholstered_sofa", "origin_m": [3.5, 1.0, 0.0], "size_m": [0.95, 2.1, 0.85]}
        ],
        "sources": [{"id": "speaker_left", "position_m": [0.6, 0.6, 0.5], "volume_velocity_m3_s": 0.001, "gaussian_sigma_m": 0.2}],
        "probes": [{"id": "main_seat", "position_m": [3.2, 2.0, 1.15]}],
    }
    return apply_priors_and_scale(room, wall_type, ref_length_m)


def main():
    parser = argparse.ArgumentParser(description="Extract validated room.json from 1-5 room photos via VLM.")
    parser.add_argument("--room-name", type=str, required=True)
    parser.add_argument("--images", type=Path, nargs="*", default=[], help="1-5 input room photos")
    parser.add_argument("--ref-dim", type=str, default="room_length_m=5.2", help="Reference dimension note for VLM")
    parser.add_argument("--ref-length-m", type=float, default=None, help="Optional exact room X length (m) for post-scaling")
    parser.add_argument("--wall-type", choices=["drywall", "brick_concrete", "unknown"], default="unknown")
    parser.add_argument("--provider", choices=["gemini", "openai", "ollama", "dry-run"], default="dry-run")
    parser.add_argument("--model", type=str, default="gemini-2.5-flash")
    parser.add_argument("--max-retries", type=int, default=2)
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()

    if args.provider == "dry-run":
        room = dry_run_sample(args.room_name, args.ref_length_m, args.wall_type)
        errors, warnings = validate_room(room)
        attempts = 1
    else:
        if not args.images:
            raise ValueError("--images is required unless --provider dry-run is used.")
        prompt = (
            f"Room name: {args.room_name}\n"
            f"User reference dimension: {args.ref_dim}\n"
            f"User wall construction hint: {args.wall_type}\n"
            "Extract the complete 3D room.json now."
        )
        room = None
        errors, warnings = [], []
        attempts = 0
        for attempt in range(1, args.max_retries + 2):
            attempts = attempt
            raw = call_vlm(args.provider, args.model, args.images, prompt)
            room = extract_json_object(raw)
            room["room_name"] = args.room_name
            room = apply_priors_and_scale(room, args.wall_type, args.ref_length_m)
            errors, warnings = validate_room(room)
            if not errors:
                break
            err_text = "\n".join(f"- {e}" for e in errors)
            prompt += f"\n\nPrevious JSON failed geometric validation:\n{err_text}\nFix all errors and return corrected JSON only."

    if errors:
        for e in errors:
            print(f"ERROR: {e}")
        sys.exit(1)

    args.out_dir.mkdir(parents=True, exist_ok=True)
    room_path = args.out_dir / "room.json"
    room_path.write_text(json.dumps(room, indent=2) + "\n", encoding="utf-8")

    meta = {
        "provider": args.provider,
        "model": args.model,
        "attempts": attempts,
        "wall_construction": args.wall_type,
        "ref_dim": args.ref_dim,
        "n_images": len(args.images),
        "warnings": warnings,
    }
    (args.out_dir / "perception_meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    print(f"Extracted & validated room.json ({args.provider}, {attempts} attempt(s)) -> {room_path}")
    print(f"  Materials: {room['default_materials']} | Confidence: {room.get('material_confidence', {})}")


if __name__ == "__main__":
    main()
