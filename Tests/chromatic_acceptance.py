import hashlib
import argparse
from pathlib import Path
import shutil
import struct
import sys
from time import perf_counter
import zlib

import bpy
import numpy as np

sys.dont_write_bytecode = True
parser = argparse.ArgumentParser()
parser.add_argument('--project', type=Path, required=True)
parser.add_argument('--scratch', type=Path, required=True)
args = parser.parse_args(sys.argv[sys.argv.index('--')+1:])
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'Sources'))
import chromatic
import dreamy_controls_v2 as panel
import preview_cache as cache

source = args.project.resolve()
folder = args.scratch.resolve()
folder.mkdir(exist_ok=True, parents=True)
assert not (folder / 'Dreamy.blend').exists(), 'Use a new scratch directory'
shutil.copy2(source, folder / 'Dreamy.blend')
bpy.ops.wm.open_mainfile(filepath=str(folder / 'Dreamy.blend'))
panel.register()
scene = bpy.context.scene
scene.render.compositor_device = 'CPU'
scene.render.compositor_precision = 'FULL'
w, h = 601, 337
scene.render.resolution_x, scene.render.resolution_y = w, h
scene.render.resolution_percentage = 100

def depth_png(path, pixels):
    h,w = pixels.shape
    def chunk(label, data):
        return struct.pack('>I', len(data)) + label + data + struct.pack('>I', zlib.crc32(label+data))
    rows = b''.join(b'\0'+row.tobytes() for row in np.asarray(pixels, dtype='>u2'))
    path.write_bytes(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w,h,16,0,0,0,0))
                     + chunk(b'IDAT', zlib.compress(rows)) + chunk(b'IEND', b''))

