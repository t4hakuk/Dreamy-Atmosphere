# Dreamy Atmosphere

**A local, depth-aware photo relighting and cinematic optics workflow for Apple Silicon Macs.**

Dreamy Atmosphere turns a single photograph into an approximate 2.5D Blender scene. Rather than generating a new image, it uses bright areas of the original photograph as emissive surfaces, adds bounced light and volumetric scattering, and applies adjustable optical bloom and chromatic aberration.

**Current experimental release:** macOS app 0.2.4 · Blender controls 2.4.3.

[Turkish documentation / Türkçe kullanım kılavuzu](README.tr.md)

## Features

- Depth Anything V2 Base relative depth estimation, locally on MPS or CPU.
- Perspective-aligned 2.5D geometry, emissive photo texture, indirect lighting and volumetric haze in Blender Cycles.
- Three independent bloom layers and depth-aware lateral/longitudinal chromatic aberration.
- Compositor editing and one-click transfer of optical settings into the atmospheric project.
- Cached linear EXR for optical adjustments without re-rendering Cycles.
- Adjustable atmosphere cleanup designed to preserve source detail.
- Metal GPU rendering with CPU fallback; background export with progress and cancellation.
- JPEG and 16-bit PNG export, including original-size output.

## Requirements

- Apple Silicon macOS 14 or later; tested on a MacBook Air M5 with Blender 5.2.6 LTS.
- Blender installed at `/Applications/Blender.app`. The scripts use the Blender 5.2 compositor API.
- Xcode Command Line Tools (for building the SwiftUI application).
- A local Python environment with PyTorch, torchvision, OpenCV, NumPy and Pillow.
- [Depth Anything V2](https://github.com/DepthAnything/Depth-Anything-V2) and its **Base (ViT-B)** checkpoint.

The current app expects these exact dependency paths relative to the user's home folder. Dependency discovery and support for other platforms are welcome contributions.

## Setup

The following is the intended setup for a fresh development machine; the entire installation sequence has not yet been tested on a clean Mac.

1. Install Blender at the path above and install Xcode Command Line Tools if needed.
2. Prepare the upstream depth model:

   ```sh
   mkdir -p "$HOME/Documents/PhotoRelighting"
   cd "$HOME/Documents/PhotoRelighting"
   git clone https://github.com/DepthAnything/Depth-Anything-V2.git
   cd Depth-Anything-V2
   python3 -m venv .venv
   .venv/bin/python -m pip install --upgrade pip
   .venv/bin/python -m pip install torch torchvision opencv-python numpy pillow
   mkdir -p checkpoints
   ```

3. Download the **Base** checkpoint from the upstream [pre-trained models table](https://github.com/DepthAnything/Depth-Anything-V2#pre-trained-models) and place it at `~/Documents/PhotoRelighting/Depth-Anything-V2/checkpoints/depth_anything_v2_vitb.pth`. The checkpoint is NOT distributed here. See the separate model license below.
4. From the Dreamy Atmosphere repository root:

   ```sh
   zsh ./build.zsh "$PWD/DreamyAtmosphere.app"
   open "$PWD/DreamyAtmosphere.app"
   ```

   The build signs the app ad hoc for local use; it does not produce a notarized installer.

## Workflow

1. Select a photo in Dreamy Atmosphere, choose the output folder, and create a Blender project.
2. Edit the optical node graph in the generated Optik.blend. Transfer the settings to Dreamy.blend with the Dreamy panel.
3. In the Dreamy V2 sidebar, use the original, 3D and after views. Select the 3D render source to see the imported optics combined with the atmosphere.
4. Adjust lighting and haze, then calculate a new 3D preview. Bloom and aberration reuse the cached light pass.
5. Export a JPEG or 16-bit PNG at your chosen resolution. The original source image is not overwritten.

The current interface is Turkish. An English localization is a welcome contribution.

## Architecture

| Path | Purpose |
| --- | --- |
| Sources/Dreamy.swift | SwiftUI front end and job orchestration |
| Sources/depth.py | Local depth estimation and photo preparation |
| Sources/geometry.py, atmosphere.py | 2.5D geometry and Cycles lighting |
| Sources/generate.py | Blender project generation |
| Sources/dreamy_controls_v2.py | Blender sidebar and operator registration |
| Sources/preview_cache.py, metal_preview.py | Cached preview and isolated render worker |
| Sources/chromatic.py | Optical simulation |
| Sources/compositor_transfer.py, live_transfer.py, optics_editor.py | Compositor editing and transfer |
| Sources/final_export.py | Background output rendering |
| Tests/ | Blender acceptance checks; use disposable projects |

## Known limitations

- Single-image depth is relative, not measured geometry; occluded surfaces are not reconstructed.
- The working photograph is currently converted to 8-bit sRGB; 16-bit PNG output cannot restore source precision lost during import.
- Film-style aberration and atmosphere cleanup are approximations, not measured lens profiles. Residual volume noise and halos remain possible.
- High-resolution Cycles renders can take minutes and consume substantial memory. Metal stability and performance vary. CPU fallback is available.
- Clean-machine installation, additional hardware, non-macOS platforms, RAW and wide-gamut fidelity need further validation.

## Contributing

Issues, reproducible bug reports and pull requests are welcome. Priorities include **image quality first**, better source precision, physically plausible light scattering, detail-preserving cleanup, reliable Metal rendering, higher-resolution previews, and easier installation. Please test on copies of images and projects. Do not submit personal photos, model weights or private logs.

## License and credits

Dreamy Atmosphere source code is licensed under GPL-3.0 (see [LICENSE](LICENSE)). It uses Blender and the Depth Anything V2 model as separate dependencies. Credits to the Blender Foundation and [Depth Anything V2 authors](https://github.com/DepthAnything/Depth-Anything-V2).

**Model license:** Depth Anything V2 Base weights have a separate CC BY-NC 4.0 license; the upstream source code and Small weights are Apache-2.0. Dreamy's source license does not change these terms. The current Base-dependent workflow should only be used consistently with that non-commercial model license. No third-party model files or Blender binaries are included.
