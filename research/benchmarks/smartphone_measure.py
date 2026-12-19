#!/usr/bin/env python3
"""ISS-20: Smartphone acoustic measurement & magnitude-only ROM calibration toolkit.

Subcommands:
  1. generate-sweep : Generate a 48 kHz exponential (Farina) sine-sweep WAV + inverse filter.
  2. deconvolve     : Extract RIR, low-freq magnitude spectrum (30-200 Hz), and octave-band
                      Schroeder RT60 (125-4000 Hz) from a recorded phone WAV (with optional
                      near-field speaker reference normalization).
  3. calibrate-mag  : Magnitude-only hybrid impedance calibration via Greedy RBM (no phase
                      coherence required across phone recording positions).
"""

import argparse
import json
import math
import time
from pathlib import Path

import numpy as np
from scipy.io import wavfile
from scipy.optimize import minimize
from scipy.signal import butter, sosfiltfilt


def generate_exponential_sweep(
    f_start: float = 20.0,
    f_end: float = 4000.0,
    duration_s: float = 5.0,
    fs: int = 48000,
    amplitude: float = 0.7,
) -> tuple[np.ndarray, np.ndarray]:
    """Generate Farina exponential sine sweep and its exact time-reversed inverse filter."""
    n = int(round(duration_s * fs))
    t = np.arange(n, dtype=np.float64) / fs
    w1 = 2.0 * math.pi * f_start
    w2 = 2.0 * math.pi * f_end
    K = duration_s * w1 / math.log(w2 / w1)
    L = duration_s / math.log(w2 / w1)

    sweep = amplitude * np.sin(K * (np.exp(t / L) - 1.0))

    # Smooth 20 ms cosine fade-in/out to prevent clicks
    fade_n = int(0.02 * fs)
    win = np.ones(n, dtype=np.float64)
    win[:fade_n] = 0.5 * (1.0 - np.cos(math.pi * np.arange(fade_n) / fade_n))
    win[-fade_n:] = 0.5 * (1.0 + np.cos(math.pi * np.arange(fade_n) / fade_n))
    sweep *= win

    # Farina inverse filter: time-reversed sweep with -6 dB/octave amplitude decay
    decay = np.exp(-t / L)
    inv_filter = sweep[::-1] * decay
    # Normalize so convolving sweep * inv_filter yields unit peak impulse
    n_fft = 1 << int(math.ceil(math.log2(2 * n)))
    imp = np.fft.irfft(np.fft.rfft(sweep, n_fft) * np.fft.rfft(inv_filter, n_fft), n_fft)
    inv_filter /= max(float(np.max(np.abs(imp))), 1e-12)
    return sweep, inv_filter


def farinas_deconvolve(
    recording: np.ndarray,
    inv_filter: np.ndarray,
    fs: int = 48000,
    ir_duration_s: float = 1.5,
) -> np.ndarray:
    """Deconvolve linear room impulse response from a sweep recording."""
    rec = recording.astype(np.float64)
    if rec.ndim > 1:
        rec = rec[:, 0]
    n_fft = 1 << int(math.ceil(math.log2(len(rec) + len(inv_filter))))
    ir_full = np.fft.irfft(np.fft.rfft(rec, n_fft) * np.fft.rfft(inv_filter, n_fft), n_fft)

    # Direct sound arrives at peak of linear IR (harmonic distortion appears BEFORE it!)
    peak_idx = int(np.argmax(np.abs(ir_full)))
    pre_samples = int(0.005 * fs)
    start = max(0, peak_idx - pre_samples)
    ir_len = int(ir_duration_s * fs)
    ir = ir_full[start : start + ir_len]
    if len(ir) < ir_len:
        ir = np.pad(ir, (0, ir_len - len(ir)))
    return ir