d = np.broadcast_to(np.where(np.arange(w)<w//3,.90,np.where(np.arange(w)<2*w//3,.50,.10)), (h,w))
depth_png(folder/'Depth16.png', np.rint(d*65535))
scene.render.image_settings.file_format = 'OPEN_EXR'
scene.render.image_settings.color_depth = '32'
scene.render.image_settings.color_mode = 'RGBA'
im = bpy.data.images.new('chart', width=w, height=h, alpha=True, float_buffer=True)
chart = np.full((h,w,4), .12, dtype=np.float32)
chart[:,:,3] = 1
for x in (100,w//2,500):
    chart[:, x-1:x+2, :3] = .8
chart[0:20,:,:3] = .4
im.pixels.foreach_set(chart.ravel())
raw_path = folder / 'Preview.exr'
im.save_render(str(raw_path), scene=scene)
raw = cache.load_image(raw_path,cache.RAW)
initial_sha = hashlib.sha256(raw_path.read_bytes()).hexdigest()

def pixels(path):
    image = bpy.data.images.load(str(path), check_existing=False)
    data=np.empty(len(image.pixels),np.float32)
    image.pixels.foreach_get(data)
    bpy.data.images.remove(image)
    return data.reshape(h,w,4)

def evaluate(name):
    started = perf_counter()
    result = cache.refresh(scene, raw)
    path = folder / (name+'.png')
    shutil.copy2(folder/'Preview.png', path)
    print('MEASURE', name, round(perf_counter()-started,4), 'seconds', flush=True)
    return pixels(path)

old_bloom = evaluate('with-bloom-before-node')
optic = chromatic.ensure(scene)
assert chromatic.ensure(scene) == optic
chromatic.sync(scene)
assert np.array_equal(old_bloom, evaluate('with-bloom-effect-off'))
for i in range(1,4):
    panel.labeled(scene.compositing_node_group,'Bloom '+str(i)).mute=True
original = evaluate('effect-off')
settings = scene.dreamy_aberration
settings.enabled = True
settings.strength = 1
settings.lateral = 1
settings.longitudinal = 0
settings.edge = 0
settings.saturation = 1
settings.width = .4
chromatic.sync(scene)
a = evaluate('lateral')
for x in (100,300,500):
    region = a[165, x-6:x+7,:3]
    print('LAT',x,np.max(np.ptp(region,axis=1)),np.argmax(region,axis=0)-6,flush=True)
assert np.max(np.ptp(a[165,96:105,:3],axis=1)) > .03
assert np.max(np.ptp(a[165,296:305,:3],axis=1)) < .015
assert np.max(np.ptp(a[10,:,:3],axis=1)) < .005, 'edge validity'
settings.lateral = 0
settings.longitudinal = 1
settings.focus = .5
settings.softness = .9
chromatic.sync(scene)
assert chromatic.depth_available(scene)
assert optic.inputs['Depth active'].default_value
b = evaluate('longitudinal')
print('LONG', [(x, b[165,x,:3].tolist(), np.max(np.ptp(b[165,x-6:x+7,:3],axis=1))) for x in (100,300,500)], flush=True)
assert np.max(np.ptp(b[165,294:307,:3],axis=1)) < .015
assert np.max(np.ptp(b[165,94:107,:3],axis=1)) > .01
assert np.sign(b[165,100,0]-b[165,100,1]) != np.sign(b[165,500,0]-b[165,500,1])
settings.reverse = True
chromatic.sync(scene)
c = evaluate('longitudinal-reversed')
assert (b[165,100,0]-b[165,100,1]) * (c[165,100,0]-c[165,100,1]) < 0
assert initial_sha == hashlib.sha256(raw_path.read_bytes()).hexdigest()
print('OPTICS PASS', flush=True)

cache.refresh(scene, raw, bypass_chromatic=True)
assert np.array_equal(original, pixels(folder/'Preview.png'))
scene.camera.location.x = .05
bpy.context.view_layer.update()
chromatic.sync(scene)
assert not optic.inputs['Depth active'].default_value
settings.lateral = .5
chromatic.sync(scene)
assert chromatic.active(scene.compositing_node_group)
scene.camera.location.x = 0.
bpy.context.view_layer.update()
settings.focus = .31
chromatic.sync(scene)
assert chromatic.depth_available(scene)
assert bpy.ops.wm.save_as_mainfile(filepath=str(folder/'Saved.blend')) == {'FINISHED'}
bpy.ops.wm.open_mainfile(filepath=str(folder/'Saved.blend'))
scene = bpy.context.scene
assert scene.dreamy_aberration.enabled
assert abs(scene.dreamy_aberration.focus - .31) < 1e-5
assert scene.dreamy_aberration.reverse
assert chromatic.depth_available(scene)
assert len([n for n in scene.compositing_node_group.nodes if n.name == chromatic.LABEL]) == 1
assert bpy.ops.dreamyv2.reset_chromatic() == {'FINISHED'}
chromatic.sync(scene)
assert not scene.dreamy_aberration.enabled and not chromatic.active(scene.compositing_node_group)
print('MIGRATION, CAMERA GUARD, COMPARISON, SAVE/RELOAD, RESET PASS', flush=True)

# Confirm scheduler coalescing and a compositor-only live update.
settings=scene.dreamy_aberration
settings.enabled=True
settings.lateral=.41
settings.lateral=.43
assert panel.update_bloom() > 0
from unittest.mock import patch
panel._refresh_deadline=0
with patch.object(cache,'raw_render',side_effect=AssertionError('Cycles must stay idle')), \
     patch.object(cache,'refresh',wraps=cache.refresh) as composite:
    assert panel.update_bloom() is None
    assert composite.call_count == 1
assert hashlib.sha256(raw_path.read_bytes()).hexdigest() == initial_sha

missing = folder/'missing-depth'
missing.mkdir()
shutil.copy2(source, missing/'Dreamy.blend')
bpy.ops.wm.open_mainfile(filepath=str(missing/'Dreamy.blend'))
scene=bpy.context.scene
scene.render.resolution_x,scene.render.resolution_y=w,h
settings=scene.dreamy_aberration
settings.enabled=True
chromatic.sync(scene)
node=scene.compositing_node_group.nodes[chromatic.LABEL]
assert chromatic.active(scene.compositing_node_group) and not node.inputs['Depth active'].default_value
np.save(missing/'DepthRaw.npy', d.astype(np.float32))
chromatic.sync(scene)
assert node.inputs['Depth active'].default_value and chromatic.depth_available(scene)
assert scene.compositing_node_group.nodes[chromatic.DEPTH].image.packed_file
assert not (missing/'Depth16.png').exists()
print('COALESCED OPTICS, UNCHANGED EXR, MISSING DEPTH, RAW FALLBACK PASS', flush=True)
