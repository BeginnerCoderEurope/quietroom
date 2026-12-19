#!/usr/bin/env python3
"""Track A (ISS-16, ISS-17, ISS-19): Interactive QuietRoom Web Server.

Exposes the real QuietRoom pipeline over HTTP+JSON with zero external web frameworks:
  - GET  /                    : Interactive QuietRoom web UI (app/index.html)
  - GET  /api/state           : Current room, zones, baseline metrics, and ROM readiness
  - POST /api/validate-room   : Live `perception/validate_room.py` sanity check (ISS-19)
  - POST /api/simulate-rom    : Millisecond Greedy RBM zone-toggle heatmap + seat metrics + RT60 (ISS-16)
  - POST /api/verify-dealii   : One-click full `deal.II` C++ re-simulation & accuracy badge (ISS-16)
  - POST /api/calibrate-sweep : Real magnitude-only ROM impedance calibration from phone sweeps (ISS-17, ISS-45)
  - POST /api/build-room      : Async photo/geometry -> Gmsh -> deal.II -> Greedy RBM build job (ISS-45)
  - GET  /api/build-status    : Live status of an active room build job (ISS-45)
"""

import base64
import copy
import json
import math
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np
from scipy.io import wavfile
from scipy.spatial import cKDTree

BASE = Path(__file__).resolve().parents[1]
MAX_REQUEST_BYTES = 50 * 1024 * 1024  # 50 MB cap for LAN safety (ISS-45)


class PayloadTooLargeError(Exception):
    pass


