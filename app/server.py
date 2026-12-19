#!/usr/bin/env python3
"""Track A (ISS-16, ISS-17, ISS-19): Interactive QuietRoom Web Server.

Exposes the real QuietRoom pipeline over HTTP+JSON with zero external web frameworks:
  - GET  /                    : Interactive QuietRoom web UI (app/index.html)
  - GET  /api/state           : Current room, zones, baseline metrics, and ROM readiness
  - POST /api/validate-room   : Live `perception/validate_room.py` sanity check (ISS-19)
  - POST /api/simulate-rom    : Millisecond Greedy RBM zone-toggle heatmap + seat metrics + RT60 (ISS-16)
  - POST /api/verify-dealii   : One-click full `deal.II` C++ re-simulation & accuracy badge (ISS-16)
  - POST /api/calibrate-sweep : Guided sparse-sweep calibration toggle + tightened uncertainty band (ISS-17)
"""

import base64
import json
import math
import os
import socket
import struct
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree

BASE = Path(__file__).resolve().parents[1]

from optimization.rt60_midhigh import PAIN_POINT_ROUTING, check_flutter_echo, compute_room_geometry, evaluate_rt60
from perception.validate_room import validate_room
from quietroom_common.materials import MATERIAL_CATALOG
from rom.pod_galerkin import compute_domain_rms_spl, evaluate_admittance, load_snapshots, solve_rom
from rom.uncertainty_bounds import fast_rom_spl_curve, sample_uncertain_materials


def detect_lan_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