def octave_band_rt60(ir: np.ndarray, fs: int = 48000) -> dict[str, float]:
    """Compute T20-extrapolated Schroeder RT60 in octave bands 125–4000 Hz."""
    bands = [125, 250, 500, 1000, 2000, 4000]
    out = {}
    nyq = 0.5 * fs
    for fc in bands:
        f_lo = max(20.0, fc / math.sqrt(2.0)) / nyq
        f_hi = min(0.95 * nyq, fc * math.sqrt(2.0)) / nyq
        sos = butter(4, [f_lo, f_hi], btype="bandpass", output="sos")
        filt = sosfiltfilt(sos, ir)
        e = filt ** 2
        sch = np.cumsum(e[::-1])[::-1]
        sch_db = 10.0 * np.log10(sch / (sch[0] + 1e-15) + 1e-15)
        i5 = int(np.argmax(sch_db <= -5.0))
        i25 = int(np.argmax(sch_db <= -25.0))
        out[str(fc)] = round(float(3.0 * (i25 - i5) / fs), 3) if i25 > i5 else 0.0
    return out


def calibrate_magnitude_only(
    model: dict,
    CV: np.ndarray,
    freqs_hz: list[float],
    spl_meas_db: np.ndarray,
    cal_mask: np.ndarray,
    c0: float = 343.0,
    rho0: float = 1.204,
    beta_init: float = 0.06,
) -> tuple[list[complex], dict]:
    """Magnitude-only ROM impedance calibration (no phase coherence across mics needed!).

    spl_meas_db: shape (n_freqs, n_mics) measured SPL in dB (arbitrary global offset per freq).
    """
    Kr, Mr, qr = model["Kr"], model["Mr"], model["qr"]
    bids = [int(b) for b in model["boundary_ids"]]
    Br_list = [model[f"Br_{bid}"] for bid in bids]
    n_walls = len(bids)

    def predict_spl(betas: list[complex]) -> np.ndarray:
        out = np.zeros((len(freqs_hz), CV.shape[0]), dtype=np.float64)
        for f_i, f in enumerate(freqs_hz):
            omega = 2.0 * math.pi * f
            kr = omega / c0
            Ar = Kr - (kr * kr) * Mr
            for j, beta in enumerate(betas):
                Ar = Ar + (1j * kr * beta) * Br_list[j]
            a = np.linalg.solve(Ar, -1j * omega * rho0 * qr)
            p_mag = np.abs(CV @ a)
            out[f_i] = 20.0 * np.log10(np.maximum(p_mag, 1e-12))
        return out

    def loss_fn(params: np.ndarray) -> float:
        betas = [complex(params[2 * j], params[2 * j + 1]) for j in range(n_walls)]
        spl_pred = predict_spl(betas)
        mse = 0.0
        for f_i in range(len(freqs_hz)):
            sm = spl_meas_db[f_i, cal_mask]
            sp = spl_pred[f_i, cal_mask]
            # Remove single unknown speaker/mic gain offset per frequency
            offset = float(np.mean(sm - sp))
            mse += float(np.mean((sm - (sp + offset)) ** 2))
        return mse / len(freqs_hz)

    t0 = time.perf_counter()
    x0 = np.array([beta_init, 0.0] * n_walls, dtype=np.float64)
    bounds = [(0.005, 0.40), (-0.30, 0.30)] * n_walls
    res = minimize(loss_fn, x0, method="L-BFGS-B", bounds=bounds, options={"maxiter": 60})
    opt_s = time.perf_counter() - t0

    betas_opt = [complex(res.x[2 * j], res.x[2 * j + 1]) for j in range(n_walls)]
    spl_opt = predict_spl(betas_opt)
    test_mask = ~cal_mask

    def rmse_on(spl_p, mask):
        if not np.any(mask):
            return None
        rmses = []
        for f_i in range(len(freqs_hz)):
            sm, sp = spl_meas_db[f_i, mask], spl_p[f_i, mask]
            off = float(np.mean(sm - sp))
            rmses.append(float(np.sqrt(np.mean((sm - (sp + off)) ** 2))))
        return float(np.mean(rmses))

    spl_base = predict_spl([complex(beta_init, 0.0)] * n_walls)
    eval_mask = test_mask if np.any(test_mask) else cal_mask
    base_rmse = rmse_on(spl_base, eval_mask)
    cal_rmse = rmse_on(spl_opt, eval_mask)
    info = {
        "opt_time_s": round(opt_s, 2),
        "rom_evals": int(res.nfev),
        "eval_split": "heldout" if np.any(test_mask) else "in_sample",
        "baseline_heldout_spl_rmse_db": round(base_rmse, 3) if base_rmse is not None else None,
        "calibrated_heldout_spl_rmse_db": round(cal_rmse, 3) if cal_rmse is not None else None,
    }
    return betas_opt, info


