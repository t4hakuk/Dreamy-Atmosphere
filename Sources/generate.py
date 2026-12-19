"""Build one isolated Dreamy project in a new Blender process."""
import argparse
import json
from pathlib import Path
import sys

import bpy

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from geometry import make_geometry
from atmosphere import make_atmosphere, make_bloom_tree
import dreamy_controls_v2 as panel
import preview_cache as cache
import chromatic


def save_optics_editor(folder):
    # Start a flat compositor project with Blender's default workspace layout.
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.name = 'Dreamy Optics'
    photo = bpy.data.images.load(str(folder / 'Photo.png'))
    photo.pack()
    scene.render.resolution_x, scene.render.resolution_y = photo.size
    scene.view_settings.view_transform = 'Standard'
    scene['dreamy_transfer_sibling'] = 'Dreamy.blend'
    make_bloom_tree(scene, photo)
    viewer = bpy.data.images.get('Viewer Node')
    for screen in bpy.data.screens:
        if screen.name == 'Compositing':
            for area in screen.areas:
                if area.type == 'IMAGE_EDITOR':
                    area.spaces.active.image = viewer or photo
                elif area.type == 'NODE_EDITOR':
                    area.spaces.active.show_backdrop = False
                    area.spaces.active.show_region_ui = True
    path = folder / 'Optik.blend'
    pending = folder / '.Optik-building.blend'
    bpy.ops.wm.save_as_mainfile(filepath=str(pending))
    pending.replace(path)
    return path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--job', type=Path, required=True)
    parser.add_argument('--quality', choices=('quick', 'normal'), default='normal')
    parser.add_argument('--device', choices=('auto', 'cpu'), default='auto')
    args = parser.parse_args(sys.argv[sys.argv.index('--') + 1:])
    folder = args.job
    info = folder / 'manifest.json'
    manifest = json.loads(info.read_text(encoding='utf-8'))
    output = folder / 'Dreamy.blend'
    if output.exists():
        raise FileExistsError(output)
    scene, obj, photo = make_geometry(folder / 'Photo.png', folder / 'DepthRaw.npy',
                                      240 if args.quality == 'quick' else 400)
    make_atmosphere(scene, obj, photo)
    panel.register()
    scene['dreamy_schema'] = 1
    chromatic.sync(scene, create=True)
    scene['dreamy_v2_compare'] = 'AFTER'
    scene.render.filepath = '//Dreamy-Final.png'
    scene.render.image_settings.color_depth = '16'
    target = 480 if args.quality == 'quick' else 1280
    size = max(photo.size)
    scene.render.resolution_percentage = max(1, min(100, round(100 * target / size)))
    scene.cycles.samples = 6 if args.quality == 'quick' else 12
    scene.cycles.device = 'CPU'
    if not panel.valid(scene) or not photo.packed_file:
        raise RuntimeError('Dreamy sahnesi eksik.')
    for screen in bpy.data.screens:
        if screen.name == 'Layout':
            for area in screen.areas:
                if area.type == 'VIEW_3D':
                    area.type = 'IMAGE_EDITOR'
                    panel.set_image(area, photo)
    # Save a recoverable scene before starting a render. Preserve it on failure.
    bpy.context.preferences.filepaths.save_version = 0
    pending = folder / '.Dreamy-building.blend'
    bpy.ops.wm.save_as_mainfile(filepath=str(pending))
    if args.device == 'auto':
        print('Checking Cycles Metal devices', flush=True)
        try:
            panel.select_metal(bpy.context)
            scene.cycles.device = 'GPU'
        except RuntimeError as error:
            print(f'Metal kullanılamadı: {error}', flush=True)
    print(f'Cycles preview: {scene.cycles.device}', flush=True)
    raw_path = folder / 'Preview.exr'
    raw_path.unlink(missing_ok=True)
    try:
        cache.raw_render(scene, raw_path)
    except RuntimeError:
        if scene.cycles.device == 'CPU':
            raise
        print('Metal render başarısız, CPU ile yeniden deneniyor.', flush=True)
        raw_path.unlink(missing_ok=True)
        scene.cycles.device = 'CPU'
        cache.raw_render(scene, raw_path)
    scene['dreamy_metal_verified'] = scene.cycles.device == 'GPU'
    raw = cache.load_image(raw_path, cache.RAW)
    after = cache.refresh(scene, raw, **cache.cleaning_options(scene))
    scene[cache.FINGERPRINT] = panel.fingerprint(scene)
    scene[panel.DIRTY] = False
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type == 'IMAGE_EDITOR':
                panel.set_image(area, after)
    bpy.ops.wm.save_as_mainfile(filepath=str(pending))
    pending.replace(output)
    manifest.update(state='complete', blend=output.name, preview='Preview.png',
                    preview_linear='Preview.exr', cycles_device=scene.cycles.device,
                    preview_dimensions=list(raw.size), preview_samples=scene.cycles.samples)
    editor = save_optics_editor(folder)
    manifest['optics_editor'] = editor.name
    staged = info.with_suffix('.tmp')
    staged.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    staged.replace(info)
    print(f'DREAMY_READY {output}', flush=True)


if __name__ == '__main__':
    main()