MOBILE_UPLOAD_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>QuietRoom — Phone Photo Upload</title>
  <style>
    body { background: #0f172a; color: #f1f5f9; font-family: system-ui, sans-serif; padding: 20px; max-width: 480px; margin: auto; }
    .card { background: #1e293b; border: 1px solid #334155; border-radius: 14px; padding: 18px; }
    h1 { font-size: 1.25rem; margin-bottom: 6px; }
    p { color: #94a3b8; font-size: 0.9rem; margin-bottom: 14px; }
    input[type=file] { width: 100%; padding: 12px; background: #0f172a; border: 1px dashed #38bdf8; border-radius: 10px; color: #e2e8f0; margin-bottom: 14px; }
    button { width: 100%; padding: 13px; border: 0; border-radius: 10px; background: #38bdf8; color: #0f172a; font-weight: 700; font-size: 1rem; cursor: pointer; }
    #msg { margin-top: 12px; font-size: 0.9rem; color: #4ade80; }
  </style>
</head>
<body>
  <div class="card">
    <h1>QuietRoom Photo Handoff</h1>
    <p>Select 1–5 living-room photos from your phone. They transfer directly over your local Wi-Fi to your laptop — nothing is sent to any cloud unless you choose a Cloud AI provider on your laptop.</p>
    <input id="files" type="file" accept="image/*" multiple />
    <button onclick="upload()">Send Photos to Laptop</button>
    <div id="msg"></div>
  </div>
  <script>
    async function upload() {
      const inp = document.getElementById('files');
      const msg = document.getElementById('msg');
      if (!inp.files.length) { msg.style.color='#fbbf24'; msg.textContent='Please choose 1–5 photos first.'; return; }
      msg.style.color='#38bdf8'; msg.textContent='Sending ' + inp.files.length + ' photo(s)...';
      const photos = [];
      for (const f of Array.from(inp.files).slice(0, 5)) {
        const b64 = await new Promise((res) => {
          const r = new FileReader();
          r.onload = () => res(r.result.split(',')[1]);
          r.readAsDataURL(f);
        });
        photos.push({ name: f.name, data_b64: b64 });
      }
      const r = await fetch('/api/upload-photos', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({ photos })
      });
      const d = await r.json();
      if (r.ok) { msg.style.color='#4ade80'; msg.textContent='Sent ' + d.saved.length + ' photo(s)! You can return to your laptop.'; }
      else { msg.style.color='#f87171'; msg.textContent='Upload failed: ' + (d.error || 'unknown error'); }
    }
  </script>
</body>
</html>"""


def read_dealii_vtu_pure(path: Path) -> tuple[np.ndarray, dict[str, np.ndarray]]:
    """Pure-Python reader for deal.II binary zlib-compressed .vtu files (no vtk dependency)."""
    root = ET.parse(path).getroot()
    piece = root.find(".//Piece")

    def decode_da(da):
        txt = "".join(da.text.split())
        # VTK XML binary puts header + compressed payload as two concatenated base64 blocks
        if "==" in txt[:-2]:
            h_b64, d_b64 = txt.split("==", 1)
            hdr = base64.b64decode(h_b64 + "==")
            comp = base64.b64decode(d_b64)
        elif "=" in txt[:-1]:
            h_b64, d_b64 = txt.split("=", 1)
            hdr = base64.b64decode(h_b64 + "=")
            comp = base64.b64decode(d_b64)
        else:
            raw = base64.b64decode(txt)
            n_blocks = struct.unpack("<I", raw[:4])[0]
            hdr_end = 12 + 4 * n_blocks
            hdr, comp = raw[:hdr_end], raw[hdr_end:]
        n_blocks = struct.unpack("<I", hdr[:4])[0]
        comp_sizes = struct.unpack(f"<{n_blocks}I", hdr[12:12 + 4 * n_blocks])
        out = bytearray()
        pos = 0
        for sz in comp_sizes:
            out.extend(zlib.decompress(comp[pos:pos + sz]))
            pos += sz
        dtype = np.float32 if da.attrib["type"] == "Float32" else np.float64
        arr = np.frombuffer(out, dtype=dtype)
        nc = int(da.attrib.get("NumberOfComponents", 1))
        return arr.reshape(-1, nc) if nc > 1 else arr

    pts = decode_da(piece.find("./Points/DataArray"))
    arrays = {da.attrib["Name"]: decode_da(da) for da in piece.findall("./PointData/DataArray")}
    return pts, arrays


class QuietRoomBackend:
    """Holds the preloaded adjoint Greedy RBM, VTU slice sampler, and room metadata."""

    def __init__(self, case_name: str = "living_room_gable"):
        self.case_name = case_name
        self.room_path = BASE / f"data/02_perception/{case_name}/room.json"
        self.mesh_dir = BASE / f"data/03_meshes/{case_name}"
        self.fem_dir = BASE / f"data/04_fem_results/{case_name}"
        self.rom_path = BASE / f"data/05_rom/{case_name}_greedy/rom_model_adjoint.npz"
        self.solver_bin = BASE / "solver/build/quietroom_solver"

        self.room = json.loads(self.room_path.read_text(encoding="utf-8"))
        self.base_sim = json.loads((self.mesh_dir / "simulation.json").read_text(encoding="utf-8"))
        self.base_mat = json.loads((self.mesh_dir / "materials.json").read_text(encoding="utf-8"))
        self.zones = json.loads((self.mesh_dir / "zones.json").read_text(encoding="utf-8"))
        self.model = dict(np.load(self.rom_path))

        self.probe_id = self.room["probes"][0]["id"]
        self.freqs = [float(f) for f in range(30, 152, 2)]  # 61 freqs (30..150 Hz, 2 Hz step)
        self.calibrated = False

        # Precompute baseline seat SPL curve + uncertainty band (ISS-12 / ISS-17)
        self.base_seat_spl = fast_rom_spl_curve(self.model, self.freqs, self.base_mat, probe_id=self.probe_id)
        self.unc_uncal = self._compute_uncertainty_band(scale=1.0, n_samples=40)
        self.unc_cal = self._compute_uncertainty_band(scale=0.35, n_samples=40)

        # Precompute 2D ear-height slice interpolation map from VTU geometry for instant heatmaps!
        self._build_slice_grid(z_slice=0.60, nx=44, ny=34)

        # Load zero-budget best seat if available
        zb_path = BASE / f"data/06_optimization/{case_name}_mc/zero_budget_seat.json"
        self.zero_budget = json.loads(zb_path.read_text(encoding="utf-8")) if zb_path.exists() else None

        # ISS-39: Compute top-2 highest-impact surfaces via adjoint sensitivity
        self.sensitivity_questions = self._compute_sensitivity_questions()

        # ISS-38: Phone upload directory & local LAN info
        self.upload_dir = BASE / "data/01_inputs/phone_uploads"
        self.lan_ip = detect_lan_ip()
        self.port = 8765

    def _compute_sensitivity_questions(self) -> list[dict]:
        """Rank room surfaces by exact adjoint seat sensitivity |d p_seat / d beta_j| (ISS-39)."""
        gr = self.model.get(f"gr_{self.probe_id}")
        if gr is None:
            return []
        Kr, Mr, qr = self.model["Kr"], self.model["Mr"], self.model["qr"]
        bids = [int(b) for b in self.model["boundary_ids"]]
        b_map = {b["physical_id"]: b for b in self.base_mat["boundaries"]}
        c0, rho0 = self.base_mat["air"]["speed_of_sound_m_s"], self.base_mat["air"]["density_kg_m3"]
        scores = {bid: 0.0 for bid in bids}
        for f in (50.0, 70.0, 90.0, 110.0, 130.0):
            omega = 2.0 * math.pi * f
            kr = omega / c0
            Ar = Kr - (kr * kr) * Mr
            for bid in bids:
                if bid in b_map:
                    beta = evaluate_admittance(b_map[bid], f, rho0, c0)
                    if beta != 0.0:
                        Ar = Ar + (1j * kr * beta) * self.model[f"Br_{bid}"]
            a = np.linalg.solve(Ar, -1j * omega * rho0 * qr)
            lam = np.linalg.solve(Ar.T, gr)
            for bid in bids:
                sens = abs(1j * kr * complex(lam @ (self.model[f"Br_{bid}"] @ a)))
                scores[bid] += sens
        total = sum(scores.values()) or 1.0
        ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
        questions = []
        for bid, val in ranked:
            b = b_map.get(bid, {})
            name = b.get("name", f"surface_{bid}")
            pct = round(100.0 * val / total, 1)
            if "panel_" in name:
                continue
            pretty = name.replace("_", " ").title()
            if "roof" in name or "ceiling" in name:
                prompt = f"Your ceiling/roof drives ~{pct}% of bass variation at your seat. Is it timber/wood or painted drywall?"
                opts = [("timber_roof", "Timber / wood ceiling"), ("painted_gypsum", "Painted drywall / plaster"), ("brick_concrete", "Concrete slab")]
            elif "wall" in name:
                prompt = f"{pretty} drives ~{pct}% of bass variation at your seat. Is it hollow drywall or solid brick/concrete?"
                opts = [("painted_gypsum", "Hollow drywall / wood frame"), ("brick_concrete", "Solid brick / concrete")]
            elif "floor" in name:
                prompt = f"{pretty} drives ~{pct}% of bass variation at your seat. Is it bare hardwood/tile or carpeted?"
                opts = [("hardwood_floor", "Hardwood / laminate / tile"), ("carpet_thick", "Thick carpet")]
            else:
                continue
            questions.append({
                "physical_id": bid,
                "surface_name": name,
                "impact_pct": pct,
                "current_material": b.get("material_class", "painted_gypsum"),
                "question": prompt,
                "options": [{"value": k, "label": lbl} for k, lbl in opts],
            })
            if len(questions) >= 2:
                break
        return questions

    def _compute_uncertainty_band(self, scale: float, n_samples: int) -> dict:
        rng = np.random.default_rng(42)
        draws = np.zeros((n_samples, len(self.freqs)), dtype=np.float64)
        for i in range(n_samples):
            m = sample_uncertain_materials(self.base_mat, rng, scale=scale)
            draws[i] = fast_rom_spl_curve(self.model, self.freqs, m, probe_id=self.probe_id)
        p05 = np.percentile(draws, 5, axis=0)
        p95 = np.percentile(draws, 95, axis=0)
        return {
            "p05": [round(float(x), 2) for x in p05],
            "p95": [round(float(x), 2) for x in p95],
            "mean_width_db": round(float(np.mean(p95 - p05)), 2),
        }

    def _build_slice_grid(self, z_slice: float, nx: int, ny: int):
        """Build fast linear map from ROM coefficients `a` -> 2D horizontal SPL slice (pure NumPy/SciPy)."""
        vtu_files = sorted(self.fem_dir.glob("field_*.vtu"))
        pts0, _ = read_dealii_vtu_pure(vtu_files[0])
        xmin, ymin, _ = pts0.min(axis=0)
        xmax, ymax, _ = pts0.max(axis=0)

        xs = np.linspace(float(xmin) + 0.05, float(xmax) - 0.05, nx)
        ys = np.linspace(float(ymin) + 0.05, float(ymax) - 0.05, ny)
        uu, vv = np.meshgrid(xs, ys)
        grid_pts = np.column_stack([uu.ravel(), vv.ravel(), np.full(uu.size, z_slice)])

        # Mask out 3D furniture cutouts at z_slice
        valid = np.ones(len(grid_pts), dtype=bool)
        for furn in self.room.get("furniture", []):
            ox, oy, oz = furn["origin_m"]
            sx, sy, sz = furn["size_m"]
            if oz <= z_slice <= oz + sz:
                inside = (
                    (grid_pts[:, 0] >= ox) & (grid_pts[:, 0] <= ox + sx)
                    & (grid_pts[:, 1] >= oy) & (grid_pts[:, 1] <= oy + sy)
                )
                valid &= ~inside

        # Inverse-distance weighted k-NN interpolation from VTU mesh points (no vtk required!)
        tree = cKDTree(pts0)
        dists, idxs = tree.query(grid_pts, k=4)
        weights = 1.0 / np.maximum(dists, 1.0e-6)
        weights /= weights.sum(axis=1, keepdims=True)

        snaps = load_snapshots(self.fem_dir)  # (13, n_dofs)
        V = self.model["V"]                   # (n_dofs, rank)
        S_real = np.hstack([snaps.real.T, snaps.imag.T])
        C_basis = V.T @ S_real

        slice_r_list, slice_i_list = [], []
        for vf in vtu_files:
            _, arrs = read_dealii_vtu_pure(vf)
            pr = np.sum(weights * arrs["pressure_real"][idxs], axis=1)
            pi = np.sum(weights * arrs["pressure_imag"][idxs], axis=1)
            slice_r_list.append(pr.astype(np.float64))
            slice_i_list.append(pi.astype(np.float64))

        Y_slice = np.hstack([np.column_stack(slice_r_list), np.column_stack(slice_i_list)])
        self.slice_op = Y_slice @ np.linalg.pinv(C_basis, rcond=1e-4)
        self.slice_xs = [round(float(x), 3) for x in xs]
        self.slice_ys = [round(float(y), 3) for y in ys]
        self.slice_valid = valid.reshape(ny, nx)
        self.slice_shape = (ny, nx)
        self.slice_z = z_slice

    def make_treated_materials(
        self,
        treated_ids: list[int],
        thickness_m: float = 0.10,
        flow_res: float = 10000.0,
        panel_material: str = "bass_trap_10cm",
    ) -> dict:
        mat = json.loads(json.dumps(self.base_mat))
        spec = MATERIAL_CATALOG.get(panel_material)
        for b in mat["boundaries"]:
            if b["physical_id"] in treated_ids:
                b.pop("normalized_admittance", None)
                b.pop("porous_efm", None)
                b.pop("slotted_resonant", None)
                if spec is not None:
                    b["material_class"] = panel_material
                    b["model"] = spec["model"]
                    for k, v in spec.items():
                        if k != "model":
                            b[k] = json.loads(json.dumps(v))
                else:
                    b["material_class"] = f"porous_efm_{int(thickness_m * 100)}cm"
                    b["model"] = "porous_efm"
                    b["porous_efm"] = {"flow_resistivity_pa_s_m2": flow_res, "thickness_m": thickness_m}
        return mat

    def simulate_rom(
        self,
        treated_ids: list[int],
        freq_hz: float,
        thickness_m: float = 0.10,
        cost_per_m2: float = 60.0,
        panel_material: str = "bass_trap_10cm",
    ) -> dict:
        t0 = time.perf_counter()
        mat = self.make_treated_materials(treated_ids, thickness_m=thickness_m, panel_material=panel_material)

        # 1. Seat SPL curve across 30-150 Hz
        seat_spl = fast_rom_spl_curve(self.model, self.freqs, mat, probe_id=self.probe_id)
        base_spl = self.base_seat_spl

        b_idx = int(np.argmax(base_spl))
        t_idx = int(np.argmax(seat_spl))

        # 2. Single-frequency 2D heatmap slice at `freq_hz`
        Kr, Mr, qr = self.model["Kr"], self.model["Mr"], self.model["qr"]
        bids = [int(b) for b in self.model["boundary_ids"]]
        b_map = {b["physical_id"]: b for b in mat["boundaries"]}
        c0, rho0 = mat["air"]["speed_of_sound_m_s"], mat["air"]["density_kg_m3"]
        omega = 2.0 * math.pi * freq_hz
        kr = omega / c0
        Ar = Kr - (kr * kr) * Mr
        for bid in bids:
            if bid in b_map:
                beta = evaluate_admittance(b_map[bid], freq_hz, rho0, c0)
                if beta != 0.0:
                    Ar = Ar + (1j * kr * beta) * self.model[f"Br_{bid}"]
        a = np.linalg.solve(Ar, -1j * omega * rho0 * qr)
        p_slice = self.slice_op @ a
        spl_slice = 20.0 * np.log10(np.maximum(np.abs(p_slice) / math.sqrt(2.0), 1e-12) / 20e-6)
        spl_grid = spl_slice.reshape(self.slice_shape)
        # Mask invalid points (sofa cutout) as None for clean JSON/canvas rendering
        grid_json = [
            [round(float(spl_grid[r, c]), 2) if self.slice_valid[r, c] else None for c in range(self.slice_shape[1])]
            for r in range(self.slice_shape[0])
        ]

        # 3. Mid/high RT60 + flutter check (ISS-13)
        zone_map = {z["physical_id"]: z for z in self.zones}
        treated_names = [zone_map[pid]["name"] for pid in treated_ids if pid in zone_map]
        total_area = sum(zone_map[pid]["area_m2"] for pid in treated_ids if pid in zone_map)
        air_vol, surfaces, dims = compute_room_geometry(self.room)
        rt_base = evaluate_rt60(air_vol, surfaces, [], panel_material)
        rt_after = evaluate_rt60(air_vol, surfaces, treated_names, panel_material)
        flutter = check_flutter_echo(self.room, dims, treated_names)

        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        unc = self.unc_cal if self.calibrated else self.unc_uncal

        return {
            "runtime_ms": round(elapsed_ms, 2),
            "treated_zone_ids": treated_ids,
            "treated_zone_names": treated_names,
            "total_area_m2": round(total_area, 2),
            "est_cost_eur": round(total_area * cost_per_m2, 0),
            "calibrated": self.calibrated,
            "high_freq_warning": (freq_hz > 80.0 and not self.calibrated),
            "freq_hz": freq_hz,
            "freqs_hz": self.freqs,
            "base_seat_spl_db": [round(float(x), 2) for x in base_spl],
            "treated_seat_spl_db": [round(float(x), 2) for x in seat_spl],
            "uncertainty_band": unc,
            "headline": {
                "before_boom_db": round(float(base_spl[b_idx]), 1),
                "before_boom_hz": self.freqs[b_idx],
                "after_boom_db": round(float(seat_spl[t_idx]), 1),
                "after_boom_hz": self.freqs[t_idx],
                "delta_boom_db": round(float(seat_spl[t_idx] - base_spl[b_idx]), 1),
                "before_evenness_pm_db": round(float(np.std(base_spl)), 1),
                "after_evenness_pm_db": round(float(np.std(seat_spl)), 1),
                "delta_evenness_db": round(float(np.std(seat_spl) - np.std(base_spl)), 1),
                "before_rt60_s": rt_base["rt60_speech_mid_s"],
                "after_rt60_s": rt_after["rt60_speech_mid_s"],
                "delta_rt60_s": round(rt_after["rt60_speech_mid_s"] - rt_base["rt60_speech_mid_s"], 3),
                "schroeder_hz": rt_after["schroeder_crossover_hz"],
                "flutter": flutter,
            },
            "heatmap": {
                "xs": self.slice_xs,
                "ys": self.slice_ys,
                "z_m": self.slice_z,
                "spl_grid": grid_json,
                "min_db": round(float(np.min(spl_grid[self.slice_valid])), 1),
                "max_db": round(float(np.max(spl_grid[self.slice_valid])), 1),
            },
        }

    def verify_dealii(
        self,
        treated_ids: list[int],
        thickness_m: float = 0.10,
        panel_material: str = "bass_trap_10cm",
    ) -> dict:
        """One-click full deal.II C++ re-simulation for the currently toggled layout (ISS-16)."""
        t0 = time.perf_counter()
        mat = self.make_treated_materials(treated_ids, thickness_m=thickness_m, panel_material=panel_material)
        verify_freqs = [40.0, 60.0, 80.0, 100.0, 120.0, 140.0]

        with tempfile.TemporaryDirectory(prefix="quietroom_verify_") as tmp:
            tmp_dir = Path(tmp)
            mat_p = tmp_dir / "mat.json"
            mat_p.write_text(json.dumps(mat, indent=2), encoding="utf-8")
            sim_p = tmp_dir / "sim.json"
            sim_c = dict(self.base_sim)
            sim_c["case_name"] = "ui_verify"
            sim_c["materials_path"] = str(mat_p)
            sim_c["output_dir"] = str(tmp_dir / "out")
            sim_c["frequencies_hz"] = verify_freqs
            sim_c["export"] = {"write_vtu": False, "export_rom_snapshots": True}
            sim_p.write_text(json.dumps(sim_c, indent=2), encoding="utf-8")

            subprocess.run([str(self.solver_bin), str(sim_p)], check=True, stdout=subprocess.DEVNULL)
            p_fem = load_snapshots(tmp_dir / "out")
            p_rom, _ = solve_rom(self.model, verify_freqs, mat)

            errs = [
                abs(compute_domain_rms_spl(p_rom[i]) - compute_domain_rms_spl(p_fem[i]))
                for i in range(len(verify_freqs))
            ]

        return {
            "verified": True,
            "badge": "Checked by full deal.II simulation",
            "runtime_s": round(time.perf_counter() - t0, 2),
            "frequencies_hz": verify_freqs,
            "mean_spl_error_db": round(float(np.mean(errs)), 4),
            "max_spl_error_db": round(float(np.max(errs)), 4),
        }


BACKEND: QuietRoomBackend | None = None


class QuietRoomHandler(BaseHTTPRequestHandler):
    def _send_json(self, payload: dict, status: int = 200):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length > 0 else b"{}"
        return json.loads(raw.decode("utf-8"))

    def do_GET(self):
        if self.path == "/" or self.path == "/index.html":
            html = (BASE / "app/index.html").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html)))
            self.end_headers()
            self.wfile.write(html)
            return

        if self.path == "/mobile-upload":
            body = MOBILE_UPLOAD_HTML.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if self.path == "/api/uploaded-photos":
            files = sorted(p.name for p in BACKEND.upload_dir.glob("*")) if BACKEND.upload_dir.exists() else []
            self._send_json({"count": len(files), "files": files})
            return

        if self.path == "/api/state":
            self._send_json({
                "case_name": BACKEND.case_name,
                "room": BACKEND.room,
                "zones": BACKEND.zones,
                "pain_points": PAIN_POINT_ROUTING,
                "calibrated": BACKEND.calibrated,
                "zero_budget": BACKEND.zero_budget,
                "rom_rank": int(BACKEND.model["V"].shape[1]),
                "full_dofs": int(BACKEND.model["V"].shape[0]),
                "sensitivity_questions": BACKEND.sensitivity_questions,
                "panel_materials": [
                    {"id": "bass_trap_10cm", "label": "10 cm Bass Traps (strongest low-end)", "cost_per_m2": 65},
                    {"id": "wood_slat_panel", "label": "Wood-Slat Acoustic Panels (Akupanel)", "cost_per_m2": 85},
                    {"id": "acoustic_panel_5cm", "label": "5 cm Fabric Wall Panels (echo & voice)", "cost_per_m2": 50},
                ],
                "lan_upload_url": f"http://{BACKEND.lan_ip}:{BACKEND.port}/mobile-upload",
                "vlm_status": {
                    "gemini_key_set": bool(os.environ.get("GEMINI_API_KEY")),
                    "openai_key_set": bool(os.environ.get("OPENAI_API_KEY")),
                    "ollama_host": os.environ.get("OLLAMA_HOST", "http://localhost:11434"),
                },
            })
            return

        self._send_json({"error": "Not found"}, status=404)

    def do_POST(self):
        data = self._read_json()

        if self.path == "/api/validate-room":
            room_obj = data.get("room", BACKEND.room)
            errors, warnings = validate_room(room_obj)
            self._send_json({"valid": len(errors) == 0, "errors": errors, "warnings": warnings})
            return

        if self.path == "/api/upload-photos":
            photos = data.get("photos", [])
            if not photos:
                self._send_json({"error": "No photos provided"}, status=400)
                return
            BACKEND.upload_dir.mkdir(parents=True, exist_ok=True)
            saved = []
            for idx, ph in enumerate(photos[:5]):
                safe_name = Path(ph.get("name", f"photo_{idx+1}.jpg")).name
                raw = base64.b64decode(ph["data_b64"])
                out_p = BACKEND.upload_dir / safe_name
                out_p.write_bytes(raw)
                saved.append(safe_name)
            self._send_json({"saved": saved, "count": len(saved)})
            return

        if self.path == "/api/simulate-rom":
            treated_ids = [int(x) for x in data.get("treated_zone_ids", [])]
            freq_hz = float(data.get("freq_hz", 90.0))
            thickness_m = float(data.get("thickness_m", 0.10))
            panel_material = str(data.get("panel_material", "bass_trap_10cm"))
            cost_per_m2 = float(data.get("cost_per_m2", 60.0))
            self._send_json(BACKEND.simulate_rom(
                treated_ids, freq_hz, thickness_m=thickness_m, cost_per_m2=cost_per_m2, panel_material=panel_material
            ))
            return

        if self.path == "/api/verify-dealii":
            treated_ids = [int(x) for x in data.get("treated_zone_ids", [])]
            thickness_m = float(data.get("thickness_m", 0.10))
            panel_material = str(data.get("panel_material", "bass_trap_10cm"))
            self._send_json(BACKEND.verify_dealii(treated_ids, thickness_m=thickness_m, panel_material=panel_material))
            return

        if self.path == "/api/calibrate-sweep":
            BACKEND.calibrated = bool(data.get("calibrated", True))
            unc = BACKEND.unc_cal if BACKEND.calibrated else BACKEND.unc_uncal
            self._send_json({
                "calibrated": BACKEND.calibrated,
                "uncertainty_band": unc,
                "message": "Sparse 6-spot sweep calibration applied (80–150 Hz confidence unlocked)."
                if BACKEND.calibrated else "Calibration cleared (uncalibrated >80 Hz warning active).",
            })
            return

        self._send_json({"error": "Not found"}, status=404)

    def log_message(self, fmt, *args):
        pass  # keep terminal output clean


def main():
    global BACKEND
    import argparse
    parser = argparse.ArgumentParser(description="Run QuietRoom interactive web server.")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--host", type=str, default="127.0.0.1")
    args = parser.parse_args()

    print("Loading QuietRoom Greedy RBM + VTU slice operator...")
    t0 = time.perf_counter()
    BACKEND = QuietRoomBackend("living_room_gable")
    BACKEND.port = args.port
    print(f"Ready in {time.perf_counter() - t0:.2f} s -> http://{args.host}:{args.port}")

    server = ThreadingHTTPServer((args.host, args.port), QuietRoomHandler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down QuietRoom server.")


if __name__ == "__main__":
    main()