def main():
    parser = argparse.ArgumentParser(description="QuietRoom smartphone measurement & magnitude-only calibration toolkit.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_gen = sub.add_parser("generate-sweep", help="Generate exponential sine sweep WAV + inverse filter.")
    p_gen.add_argument("--out-dir", type=Path, required=True)
    p_gen.add_argument("--f-start", type=float, default=20.0)
    p_gen.add_argument("--f-end", type=float, default=4000.0)
    p_gen.add_argument("--duration", type=float, default=5.0)
    p_gen.add_argument("--fs", type=int, default=48000)

    p_dec = sub.add_parser("deconvolve", help="Deconvolve a phone WAV recording into RIR + octave RT60.")
    p_dec.add_argument("--recording", type=Path, required=True)
    p_dec.add_argument("--inv-filter", type=Path, required=True)
    p_dec.add_argument("--nearfield-ref", type=Path, default=None, help="Optional near-field speaker reference IR (.npy)")
    p_dec.add_argument("--out-dir", type=Path, required=True)

    args = parser.parse_args()
    if args.cmd == "generate-sweep":
        args.out_dir.mkdir(parents=True, exist_ok=True)
        sweep, inv = generate_exponential_sweep(args.f_start, args.f_end, args.duration, args.fs)
        wav_path = args.out_dir / "quietroom_sweep_20_4000Hz.wav"
        inv_path = args.out_dir / "quietroom_inv_filter.npy"
        wavfile.write(wav_path, args.fs, (sweep * 32767.0).astype(np.int16))
        np.save(inv_path, inv)
        print(f"Generated sweep WAV: {wav_path} ({args.duration}s, {args.fs} Hz)")
        print(f"Generated inverse filter: {inv_path}")

    elif args.cmd == "deconvolve":
        fs, rec = wavfile.read(args.recording)
        if rec.dtype == np.int16:
            rec = rec.astype(np.float64) / 32768.0
        inv = np.load(args.inv_filter)
        ir = farinas_deconvolve(rec, inv, fs=fs)
        rt60 = octave_band_rt60(ir, fs=fs)

        freqs = np.fft.rfftfreq(len(ir), 1.0 / fs)
        mag = np.abs(np.fft.rfft(ir))
        if args.nearfield_ref and args.nearfield_ref.exists():
            ref_ir = np.load(args.nearfield_ref)
            ref_mag = np.abs(np.fft.rfft(ref_ir, len(ir)))
            mag = mag / np.maximum(ref_mag, 1e-4 * np.max(ref_mag))

        mask = (freqs >= 30.0) & (freqs <= 200.0)
        spl_rel = 20.0 * np.log10(np.maximum(mag[mask], 1e-12))
        spl_rel -= float(np.mean(spl_rel))

        args.out_dir.mkdir(parents=True, exist_ok=True)
        np.save(args.out_dir / "ir.npy", ir)
        report = {
            "fs_hz": int(fs),
            "octave_rt60_s": rt60,
            "freqs_30_200_hz": [round(float(f), 2) for f in freqs[mask]],
            "rel_spl_db": [round(float(x), 2) for x in spl_rel],
        }
        (args.out_dir / "measurement_report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(f"Deconvolved {args.recording.name}: octave RT60 = {rt60}")


if __name__ == "__main__":
    main()
