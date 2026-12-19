# ADR 002: Environmental Air Properties & Building/Geo Priors

- **Date:** 2026-12-19
- **Status:** Accepted
- **Scope:** `perception/`, `schemas/`, `solver/`, `optimization/rt60_midhigh.py`

## Context

To improve real-world acoustic accuracy without over-complicating data capture, we evaluated whether QuietRoom should embed geo-location lookups for ambient temperature, relative humidity, building metadata, and window shading.

## Quantitative Feasibility Analysis

1. **Ambient Temperature ($T$):**
   - $c_0 \approx 331.3 + 0.606\,T$. Indoor living rooms stay near 18–25 °C ($c_0 \approx 342.2\text{–}346.5\text{ m/s}$), a **±0.6%** modal-frequency shift (±0.35 Hz at 60 Hz)—negligible compared to a 5 cm geometry error or wall-material uncertainty (±5 dB in Test 14).
   - Indoor HVAC decouples room temperature from outdoor weather, making GPS/weather APIs unhelpful.
2. **Relative Humidity ($RH$):**
   - Molecular air absorption (ISO 9613-1) is $< 0.0005\text{ dB/m}$ in our 20–200 Hz FEM band and shifts living-room $RT_{60}$ by only ~0.02–0.04 s even at 4 kHz.
3. **Building / Wall Construction Priors:**
   - Hidden wall structure behind paint (hollow gypsum drywall vs. solid brick/concrete) is the **#1 real-world material uncertainty** (Tests 07, 09, 14).
   - External GIS/building databases are incomplete and introduce privacy overhead, whereas a 1-tap user toggle (**Drywall / Brick-Concrete / Not sure**) directly narrows `ISS-12` material-uncertainty bounds.
4. **Window Shades / Curtains:**
   - External building/solar-orientation metadata cannot reliably infer interior curtains or blinds, while room photos show them directly.

## Decision

- **No GPS, weather, or external GIS/building APIs** in QuietRoom.
- Use fixed indoor defaults (**`21 °C`** / $c_0 = 344.0\text{ m/s}$, **`50% RH`**) with an optional manual override in `materials.json`.
- Add a lightweight optional **"Wall construction: Drywall / Brick-Concrete / Not sure"** selector in the capture UI (`ISS-19` / `ISS-02`) to tighten `ISS-12` ROM uncertainty bounds.
- Detect curtains, blinds, and window coverings directly from room photos in `perception/` (`ISS-02`).