from optimization.rt60_midhigh import PAIN_POINT_ROUTING, check_flutter_echo, compute_room_geometry, evaluate_rt60
from perception.validate_room import validate_room
from quietroom_common.materials import MATERIAL_CATALOG
from quietroom_common.paths import to_relative_path
from research.benchmarks.smartphone_measure import (
    calibrate_magnitude_only,
    farinas_deconvolve,
    generate_exponential_sweep,
    octave_band_rt60,
)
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
  <title>QuietRoom — Phone Capture (Photos &amp; Acoustic Sweeps)</title>
  <style>
    body { background: #0f172a; color: #f1f5f9; font-family: system-ui, sans-serif; padding: 16px; max-width: 520px; margin: auto; }
    .card { background: #1e293b; border: 1px solid #334155; border-radius: 14px; padding: 16px; margin-bottom: 14px; }
    h1 { font-size: 1.25rem; margin-bottom: 4px; }
    h2 { font-size: 1.0rem; margin-bottom: 8px; color: #7dd3fc; }
    p { color: #94a3b8; font-size: 0.86rem; margin-bottom: 10px; }
    input[type=file], input[type=text] { width: 100%; padding: 10px; background: #0f172a; border: 1px solid #334155; border-radius: 10px; color: #e2e8f0; margin-bottom: 10px; box-sizing: border-box; font-size: 0.9rem; }
    input[type=file] { border-style: dashed; border-color: #38bdf8; }
    button { width: 100%; padding: 12px; border: 0; border-radius: 10px; background: #38bdf8; color: #0f172a; font-weight: 700; font-size: 0.95rem; cursor: pointer; margin-bottom: 8px; }
    .btn-rec { background: #ef4444; color: #fff; }
    .btn-rec.recording { background: #f59e0b; color: #0f172a; }
    .btn-sec { background: #334155; color: #f1f5f9; }
    audio { width: 100%; margin: 6px 0 10px; }
    .msg { margin-top: 8px; font-size: 0.86rem; }
    .res-box { background: #0f172a; border: 1px solid #334155; border-radius: 10px; padding: 10px; margin-top: 10px; font-size: 0.84rem; display: none; }
  </style>
</head>
<body>
  <div class="card">
    <h1>QuietRoom Phone Capture</h1>
    <p>Transfers directly over your home Wi-Fi to your laptop — nothing leaves your local network.</p>
  </div>

  <div class="card">
    <h2>1. Send Room Photos (1–5 shots)</h2>
    <input id="files" type="file" accept="image/*" multiple />
    <button onclick="uploadPhotos()">Send Photos to Laptop</button>
    <div id="msg-photo" class="msg"></div>
  </div>

  <div class="card">
    <h2>2. Acoustic Sweep &amp; Room Calibration (ISS-21 – ISS-26)</h2>
    <p><strong>Step A:</strong> Play the test sweep through your living-room speaker (or download it to play on another device):</p>
    <audio controls src="/api/sweep.wav"></audio>
    <a href="/api/sweep.wav" download="quietroom_sweep.wav" style="color:#38bdf8; font-size:0.84rem; display:inline-block; margin-bottom:12px;">Download quietroom_sweep.wav</a>

    <p><strong>Step B:</strong> Tag this spot and optional (x, y, z) meters for ROM calibration (e.g. <code>sofa_seat</code>):</p>
    <input id="sweep-label" type="text" value="sofa_seat" placeholder="Spot label (e.g. iss21_rep1)" />
    <input id="sweep-pos" type="text" value="" placeholder="Optional spot coords x,y,z in meters (e.g. 2.5, 1.8, 1.15)" />

    <button id="btn-rec" class="btn-rec" onclick="toggleRecord()">Record Live Sweep (Raw Mic, AGC Off)</button>
    <p style="font-size:0.78rem; color:#94a3b8; margin-top:2px;">Or upload a <code>.wav</code> file recorded with your phone's voice recorder app:</p>
    <input id="wav-file" type="file" accept=".wav,audio/wav" />
    <button class="btn-sec" onclick="uploadWavFile()">Upload &amp; Analyze .wav Recording</button>

    <div id="msg-audio" class="msg"></div>
    <div id="res-audio" class="res-box"></div>
  </div>

  <script>
    async function uploadPhotos() {
      const inp = document.getElementById('files');
      const msg = document.getElementById('msg-photo');
      if (!inp.files.length) { msg.style.color='#fbbf24'; msg.textContent='Choose 1–5 photos first.'; return; }
      msg.style.color='#38bdf8'; msg.textContent='Sending ' + inp.files.length + ' photo(s)...';
      const photos = [];
      for (const f of Array.from(inp.files).slice(0, 5)) {
        const b64 = await new Promise((res) => { const r = new FileReader(); r.onload = () => res(r.result.split(',')[1]); r.readAsDataURL(f); });
        photos.push({ name: f.name, data_b64: b64 });
      }
      const r = await fetch('/api/upload-photos', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({ photos }) });
      const d = await r.json();
      if (r.ok) { msg.style.color='#4ade80'; msg.textContent='Sent ' + d.saved.length + ' photo(s) to laptop!'; }
      else { msg.style.color='#f87171'; msg.textContent='Upload failed: ' + (d.error || 'unknown error'); }
    }

    function encodeWavPcm16(samples, sampleRate) {
      const buf = new ArrayBuffer(44 + samples.length * 2);
      const v = new DataView(buf);
      const ws = (o, s) => { for (let i = 0; i < s.length; i++) v.setUint8(o + i, s.charCodeAt(i)); };
      ws(0, 'RIFF'); v.setUint32(4, 36 + samples.length * 2, true); ws(8, 'WAVE');
      ws(12, 'fmt '); v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true);
      v.setUint32(24, sampleRate, true); v.setUint32(28, sampleRate * 2, true);
      v.setUint16(32, 2, true); v.setUint16(34, 16, true); ws(36, 'data'); v.setUint32(40, samples.length * 2, true);
      let off = 44;
      for (let i = 0; i < samples.length; i++, off += 2) {
        const s = Math.max(-1, Math.min(1, samples[i]));
        v.setInt16(off, s < 0 ? s * 0x8000 : s * 0x7FFF, true);
      }
      return new Uint8Array(buf);
    }

    function bytesToB64(bytes) {
      let bin = '';
      for (let i = 0; i < bytes.length; i += 8192) bin += String.fromCharCode(...bytes.subarray(i, i + 8192));
      return btoa(bin);
    }

    async function sendAudioB64(b64, label) {
      const msg = document.getElementById('msg-audio');
      const box = document.getElementById('res-audio');
      msg.style.color='#38bdf8'; msg.textContent='Uploading & running Farina deconvolution...';
      const posRaw = (document.getElementById('sweep-pos').value || '').trim();
      let position_m = null;
      if (posRaw) {
        const parts = posRaw.split(',').map(v => parseFloat(v.trim()));
        if (parts.length === 3 && parts.every(Number.isFinite)) position_m = parts;
      }
      const r = await fetch('/api/upload-audio', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({ label, data_b64: b64, position_m })
      });
      const d = await r.json();
      if (!r.ok) { msg.style.color='#f87171'; msg.textContent='Error: ' + (d.error || 'failed'); return; }
      msg.style.color='#4ade80'; msg.textContent='Saved ' + d.filename + ' & analyzed!';
      box.style.display = 'block';
      box.innerHTML =
        '<div><strong>Measured Speech RT60:</strong> ' + d.rt60_speech_mid_s + ' s</div>' +
        '<div><strong>Top Bass Peaks (&lt;200 Hz):</strong> ' + d.bass_peaks_hz.map(p => p.freq_hz + ' Hz (' + p.rel_db + ' dB)').join(', ') + '</div>' +
        '<div style="color:#94a3b8; margin-top:4px;">Octave RT60 (s): ' + Object.entries(d.octave_rt60_s).map(([k,v]) => k + 'Hz=' + v).join(' · ') + '</div>';
    }

    async function uploadWavFile() {
      const inp = document.getElementById('wav-file');
      const msg = document.getElementById('msg-audio');
      if (!inp.files.length) { msg.style.color='#fbbf24'; msg.textContent='Select a .wav file first.'; return; }
      const label = document.getElementById('sweep-label').value.trim() || inp.files[0].name.replace(/\.wav$/i, '');
      const buf = new Uint8Array(await inp.files[0].arrayBuffer());
      await sendAudioB64(bytesToB64(buf), label);
    }

    let recCtx = null, recStream = null, recNode = null, recChunks = [];
    async function toggleRecord() {
      const btn = document.getElementById('btn-rec');
      const msg = document.getElementById('msg-audio');
      if (!recCtx) {
        if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
          msg.style.color='#fbbf24';
          msg.textContent='Browser mic capture requires HTTPS or localhost. Record a .wav with your Voice Recorder app and upload it below!';
          return;
        }
        try {
          recStream = await navigator.mediaDevices.getUserMedia({
            audio: { autoGainControl: false, noiseSuppression: false, echoCancellation: false }
          });
          recCtx = new (window.AudioContext || window.webkitAudioContext)({ sampleRate: 48000 });
          const src = recCtx.createMediaStreamSource(recStream);
          recNode = recCtx.createScriptProcessor(4096, 1, 1);
          recChunks = [];
          recNode.onaudioprocess = e => recChunks.push(new Float32Array(e.inputBuffer.getChannelData(0)));
          src.connect(recNode); recNode.connect(recCtx.destination);
          btn.classList.add('recording'); btn.textContent = 'Stop Recording & Analyze';
          msg.style.color='#fbbf24'; msg.textContent='Recording raw audio (AGC off)... play the sweep now!';
        } catch (err) {
          msg.style.color='#f87171'; msg.textContent='Mic permission denied or unavailable: ' + err.message;
        }
      } else {
        const sr = recCtx.sampleRate;
        recNode.disconnect(); recStream.getTracks().forEach(t => t.stop()); await recCtx.close();
        recCtx = null;
        btn.classList.remove('recording'); btn.textContent = 'Record Live Sweep (Raw Mic, AGC Off)';
        const total = recChunks.reduce((a, c) => a + c.length, 0);
        const merged = new Float32Array(total);
        let off = 0; for (const c of recChunks) { merged.set(c, off); off += c.length; }
        const wavBytes = encodeWavPcm16(merged, sr);
        const label = document.getElementById('sweep-label').value.trim() || 'live_sweep';
        await sendAudioB64(bytesToB64(wavBytes), label);
      }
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


def bootstrap_case(
    case_name: str,
    seed_room_json: Path,
    solver_bin: Path,
    data_root: Path,
    force: bool = False,
    progress_cb=None,
) -> None:
    """ISS-44: Ensure all FEM/ROM/zone artifacts exist for `case_name`, auto-building from `seed_room_json` if missing."""
    room_dir = data_root / "02_perception" / case_name
    room_path = room_dir / "room.json"
    mesh_dir = data_root / "03_meshes" / case_name
    fem_dir = data_root / "04_fem_results" / case_name
    rom_dir = data_root / "05_rom" / f"{case_name}_greedy"
    rom_adj_path = rom_dir / "rom_model_adjoint.npz"
    opt_dir = data_root / "06_optimization" / f"{case_name}_mc"

    required_ready = (
        room_path.exists()
        and (mesh_dir / "simulation.json").exists()
        and (mesh_dir / "materials.json").exists()
        and (mesh_dir / "zones.json").exists()
        and any(fem_dir.glob("field_*.vtu"))
        and (fem_dir / "snapshots_real.csv").exists()
        and rom_adj_path.exists()
    )
    if required_ready and not force:
        return

    if not solver_bin.exists():
        raise FileNotFoundError(
            f"deal.II solver binary not found at {solver_bin}. Build it with: "
            "cmake -S solver -B solver/build -DCMAKE_BUILD_TYPE=Release && cmake --build solver/build -j"
        )
    if not seed_room_json.exists():
        raise FileNotFoundError(f"Seed room.json not found at {seed_room_json}")

    def report(step: str):
        print(f"  [bootstrap:{case_name}] {step}", flush=True)
        if progress_cb:
            progress_cb(step)

    report("Preparing room geometry")
    room_dir.mkdir(parents=True, exist_ok=True)
    room_data = json.loads(seed_room_json.read_text(encoding="utf-8"))
    room_data["room_name"] = case_name
    room_path.write_text(json.dumps(room_data, indent=2) + "\n", encoding="utf-8")

    # Add automatic treatable zones if none exist yet
    has_treatable = any(wp.get("treatable") for wp in room_data.get("wall_patches", []))
    if not has_treatable:
        report("Generating treatable acoustic zones (meshing.auto_zones)")
        subprocess.run(
            [sys.executable, "-m", "meshing.auto_zones", "--room-json", str(room_path), "--out-json", str(room_path)],
            check=True, stdout=subprocess.DEVNULL,
        )
        room_data = json.loads(room_path.read_text(encoding="utf-8"))

    report("Building watertight 3D Gmsh mesh (meshing.build_room)")
    mesh_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [sys.executable, "-m", "meshing.build_room", "--room-json", str(room_path), "--out-dir", str(mesh_dir)],
        check=True, stdout=subprocess.DEVNULL,
    )

    # Ensure simulation.json writes FEM outputs inside data_root (supports custom --data-root & fresh clones)
    sim_path = mesh_dir / "simulation.json"
    sim_cfg = json.loads(sim_path.read_text(encoding="utf-8"))
    sim_cfg["output_dir"] = to_relative_path(mesh_dir, fem_dir)
    sim_path.write_text(json.dumps(sim_cfg, indent=2) + "\n", encoding="utf-8")

    report("Running baseline 3D deal.II Helmholtz FEM sweep")
    fem_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run([str(solver_bin), str(sim_path)], check=True, stdout=subprocess.DEVNULL)

    report("Building Greedy Reduced Basis Model (30–150 Hz)")
    rom_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            sys.executable, "-m", "rom.greedy_rbm",
            "--base-sim", str(sim_path),
            "--solver-bin", str(solver_bin),
            "--out-dir", str(rom_dir),
            "--f-min", "30", "--f-max", "150", "--tol", "1e-2",
        ],
        check=True, stdout=subprocess.DEVNULL,
    )

    probe_id = room_data["probes"][0]["id"]
    report(f"Enriching ROM with adjoint sensitivity for '{probe_id}'")
    subprocess.run(
        [
            sys.executable, "-m", "rom.adjoint_enrich",
            "--fem-dir", str(fem_dir),
            "--materials", str(mesh_dir / "materials.json"),
            "--rom-in", str(rom_dir / "rom_model.npz"),
            "--rom-out", str(rom_adj_path),
            "--probe-id", probe_id,
        ],
        check=True, stdout=subprocess.DEVNULL,
    )

    # Best-effort zero-budget seat search
    try:
        report("Computing €0 best listening seat")
        opt_dir.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            [
                sys.executable, "-m", "optimization.zero_budget",
                "--room-json", str(room_path),
                "--fem-dir", str(fem_dir),
                "--out-json", str(opt_dir / "zero_budget_seat.json"),
            ],
            check=True, stdout=subprocess.DEVNULL,
        )
    except Exception:
        pass
    report("Ready")


class QuietRoomBackend:
    """Holds the preloaded adjoint Greedy RBM, VTU slice sampler, and room metadata."""

    def __init__(self, case_name: str = "living_room_gable", data_root: Path | None = None):
        self.data_root = (data_root or (BASE / "data")).resolve()
        self.solver_bin = BASE / "solver/build/quietroom_solver"
        self._lock = threading.RLock()
        self.build_job: dict = {"status": "idle", "step": "", "case_name": case_name, "error": None}

        # ISS-38: Phone upload directory & local LAN info
        self.upload_dir = self.data_root / "01_inputs/phone_uploads"
        self.audio_dir = self.data_root / "01_inputs/phone_sweeps"
        self.sweep_dir = self.data_root / "01_inputs/smartphone_sweep"
        self.lan_ip = detect_lan_ip()
        self.port = 8765

        # ISS-44: Auto-bootstrap default demo room if data/ is empty (e.g. fresh git clone / Docker)
        seed_room = BASE / "examples/gable_living_room/room.json"
        bootstrap_case(case_name, seed_room, self.solver_bin, self.data_root, force=False)
        self._load_case(case_name)

    def _load_case(self, case_name: str) -> None:
        with self._lock:
            self.case_name = case_name
            self.room_path = self.data_root / f"02_perception/{case_name}/room.json"
            self.mesh_dir = self.data_root / f"03_meshes/{case_name}"
            self.fem_dir = self.data_root / f"04_fem_results/{case_name}"
            self.rom_path = self.data_root / f"05_rom/{case_name}_greedy/rom_model_adjoint.npz"

            self.room = json.loads(self.room_path.read_text(encoding="utf-8"))
            self.base_sim = json.loads((self.mesh_dir / "simulation.json").read_text(encoding="utf-8"))
            self.base_mat = json.loads((self.mesh_dir / "materials.json").read_text(encoding="utf-8"))
            self.uncalibrated_base_mat = copy.deepcopy(self.base_mat)
            self.zones = json.loads((self.mesh_dir / "zones.json").read_text(encoding="utf-8"))
            self.model = dict(np.load(self.rom_path))

            self.probe_id = self.room["probes"][0]["id"]
            self.freqs = [float(f) for f in range(30, 152, 2)]  # 61 freqs (30..150 Hz, 2 Hz step)
            self.calibrated = False
            self.calibration_stats: dict | None = None

            # Precompute baseline seat SPL curve + uncertainty band (ISS-12 / ISS-17)
            self.base_seat_spl = fast_rom_spl_curve(self.model, self.freqs, self.base_mat, probe_id=self.probe_id)
            self.unc_uncal = self._compute_uncertainty_band(scale=1.0, n_samples=40)
            self.unc_cal = self._compute_uncertainty_band(scale=0.35, n_samples=40)

            # ISS-49: Precompute 2D ear-height slice directly from full ROM basis V (defaults to probe z ~ 1.15 m)
            ear_z = float(self.room["probes"][0]["position_m"][2]) if self.room.get("probes") else 1.15
            self._build_slice_grid(z_slice=ear_z, nx=44, ny=34)

            # Load zero-budget best seat if available
            zb_path = self.data_root / f"06_optimization/{case_name}_mc/zero_budget_seat.json"
            self.zero_budget = json.loads(zb_path.read_text(encoding="utf-8")) if zb_path.exists() else None

            # ISS-39: Compute top-2 highest-impact surfaces via adjoint sensitivity
            self.sensitivity_questions = self._compute_sensitivity_questions()

    def ensure_sweep_files(self) -> tuple[Path, Path]:
        """Ensure Farina exponential sweep WAV + inverse filter exist on disk."""
        wav_p = self.sweep_dir / "quietroom_sweep.wav"
        inv_p = self.sweep_dir / "quietroom_inv_filter.npy"
        if not wav_p.exists() or not inv_p.exists():
            self.sweep_dir.mkdir(parents=True, exist_ok=True)
            fs = 48000
            sweep, inv = generate_exponential_sweep(f_start=20.0, f_end=4000.0, duration_s=5.0, fs=fs)
            wavfile.write(wav_p, fs, np.int16(np.clip(sweep, -1.0, 1.0) * 32767))
            np.save(inv_p, inv)
        return wav_p, inv_p

    def process_uploaded_audio(
        self, label: str, raw_wav: bytes, position_m: list[float] | None = None
    ) -> dict:
        """Save uploaded phone sweep .wav, deconvolve IR, and extract RT60 + bass spectrum."""
        self.audio_dir.mkdir(parents=True, exist_ok=True)
        safe_label = "".join(c if c.isalnum() or c in "-_" else "_" for c in (label or "sweep"))[:48]
        out_wav = self.audio_dir / f"{safe_label}.wav"
        out_wav.write_bytes(raw_wav)

        _, inv_p = self.ensure_sweep_files()
        inv = np.load(inv_p)
        fs, rec = wavfile.read(out_wav)
        if rec.ndim > 1:
            rec = rec.mean(axis=1)
        rec_f = rec.astype(np.float64) / max(float(np.max(np.abs(rec))), 1.0)

        ir = farinas_deconvolve(rec_f, inv, fs=fs, ir_duration_s=1.2)
        oct_rt = octave_band_rt60(ir, fs=fs)
        mid_vals = [oct_rt[b] for b in ("500", "1000", "2000") if oct_rt.get(b) is not None]
        rt_mid = round(sum(mid_vals) / len(mid_vals), 3) if mid_vals else None

        # Top 3 bass magnitude peaks in 25-200 Hz + compact calibration spectrum (40-150 Hz, 5 Hz bins)
        n_fft = max(len(ir), 16384)
        spec = np.abs(np.fft.rfft(ir, n=n_fft))
        freqs = np.fft.rfftfreq(n_fft, d=1.0 / fs)
        mask = (freqs >= 25.0) & (freqs <= 200.0)
        f_bass = freqs[mask]
        db_bass = 20.0 * np.log10(np.maximum(spec[mask], 1e-12))
        db_bass -= float(np.median(db_bass))
        peaks = []
        for idx in range(1, len(db_bass) - 1):
            if db_bass[idx] > db_bass[idx - 1] and db_bass[idx] >= db_bass[idx + 1]:
                peaks.append((float(db_bass[idx]), float(f_bass[idx])))
        peaks.sort(reverse=True)
        selected_peaks = []
        for val_db, f_hz in peaks:
            if all(abs(f_hz - p["freq_hz"]) >= 8.0 for p in selected_peaks):
                selected_peaks.append({"freq_hz": round(f_hz, 1), "rel_db": round(val_db, 1)})
            if len(selected_peaks) >= 3:
                break

        cal_freqs = [float(f) for f in range(40, 155, 5)]
        cal_spl = [round(float(np.interp(f, f_bass, db_bass)), 3) for f in cal_freqs]

        summary = {
            "filename": out_wav.name,
            "sample_rate_hz": int(fs),
            "position_m": [float(v) for v in position_m] if position_m and len(position_m) == 3 else None,
            "rt60_speech_mid_s": rt_mid,
            "octave_rt60_s": oct_rt,
            "bass_peaks_hz": selected_peaks,
            "cal_freqs_hz": cal_freqs,
            "cal_spl_db": cal_spl,
        }
        (self.audio_dir / f"{safe_label}_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
        return summary

    def _compute_sensitivity_questions(self) -> list[dict]:
        """Rank room surfaces by exact adjoint seat sensitivity |d p_seat / d beta_j| (ISS-39)."""
        gr = self.model.get(f"gr_{self.probe_id}")
        if gr is None:
            return []
        Kr, Mr, qr = self.model["Kr"], self.model["Mr"], self.model["qr"]
        bids = [int(b) for b in self.model["boundary_ids"]]
        b_map = {b["physical_id"]: b for b in self.base_mat["boundaries"]}
        c0, rho0 = self.base_mat["air"]["speed_of_sound_m_s"], self.base_mat["air"]["density_kg_m3"]
        air_alpha = self.base_mat["air"].get("attenuation_alpha_np_per_m_hz", 0.0)
        scores = {bid: 0.0 for bid in bids}
        for f in (50.0, 70.0, 90.0, 110.0, 130.0):
            omega = 2.0 * math.pi * f
            kr = omega / c0
            ki = air_alpha * f
            k_tilde_sq = complex(kr, -ki) ** 2
            Ar = Kr - k_tilde_sq * Mr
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
        """ISS-49: Build exact linear map from full ROM basis `V` -> 2D ear-height SPL slice."""
        V = self.model["V"]  # (n_dofs, rank)
        coords_path = self.fem_dir / "rom_operators" / "dof_coords.csv"
        self.dof_coords = None
        if coords_path.exists():
            pts0 = np.loadtxt(coords_path, delimiter=",")
            if pts0.ndim == 2 and pts0.shape[0] == V.shape[0]:
                self.dof_coords = pts0

        vtu_files = sorted(self.fem_dir.glob("field_*.vtu"))
        if self.dof_coords is None:
            pts0, _ = read_dealii_vtu_pure(vtu_files[0])
        else:
            pts0 = self.dof_coords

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

        # Inverse-distance weighted k-NN interpolation from DoF/VTU points
        tree = cKDTree(pts0)
        dists, idxs = tree.query(grid_pts, k=4)
        weights = 1.0 / np.maximum(dists, 1.0e-6)
        weights /= weights.sum(axis=1, keepdims=True)

        if self.dof_coords is not None:
            # Direct full-basis projection: captures 100% of Greedy + Adjoint ROM modes!
            self.slice_op = np.einsum("ij,ijk->ik", weights, V[idxs])
            self.vtu_pts0 = pts0
            self.vtu_files = vtu_files
            self.vtu_pinv_c = None
        else:
            snaps = load_snapshots(self.fem_dir)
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
            pinv_c = np.linalg.pinv(C_basis, rcond=1e-4)
            self.slice_op = Y_slice @ pinv_c
            self.vtu_pts0 = pts0
            self.vtu_files = vtu_files
            self.vtu_pinv_c = pinv_c

        self.slice_xs = [round(float(x), 3) for x in xs]
        self.slice_ys = [round(float(y), 3) for y in ys]
        self.slice_valid = valid.reshape(ny, nx)
        self.slice_shape = (ny, nx)
        self.slice_z = round(z_slice, 3)

    def _build_probe_operator(self, positions_m: list[list[float]]) -> np.ndarray:
        """Build reduced probe interpolation operator CV (n_spots, rom_rank) for arbitrary 3D coordinates."""
        pts = np.asarray(positions_m, dtype=np.float64)
        tree = cKDTree(self.vtu_pts0)
        dists, idxs = tree.query(pts, k=4)
        weights = 1.0 / np.maximum(dists, 1.0e-6)
        weights /= weights.sum(axis=1, keepdims=True)
        if self.dof_coords is not None:
            return np.einsum("ij,ijk->ik", weights, self.model["V"][idxs])
        pr_list, pi_list = [], []
        for vf in self.vtu_files:
            _, arrs = read_dealii_vtu_pure(vf)
            pr_list.append(np.sum(weights * arrs["pressure_real"][idxs], axis=1).astype(np.float64))
            pi_list.append(np.sum(weights * arrs["pressure_imag"][idxs], axis=1).astype(np.float64))
        Y_pts = np.hstack([np.column_stack(pr_list), np.column_stack(pi_list)])
        return Y_pts @ self.vtu_pinv_c

    def calibrate_from_sweeps(self, measurements: list[dict] | None = None) -> dict:
        """ISS-45: Run real magnitude-only ROM impedance calibration from positioned phone sweeps."""
        with self._lock:
            spots = []
            if measurements:
                for m in measurements:
                    pos = m.get("position_m")
                    spl = m.get("spl_db")
                    freqs = m.get("freqs_hz")
                    if pos and len(pos) == 3 and spl and freqs and len(spl) == len(freqs):
                        spots.append({
                            "position_m": [float(v) for v in pos],
                            "freqs_hz": [float(f) for f in freqs],
                            "spl_db": [float(s) for s in spl],
                        })
            elif self.audio_dir.exists():
                for sp in sorted(self.audio_dir.glob("*_summary.json")):
                    rec = json.loads(sp.read_text(encoding="utf-8"))
                    pos = rec.get("position_m")
                    spl = rec.get("cal_spl_db")
                    freqs = rec.get("cal_freqs_hz")
                    if pos and len(pos) == 3 and spl and freqs and len(spl) == len(freqs):
                        spots.append({
                            "position_m": [float(v) for v in pos],
                            "freqs_hz": [float(f) for f in freqs],
                            "spl_db": [float(s) for s in spl],
                        })

            if len(spots) < 2:
                raise ValueError(
                    "Need at least 2 positioned phone sweeps to run real impedance calibration. "
                    "Upload sweeps with x,y,z coordinates via /mobile-upload or pass measurements[] in the request."
                )

            cal_freqs = spots[0]["freqs_hz"]
            spl_mat = np.zeros((len(cal_freqs), len(spots)), dtype=np.float64)
            for j, s in enumerate(spots):
                if s["freqs_hz"] == cal_freqs:
                    spl_mat[:, j] = s["spl_db"]
                else:
                    spl_mat[:, j] = np.interp(cal_freqs, s["freqs_hz"], s["spl_db"])

            positions = [s["position_m"] for s in spots]
            CV = self._build_probe_operator(positions)

            n_spots = len(spots)
            cal_mask = np.ones(n_spots, dtype=bool)
            if n_spots >= 4:
                cal_mask[-1] = False  # hold out 1 spot for honest generalization RMSE

            c0 = self.uncalibrated_base_mat["air"]["speed_of_sound_m_s"]
            rho0 = self.uncalibrated_base_mat["air"]["density_kg_m3"]
            betas_opt, info = calibrate_magnitude_only(
                self.model, CV, cal_freqs, spl_mat, cal_mask, c0=c0, rho0=rho0
            )

            # Apply fitted passive complex admittances to base_mat
            cal_mat = copy.deepcopy(self.uncalibrated_base_mat)
            bids = [int(b) for b in self.model["boundary_ids"]]
            beta_by_id = {bid: betas_opt[idx] for idx, bid in enumerate(bids)}
            fitted_summary = {}
            for b in cal_mat["boundaries"]:
                bid = b["physical_id"]
                if bid in beta_by_id:
                    beta = beta_by_id[bid]
                    b.pop("porous_efm", None)
                    b.pop("slotted_resonant", None)
                    b.pop("radiation_aperture", None)
                    b["model"] = "normalized_admittance"
                    b["normalized_admittance"] = {
                        "real": round(float(beta.real), 5),
                        "imag": round(float(beta.imag), 5),
                    }
                    fitted_summary[b["name"]] = b["normalized_admittance"]

            self.base_mat = cal_mat
            self.base_seat_spl = fast_rom_spl_curve(self.model, self.freqs, self.base_mat, probe_id=self.probe_id)
            self.unc_cal = self._compute_uncertainty_band(scale=0.35, n_samples=40)
            self.calibrated = True
            self.calibration_stats = {
                **info,
                "n_spots": n_spots,
                "n_freqs": len(cal_freqs),
                "fitted_admittances": fitted_summary,
            }
            return {
                "calibrated": True,
                "uncertainty_band": self.unc_cal,
                "calibration_stats": self.calibration_stats,
                "message": (
                    f"Real magnitude-only ROM calibration converged in {info['opt_time_s']} s "
                    f"({info['rom_evals']} ROM evals across {n_spots} spots; "
                    f"RMSE {info['baseline_heldout_spl_rmse_db']} -> {info['calibrated_heldout_spl_rmse_db']} dB)."
                ),
            }

    def reset_calibration(self) -> dict:
        with self._lock:
            self.base_mat = copy.deepcopy(self.uncalibrated_base_mat)
            self.base_seat_spl = fast_rom_spl_curve(self.model, self.freqs, self.base_mat, probe_id=self.probe_id)
            self.calibrated = False
            self.calibration_stats = None
            return {
                "calibrated": False,
                "uncertainty_band": self.unc_uncal,
                "calibration_stats": None,
                "message": "Calibration cleared (restored uncalibrated material priors).",
            }

    def start_build_room_job(self, payload: dict) -> dict:
        """ISS-45: Launch an async photo/geometry -> Gmsh -> deal.II -> Greedy RBM build & hot-reload."""
        with self._lock:
            if self.build_job.get("status") == "running":
                raise RuntimeError("A room build job is already running.")

            raw_name = str(payload.get("room_name", "custom_room"))
            safe_name = "".join(c if c.isalnum() or c in "_-" else "_" for c in raw_name).strip("_-")[:48] or "custom_room"
            provider = str(payload.get("provider", "manual")).strip().lower()
            room_obj = payload.get("room")

            if provider == "manual" or room_obj is not None:
                if not isinstance(room_obj, dict):
                    raise ValueError("Provide a valid `room` JSON object when provider='manual'.")
                room_obj = copy.deepcopy(room_obj)
                room_obj["room_name"] = safe_name
                errors, _ = validate_room(room_obj)
                if errors:
                    raise ValueError(f"Invalid room geometry: {'; '.join(errors)}")
            else:
                if provider not in ("gemini", "openai", "ollama", "dry-run"):
                    raise ValueError(f"Unsupported provider '{provider}'.")
                if provider != "dry-run":
                    photos = sorted(self.upload_dir.glob("*")) if self.upload_dir.exists() else []
                    if not photos:
                        raise ValueError("No uploaded photos found. Send 1–5 photos via /mobile-upload first.")

            self.build_job = {
                "status": "running",
                "step": "Queued",
                "case_name": safe_name,
                "provider": provider,
                "started_at": round(time.time(), 2),
                "error": None,
            }

        def _worker():
            try:
                room_dir = self.data_root / "02_perception" / safe_name
                room_dir.mkdir(parents=True, exist_ok=True)
                seed_path = room_dir / "room_input.json"

                if provider == "manual" or room_obj is not None:
                    self.build_job["step"] = "Validating edited room geometry"
                    seed_path.write_text(json.dumps(room_obj, indent=2) + "\n", encoding="utf-8")
                else:
                    self.build_job["step"] = f"Running VLM perception ({provider})"
                    cmd = [
                        sys.executable, "-m", "perception.extract_room",
                        "--room-name", safe_name,
                        "--provider", provider,
                        "--wall-type", str(payload.get("wall_type", "unknown")),
                        "--out-dir", str(room_dir),
                    ]
                    if payload.get("model"):
                        cmd += ["--model", str(payload["model"])]
                    if payload.get("ref_length_m"):
                        cmd += ["--ref-length-m", str(float(payload["ref_length_m"]))]
                    if payload.get("ref_dim"):
                        cmd += ["--ref-dim", str(payload["ref_dim"])]
                    if provider != "dry-run":
                        photos = sorted(self.upload_dir.glob("*"))[:5]
                        cmd += ["--images"] + [str(p) for p in photos]
                    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
                    seed_path = room_dir / "room.json"

                def on_step(msg: str):
                    self.build_job["step"] = msg

                bootstrap_case(safe_name, seed_path, self.solver_bin, self.data_root, force=True, progress_cb=on_step)
                self.build_job["step"] = "Reloading Web Studio with new room"
                self._load_case(safe_name)
                self.build_job["status"] = "done"
                self.build_job["step"] = "Completed"
                self.build_job["finished_at"] = round(time.time(), 2)
            except Exception as exc:
                self.build_job["status"] = "error"
                self.build_job["error"] = str(exc)
                self.build_job["finished_at"] = round(time.time(), 2)

        threading.Thread(target=_worker, daemon=True).start()
        return dict(self.build_job)

    def get_build_status(self) -> dict:
        return dict(self.build_job)

    def make_treated_materials(
        self,
        treated_ids: list[int],
        thickness_m: float = 0.10,
        flow_res: float = 10000.0,
        panel_material: str = "bass_trap_10cm",
        window_state: str = "closed",
    ) -> dict:
        mat = json.loads(json.dumps(self.base_mat))
        spec = MATERIAL_CATALOG.get(panel_material)
        win_key = {"tilted": "tilted_window", "open": "open_window"}.get(window_state)
        win_spec = MATERIAL_CATALOG.get(win_key) if win_key else None
        for b in mat["boundaries"]:
            if b["physical_id"] in treated_ids:
                b.pop("normalized_admittance", None)
                b.pop("porous_efm", None)
                b.pop("slotted_resonant", None)
                b.pop("radiation_aperture", None)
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
            elif win_spec is not None and (b.get("material_class") == "glass_window" or "window" in b.get("name", "")):
                b.pop("normalized_admittance", None)
                b.pop("porous_efm", None)
                b.pop("slotted_resonant", None)
                b.pop("radiation_aperture", None)
                b["material_class"] = win_key
                b["model"] = win_spec["model"]
                for k, v in win_spec.items():
                    if k != "model":
                        b[k] = json.loads(json.dumps(v))
        return mat

    def simulate_rom(
        self,
        treated_ids: list[int],
        freq_hz: float,
        thickness_m: float = 0.10,
        cost_per_m2: float = 60.0,
        panel_material: str = "bass_trap_10cm",
        window_state: str = "closed",
    ) -> dict:
        t0 = time.perf_counter()
        mat = self.make_treated_materials(
            treated_ids, thickness_m=thickness_m, panel_material=panel_material, window_state=window_state
        )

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
        air_alpha = mat["air"].get("attenuation_alpha_np_per_m_hz", 0.0)
        omega = 2.0 * math.pi * freq_hz
        kr = omega / c0
        ki = air_alpha * freq_hz
        k_tilde_sq = complex(kr, -ki) ** 2
        Ar = Kr - k_tilde_sq * Mr
        for bid in bids:
            if bid in b_map:
                beta = evaluate_admittance(b_map[bid], freq_hz, rho0, c0)
                if beta != 0.0:
                    Ar = Ar + (1j * kr * beta) * self.model[f"Br_{bid}"]
        a = np.linalg.solve(Ar, -1j * omega * rho0 * qr)

        # 2b. Exact acoustic power radiated out through window surfaces: P_j = (Re(beta_j)/(2*rho0*c0)) * Re(a^H Br_j a)
        p_out_win_w = 0.0
        p_abs_total_w = 0.0
        for bid in bids:
            if bid in b_map:
                beta = evaluate_admittance(b_map[bid], freq_hz, rho0, c0)
                if beta.real > 0.0:
                    quad_p2 = float(np.real(np.vdot(a, self.model[f"Br_{bid}"] @ a)))
                    p_surf = (beta.real / (2.0 * rho0 * c0)) * max(quad_p2, 0.0)
                    p_abs_total_w += p_surf
                    if "window" in b_map[bid].get("name", "") or b_map[bid].get("material_class") in ("glass_window", "tilted_window", "open_window"):
                        # Closed double-glazed window transmits ~1e-3 (-30 dB) of absorbed/incident energy outside
                        tx_factor = 1.0e-3 if window_state == "closed" else 1.0
                        p_out_win_w += p_surf * tx_factor
        lw_out_db = 10.0 * math.log10(max(p_out_win_w, 1.0e-18) / 1.0e-12)
        spl_out_5m_db = lw_out_db - 10.0 * math.log10(2.0 * math.pi * 5.0 * 5.0)
        spl_out_10m_db = lw_out_db - 10.0 * math.log10(2.0 * math.pi * 10.0 * 10.0)
        leak_pct = 100.0 * p_out_win_w / max(p_abs_total_w, 1.0e-18)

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
        rt_base = evaluate_rt60(air_vol, surfaces, [], panel_material, window_state="closed")
        rt_after = evaluate_rt60(air_vol, surfaces, treated_names, panel_material, window_state=window_state)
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
            "window_leakage": {
                "window_state": window_state,
                "energy_leaked_pct": round(leak_pct, 1),
                "radiated_lw_db": round(lw_out_db, 1),
                "outdoor_spl_5m_db": round(spl_out_5m_db, 1),
                "outdoor_spl_10m_db": round(spl_out_10m_db, 1),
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
        window_state: str = "closed",
    ) -> dict:
        """One-click full deal.II C++ re-simulation for the currently toggled layout (ISS-16)."""
        t0 = time.perf_counter()
        mat = self.make_treated_materials(
            treated_ids, thickness_m=thickness_m, panel_material=panel_material, window_state=window_state
        )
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
        if length > MAX_REQUEST_BYTES:
            raise PayloadTooLargeError(f"Request body exceeds {MAX_REQUEST_BYTES // (1024 * 1024)} MB limit.")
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

        if self.path == "/api/sweep.wav":
            wav_p, _ = BACKEND.ensure_sweep_files()
            raw = wav_p.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "audio/wav")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return

        if self.path == "/api/uploaded-audio":
            items = []
            if BACKEND.audio_dir.exists():
                for sp in sorted(BACKEND.audio_dir.glob("*_summary.json")):
                    items.append(json.loads(sp.read_text(encoding="utf-8")))
            self._send_json({"count": len(items), "recordings": items})
            return

        if self.path == "/api/uploaded-photos":
            files = sorted(p.name for p in BACKEND.upload_dir.glob("*")) if BACKEND.upload_dir.exists() else []
            self._send_json({"count": len(files), "files": files})
            return

        if self.path == "/api/build-status":
            self._send_json(BACKEND.get_build_status())
            return

        if self.path == "/api/state":
            self._send_json({
                "case_name": BACKEND.case_name,
                "room": BACKEND.room,
                "zones": BACKEND.zones,
                "pain_points": PAIN_POINT_ROUTING,
                "calibrated": BACKEND.calibrated,
                "calibration_stats": BACKEND.calibration_stats,
                "build_job": BACKEND.get_build_status(),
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
        try:
            data = self._read_json()
        except PayloadTooLargeError as exc:
            self._send_json({"error": str(exc)}, status=413)
            return
        except Exception as exc:
            self._send_json({"error": f"Invalid JSON payload: {exc}"}, status=400)
            return

        if self.path == "/api/validate-room":
            room_obj = data.get("room", BACKEND.room)
            errors, warnings = validate_room(room_obj)
            self._send_json({"valid": len(errors) == 0, "errors": errors, "warnings": warnings})
            return

        if self.path == "/api/upload-audio":
            b64 = data.get("data_b64")
            if not b64:
                self._send_json({"error": "No audio data provided"}, status=400)
                return
            try:
                raw_wav = base64.b64decode(b64)
                pos = data.get("position_m")
                res = BACKEND.process_uploaded_audio(str(data.get("label", "sweep")), raw_wav, position_m=pos)
                self._send_json(res)
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=400)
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

        if self.path == "/api/build-room":
            try:
                job = BACKEND.start_build_room_job(data)
                self._send_json(job, status=202)
            except RuntimeError as exc:
                self._send_json({"error": str(exc)}, status=409)
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=400)
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=500)
            return

        if self.path == "/api/simulate-rom":
            treated_ids = [int(x) for x in data.get("treated_zone_ids", [])]
            freq_hz = float(data.get("freq_hz", 90.0))
            thickness_m = float(data.get("thickness_m", 0.10))
            panel_material = str(data.get("panel_material", "bass_trap_10cm"))
            cost_per_m2 = float(data.get("cost_per_m2", 60.0))
            window_state = str(data.get("window_state", "closed"))
            self._send_json(BACKEND.simulate_rom(
                treated_ids, freq_hz, thickness_m=thickness_m, cost_per_m2=cost_per_m2,
                panel_material=panel_material, window_state=window_state,
            ))
            return

        if self.path == "/api/verify-dealii":
            treated_ids = [int(x) for x in data.get("treated_zone_ids", [])]
            thickness_m = float(data.get("thickness_m", 0.10))
            panel_material = str(data.get("panel_material", "bass_trap_10cm"))
            window_state = str(data.get("window_state", "closed"))
            self._send_json(BACKEND.verify_dealii(
                treated_ids, thickness_m=thickness_m, panel_material=panel_material, window_state=window_state
            ))
            return

        if self.path == "/api/calibrate-sweep":
            if data.get("calibrated") is False:
                self._send_json(BACKEND.reset_calibration())
                return
            try:
                res = BACKEND.calibrate_from_sweeps(measurements=data.get("measurements"))
                self._send_json(res)
            except ValueError as exc:
                self._send_json({"calibrated": False, "error": str(exc)}, status=400)
            except Exception as exc:
                self._send_json({"calibrated": False, "error": str(exc)}, status=500)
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
    parser.add_argument("--case", type=str, default="living_room_gable")
    parser.add_argument("--data-root", type=Path, default=None, help="Custom data/ root directory (defaults to repo data/)")
    args = parser.parse_args()

    print("Loading QuietRoom Greedy RBM + VTU slice operator (auto-bootstrapping if data/ is empty)...")
    t0 = time.perf_counter()
    BACKEND = QuietRoomBackend(args.case, data_root=args.data_root)
    BACKEND.port = args.port
    print(f"Ready in {time.perf_counter() - t0:.2f} s -> http://{args.host}:{args.port}")

    server = ThreadingHTTPServer((args.host, args.port), QuietRoomHandler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down QuietRoom server.")


if __name__ == "__main__":
    main()
