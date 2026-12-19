import bpy
import numpy as np


def make_geometry(photo, raw_path, grid):
    raw = np.load(raw_path, mmap_mode='r')
    if raw.ndim != 2 or not np.isfinite(raw).all():
        raise ValueError('Invalid depth map')
    h, w = raw.shape
    # New scene in a separate Blender process; never save over an existing file.
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    img = bpy.data.images.load(str(photo), check_existing=True)
    if tuple(img.size) != (w, h):
        raise ValueError(f'Image dimensions {tuple(img.size)} do not match depth {(w,h)}')
    img.pack()
    # Sample the depth map on a manageable grid. The relative-depth-to-distance
    # calibration and focal length are artistic guesses, not measured distances.
    nx = min(w, max(2, round(grid * w / max(w, h))))
    ny = min(h, max(2, round(grid * h / max(w, h))))
    xs = np.linspace(0, w - 1, nx).round().astype(int)
    ys = np.linspace(0, h - 1, ny).round().astype(int)
    d = np.asarray(raw[np.ix_(ys, xs)], dtype=np.float32)
    lo, hi = float(raw.min()), float(raw.max())
    d = np.clip((d-lo)/max(hi-lo, 1e-8), 0, 1)
    z = 1.0 / (0.22 + 0.28*d)
    u, v = np.meshgrid(np.linspace(0,1,nx), np.linspace(0,1,ny))
    scale = 36/50
    verts = np.stack(((u-.5)*z*scale, (.5-v)*z*scale*h/w, -z), axis=-1).reshape(-1,3)
    uvs = np.stack((u,1-v),axis=-1).reshape(-1,2)
    a = np.arange(nx*ny).reshape(ny,nx)
    faces = np.stack((a[:-1,:-1],a[1:,:-1],a[1:,1:],a[:-1,1:]), axis=-1).reshape(-1,4)
    mesh = bpy.data.meshes.new('Photo depth surface')
    mesh.from_pydata(verts.tolist(), [], faces.tolist())
    mesh.update()
    obj = bpy.data.objects.new('PHOTO - 2.5D surface', mesh)
    scene.collection.objects.link(obj)
    uv = mesh.uv_layers.new(name='Photo UV')
    indices = np.empty(len(mesh.loops), dtype=np.int32)
    mesh.loops.foreach_get('vertex_index', indices)
    uv_values = np.asarray(uvs[indices], dtype=np.float32).ravel()
    try:
        uv.uv.foreach_set('vector', uv_values)
    except (AttributeError, RuntimeError, TypeError):
        uv.data.foreach_set('uv', uv_values)
    mesh.polygons.foreach_set('use_smooth', np.ones(len(mesh.polygons), dtype=np.bool_))
    cam_data = bpy.data.cameras.new('Photo camera'); cam_data.lens = 50; cam_data.sensor_width = 36; cam_data.sensor_fit = 'HORIZONTAL'
    cam = bpy.data.objects.new('CAMERA - original framing', cam_data); scene.collection.objects.link(cam)
    cam.location = (0,0,0); cam.rotation_euler = (0,0,0); scene.camera = cam
    world = bpy.data.worlds.new('Dark environment'); scene.world = world; world.use_nodes = True
    world.node_tree.nodes.get('Background').inputs['Strength'].default_value = 0.0
    scene.render.resolution_x = w; scene.render.resolution_y = h; scene.render.resolution_percentage = 25
    scene.render.image_settings.file_format = 'PNG'
    scene.view_settings.view_transform = 'Standard'
    try:
        scene.view_settings.look = 'None'
    except (TypeError, ValueError):
        pass
    return scene, obj, img
