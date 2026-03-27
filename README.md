# Lux Sensor Add-on for Blender
Standalone lux probe tools for [Blender](https://www.blender.org/).

## What this add-on does
* Adds Lux Probes in `View3D > Sidebar > Lux Sensor`.
* Measures estimated illuminance in lux at selected probe positions.
* Uses a temporary Cycles render and compositor viewer output to sample scene lighting.
* Shows the last measured lux value directly in the viewport overlay.

## How it works
You can add a **Lux Probe** from `View3D > Sidebar > Lux Sensor`.

How it works:
* Creates a temporary white micro-plane at probe position.
* Renders a small Cycles image and reads lighting from compositor.
* Prefers `Diffuse Direct` pass (`DIRECT_ONLY`). If unavailable and mode allows, falls back to `Combined`.
* Converts measured radiometric value to lux using:
  * `E_rad (W/m^2) = pi * L`
  * `lux = E_rad * efficacy_lm_per_w` (default `380 lm/W`)

Notes:
* Lux is an estimate, not a physical meter API from Blender.
* Measurement is manual (`Measure Lux`) to avoid per-frame slowdown.
* Global render/compositor settings are restored after each measurement.

## Compatibility
* Targets Blender 4.2 and newer.

## Installation
* Download this repository as ZIP.
* Open Blender.
* Go to `Edit > Preferences > Add-ons`.
* Click `Install from Disk` and choose the ZIP file.
* Enable the `Lux Sensor` add-on.
