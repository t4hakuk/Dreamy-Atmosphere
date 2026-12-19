"""Local integration checks against the actual Blender build."""
import hashlib
import json
import math
from pathlib import Path
import sys

import bpy
import numpy as np
from bpy_extras.object_utils import world_to_camera_view

workspace = Path(__file__).resolve().parent
sys.path.insert(0, str(workspace.parent / 'Sources'))
import dreamy_controls_v2 as panel
import preview_cache as cache

job = Path(bpy.data.filepath).parent
scene = bpy.context.scene
panel.register()
assert panel.valid(scene)
image = panel.find_original(scene)
assert image.packed_file
depth = np.load(job / 'DepthRaw.npy', mmap_mode='r')
assert tuple(image.size) == depth.shape[::-1]
assert np.isfinite(depth).all() and depth.max() > depth.min()
obj = scene.objects['PHOTO - 2.5D surface']
for i in (0, len(obj.data.vertices)//3, len(obj.data.vertices)-1):
    vertex = obj.data.vertices[i]
    projected = world_to_camera_view(scene, scene.camera, obj.matrix_world @ vertex.co)
    assert -.0001 <= projected.x <= 1.0001 and -.0001 <= projected.y <= 1.0001
assert scene.objects['ATMOSPHERE - volume scatter'].data.materials[0]
assert not [o for o in scene.objects if o.type == 'LIGHT']
settings = scene.dreamy_v2
for key, spec in panel.SPECS.items():
    default, low, high = spec[4:7]
    value = (.71, .52, .43, 1.) if isinstance(default, tuple) else low + .36 * (high - low)
    if key == 'upper':
        value = .92
    setattr(settings, key, value)
    socket, _ = panel.socket_for(scene, key)
    if isinstance(default, tuple):
        assert np.allclose(socket.default_value, value)
    else:
        assert math.isclose(socket.default_value, value, abs_tol=1e-6), (key, socket.default_value, value)
for i in range(1, 4):
    setattr(settings, f'b{i}_mute', True)
    assert panel.labeled(panel.comp_tree(scene), f'Bloom {i}').mute
settings.lower = .95
settings.upper = .01
assert settings.lower < settings.upper
assert 'FINISHED' in bpy.ops.dreamyv2.reset(key='ALL')
for key, spec in panel.SPECS.items():
    assert np.allclose(getattr(settings, key), spec[4]), key
assert all(not getattr(settings, f'b{i}_mute') for i in range(1, 4))

raw_path = job / 'Preview.exr'
raw_hash = hashlib.sha256(raw_path.read_bytes()).hexdigest()
raw = panel.cached_image('RAW')
assert tuple(raw.size) != (0, 0)
assert panel.find_original(scene) != raw
first = cache.refresh(scene, raw)
rgba = np.empty(len(first.pixels), dtype=np.float32)
first.pixels.foreach_get(rgba)
assert rgba.max() > .1 and rgba[::4].std() > .01
preview1 = hashlib.sha256((job / 'Preview.png').read_bytes()).hexdigest()
scene[panel.DIRTY] = False
settings.b1_strength = 1.8
assert not scene[panel.DIRTY]
panel._refresh_deadline = 0
panel.update_bloom()
preview2 = hashlib.sha256((job / 'Preview.png').read_bytes()).hexdigest()
assert preview1 != preview2, 'Bloom pixels did not change'
assert raw_hash == hashlib.sha256(raw_path.read_bytes()).hexdigest()
for mode in ('ORIGINAL', 'RAW', 'AFTER'):
    assert 'FINISHED' in bpy.ops.dreamyv2.compare(mode=mode)
    assert scene[panel.COMPARE] == mode
settings.density = .07
assert scene[panel.DIRTY]
assert 'FINISHED' in bpy.ops.dreamyv2.render()
assert not scene[panel.DIRTY]
assert 'FINISHED' in bpy.ops.dreamyv2.render(final=True)
assert sorted(job.glob('Dreamy-Final-*.png'))
assert tuple(bpy.data.images.load(str(sorted(job.glob('Dreamy-Final-*.png'))[-1])).size) == tuple(image.size)
bpy.context.preferences.filepaths.save_version = 0
copy = job / 'QA-reopen.blend'
bpy.ops.wm.save_as_mainfile(filepath=str(copy))
bpy.ops.wm.open_mainfile(filepath=str(copy))
assert panel.valid(bpy.context.scene)
assert math.isclose(bpy.context.scene.dreamy_v2.density, .07, abs_tol=1e-6)
assert math.isclose(bpy.context.scene.dreamy_v2.b1_strength, 1.8, abs_tol=1e-6)
assert panel.cached_image('RAW')
print('QA PASSED', json.loads((job/'manifest.json').read_text())['cycles_device'], flush=True)
