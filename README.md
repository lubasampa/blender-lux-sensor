# Projector Add-on for Blender
Simple projector creation and modification for [Blender](https://www.blender.org/).

![Projector Add-on for Blender title image](/.github/gifs/title.jpg)

## What this Add-on can do for you
* Easy creation and modification of physically-based projectors.
* Real-world projector settings like [throw ratio](https://en.wikipedia.org/wiki/Throw_(projector)), [resolution](https://en.wikipedia.org/wiki/Computer_display_standard) and [lens shift](https://www.projectorcentral.com/Understanding-Lens-Offset-and-Lens-Shift.htm).
* Project test textures or your own content like images and videos.
* Preview the projections in Cycles render mode (Eevee will be supported when the needed functionality is implemented).

## Projectors Add-on in Action

#### Throw Ratio
Control the size of your projection by adjusting the throw ratio to match real-world projector specifications.
![Throw Ratio](/.github/gifs/throw_ratio.gif)

#### Lens Shift
Fine-tune the vertical and horizontal position of your projection without moving the projector itself.
![Lens Shift](/.github/gifs/lens_shift.gif)

#### Image Textures & Resolution
Load your own images or videos and set custom resolutions to match your projection content.
![Image Texture & Resolutions](/.github/gifs/image_textures_resolution.gif)

#### Random Color
Quickly assign random colors to distinguish multiple projectors in your scene.
![Random Color](/.github/gifs/random_color.gif)

## Lux Probe (Estimate)
You can add a **Lux Probe** from `View3D > Sidebar > Projector > Lux Sensor`.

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

## Note
* works with Blender 2.8 and up

## Wiki
* A growing [wiki](https://github.com/Ocupe/Projectors/wiki) to help users with this add-on. If you have problems or feel that something is missing, please feel free to request more content.

## Installation
* Download the repo by clicking the green **Code** button and then **Download ZIP** (don't unpack the file on your computer).
* Open Blender.
* Go to the User Preferences in the Addon tab.
* Click Install from File and choose the zip file you downloaded.
* Activate the add-on by clicking on the checkbox.

## Missing something?
I'm interested and open to suggestions. Let me know how you use the add-on and how it could improve. Open an issue or message me.

P.S. Germans like to call a projector, a beamer.
