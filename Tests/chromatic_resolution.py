from pathlib import Path
import argparse
import sys
import numpy as np
import bpy
sys.dont_write_bytecode=True
parser = argparse.ArgumentParser()
parser.add_argument('--project', type=Path, required=True)
parser.add_argument('--scratch', type=Path, required=True)
args = parser.parse_args(sys.argv[sys.argv.index('--')+1:])
sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'Sources'))
import chromatic
import dreamy_controls_v2 as panel
import preview_cache as cache
q = args.scratch.resolve()
q.mkdir(parents=True)
# Replay on a separate project copy because the preview cache uses the active directory.
import shutil
shutil.copy2(args.project, q / 'Dreamy.blend')
bpy.ops.wm.open_mainfile(filepath=str(q / 'Dreamy.blend'))
panel.register()
scene=bpy.context.scene
scene.render.compositor_device='CPU'
scene.render.image_settings.file_format='OPEN_EXR'
scene.render.image_settings.color_mode='RGBA'
scene.render.image_settings.color_depth='32'
for i in range(1,4):
    panel.labeled(scene.compositing_node_group,'Bloom '+str(i)).mute=True
settings=scene.dreamy_aberration
settings.enabled=True
settings.lateral=1.
settings.longitudinal=0.
settings.strength=1.
settings.width=.4
settings.edge=0.
settings.saturation=1.
chromatic.sync(scene)
widths=[]
for width in (601,1202,2404):
    height=width//2
    array=np.zeros((height,width,4),np.float32)
    array[:,:,:3]=.12
    array[:,:,3]=1
    x=round(width*.83)
    stripe=max(1,round(width*.003))
    array[:,x-stripe:x+stripe+1,:3]=.80
    img=bpy.data.images.new('resolution', width=width, height=height, alpha=True,float_buffer=True)
    img.pixels.foreach_set(array.ravel())
    img.save_render(str(q/f'{width}.exr'),scene=scene)
    linear=bpy.data.images.load(str(q/f'{width}.exr'),check_existing=False)
    result=cache.refresh(scene,linear)
    output=np.empty(len(result.pixels),np.float32)
    result.pixels.foreach_get(output)
    output=output.reshape(height,width,4)
    axis=np.arange(x-24,x+25)
    luminosity=np.maximum(0,output[height//2,axis,:3]-.12)
    centers=np.average(axis[:,None]*np.ones((1,3)),axis=0,weights=luminosity)
    offset=abs(centers[0]-centers[2])
    widths.append(offset/width)
    print('WIDTH',width,round(offset,3),round(100*offset/width,4),'percent',flush=True)
assert max(widths)/min(widths)<1.08, widths
print('NORMALIZED WIDTH PASS')

# Verify alpha and HDR using the native compositor without a display transform in the output.
tree=scene.compositing_node_group.copy()
helper=bpy.data.scenes.new('HDR and alpha probe')
camera_data=bpy.data.cameras.new('probe')
helper.camera=bpy.data.objects.new('probe',camera_data)
helper.collection.objects.link(helper.camera)
helper.render.engine=cache.DREAMYV2_RENDER_cache.bl_idname
helper.render.compositor_device='CPU'
helper.render.compositor_precision='FULL'
helper.render.resolution_x=601
helper.render.resolution_y=337
helper.render.resolution_percentage=100
helper.render.image_settings.file_format='OPEN_EXR'
helper.render.image_settings.color_mode='RGBA'
helper.render.image_settings.color_depth='32'
helper.render.film_transparent=True
helper.render.filepath=str(q/'hdr-alpha.exr')
helper.compositing_node_group=tree
rgba=np.zeros((337,601,4),np.float32)
rgba[:,:,3]=.44
rgba[:,:,0]=1.75
rgba[:,:,1]=1.5
rgba[:,:,2]=1.25
chart=bpy.data.images.new('HDR alpha source',width=601,height=337,alpha=True,float_buffer=True)
chart.alpha_mode='PREMUL'
chart.pixels.foreach_set(rgba.ravel())
chart.save_render(str(q/'hdr-src.exr'),scene=helper)
file=bpy.data.images.load(str(q/'hdr-src.exr'), check_existing=False)
source=tree.nodes.new('CompositorNodeImage')
source.image=file
tree.links.new(source.outputs['Image'],panel.labeled(tree,'Bloom 1').inputs['Image'])
for n in list(tree.nodes):
    if n.type=='R_LAYERS': tree.nodes.remove(n)
assert bpy.ops.render.render(scene=helper.name,write_still=True)=={'FINISHED'}
ret=bpy.data.images.load(str(q/'hdr-alpha.exr'),check_existing=False)
out=np.empty(len(ret.pixels),np.float32)
ret.pixels.foreach_get(out)
out=out.reshape(337,601,4)
assert np.allclose(out[:,:,3],.44,atol=1e-4) and np.max(out[:,:,:3])>1.5
print('HDR + ALPHA PASS', np.max(out[:,:,:3]), out[100,100,3],flush=True)
