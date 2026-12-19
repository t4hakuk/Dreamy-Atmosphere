"""Keep a linear pre-Bloom EXR and evaluate the original Glare nodes on it."""
from pathlib import Path
import uuid

import bpy
import chromatic

RAW = 'Dreamy · 3B (EXR)'
AFTER = 'Dreamy · Bloom'
PHOTO_AFTER = 'Dreamy · Fotoğraf optiği'
FINGERPRINT = 'dreamy_v2_cache_settings'


class DREAMYV2_RENDER_cache(bpy.types.RenderEngine):
    bl_idname = 'DREAMY_V2_CACHE'
    bl_label = 'Dreamy Bloom Cache'
    bl_use_shading_nodes_custom = True
    bl_use_postprocess = True

    def render(self, depsgraph):
        # The compositor reads the EXR through an Image node. The required
        # render layer is deliberately empty and has no scene geometry.
        scale = depsgraph.scene.render.resolution_percentage / 100
        width = int(depsgraph.scene.render.resolution_x * scale)
        height = int(depsgraph.scene.render.resolution_y * scale)
        result = self.begin_result(0, 0, width, height)
        self.end_result(result)


def project_directory():
    return Path(bpy.data.filepath).parent


def load_image(path, name):
    image = bpy.data.images.get(name)
    if not image:
        image = bpy.data.images.load(str(path), check_existing=False)
        image.name = name
    else:
        image.filepath = str(path)
        image.reload()
    if min(image.size) == 0:
        raise RuntimeError(f'Önizleme okunamadı: {path.name}')
    image.filepath = '//' + path.name
    image.use_fake_user = True
    return image


def refresh(scene, raw, *, bypass_chromatic=False, is_current=None,
            photo_preview=False, max_side=0, chromatic_probe=False,
            output_path=None, jpeg_quality=95, detail_original=None, target_size=None,
            clean_original=None, cleanup=0.):
    output = output_path or project_directory() / ('PreviewOptics.png' if photo_preview else 'Preview.png')
    width, height = raw.size
    scale = min(1., max_side / max(width, height)) if max_side else 1.
    size = target_size or (max(1, round(width * scale)), max(1, round(height * scale)))
    temporary = output.with_name(f'.bloom-{uuid.uuid4().hex}{output.suffix}')
    helper = bpy.data.scenes.new('Dreamy Bloom evaluation')
    tree = scene.compositing_node_group.copy()
    camera_data = bpy.data.cameras.new('Dreamy compositor camera')
    camera = bpy.data.objects.new(camera_data.name, camera_data)
    helper.collection.objects.link(camera)
    helper.camera = camera
    try:
        helper.render.engine = DREAMYV2_RENDER_cache.bl_idname
        helper.render.resolution_x, helper.render.resolution_y = size
        helper.render.resolution_percentage = 100
        jpeg = output.suffix.lower() in {'.jpg', '.jpeg'}
        helper.render.image_settings.file_format = 'JPEG' if jpeg else 'PNG'
        helper.render.image_settings.color_mode = 'RGBA' if scene.render.film_transparent and not jpeg else 'RGB'
        helper.render.image_settings.color_depth = '8' if jpeg else '16'
        if jpeg:
            helper.render.image_settings.quality = jpeg_quality
        helper.render.filepath = str(temporary)
        helper.view_settings.view_transform = scene.view_settings.view_transform
        helper.view_settings.look = scene.view_settings.look
        helper.view_settings.exposure = scene.view_settings.exposure
        helper.view_settings.gamma = scene.view_settings.gamma
        helper.render.compositor_device = scene.render.compositor_device
        helper.compositing_node_group = tree
        if chromatic_probe:
            optics = tree.nodes.get(chromatic.LABEL)
            if optics:
                for name, value in (*chromatic.PROBE_VALUES.items(), ('Lateral active',True)):
                    optics.inputs[name].default_value = value
                chromatic.route(tree, True)
        elif bypass_chromatic:
            chromatic.route(tree, False)
        helper.render.compositor_precision = ('FULL' if chromatic.active(tree)
                                              else scene.render.compositor_precision)
        source = tree.nodes.new('CompositorNodeImage')
        source.image = raw
        image_out = source.outputs['Image']
        if clean_original is not None and cleanup > 0:
            image_out = clean_lighting(tree, scene, image_out, clean_original, (width, height),
                                       size, cleanup, detail_original is not None)
        elif detail_original is not None:
            image_out = restore_detail(tree, scene, image_out, detail_original, (width, height), size)
        elif size != (width, height):
            image_out = resize(tree, image_out, size)
        targets = [link.to_socket for link in tree.links
                   if link.from_node.type == 'R_LAYERS' and link.from_socket.name == 'Image']
        for target in targets:
            tree.links.new(image_out, target)
        for node in list(tree.nodes):
            if node.type in {'R_LAYERS', 'VIEWER', 'OUTPUT_FILE'}:
                tree.nodes.remove(node)
        def evaluate():
            result = bpy.ops.render.render(scene=helper.name, write_still=True)
            if 'FINISHED' not in result or not temporary.is_file():
                raise RuntimeError('Optik önizleme oluşturulamadı.')

        try:
            evaluate()
        except RuntimeError:
            if helper.render.compositor_device == 'CPU':
                raise
            temporary.unlink(missing_ok=True)
            helper.render.compositor_device = 'CPU'
            print('Dreamy optics: compositor CPU fallback', flush=True)
            evaluate()
        if is_current is not None and not is_current():
            return None
        temporary.replace(output)
        return output if output_path is not None else load_image(output, PHOTO_AFTER if photo_preview else AFTER)
    finally:
        bpy.data.scenes.remove(helper)
        bpy.data.objects.remove(camera, do_unlink=True)
        bpy.data.cameras.remove(camera_data)
        bpy.data.node_groups.remove(tree)
        temporary.unlink(missing_ok=True)



def resize(tree, image, size):
    node = tree.nodes.new('CompositorNodeScale')
    node.inputs['Type'].default_value = 'Render Size'
    node.inputs['Frame Type'].default_value = 'Stretch'
    tree.links.new(image, node.inputs['Image'])
    return node.outputs['Image']


def aligned_original(scene):
    if not chromatic.camera_aligned(scene):
        return None
    photo = scene.objects.get('PHOTO - 2.5D surface')
    material = photo.active_material if photo else None
    if not material or not material.node_tree:
        return None
    source = next((n.image for n in material.node_tree.nodes if n.type == 'TEX_IMAGE' and n.image), None)
    if source and tuple(source.size) == (scene.render.resolution_x, scene.render.resolution_y):
        return source
    return None


def cleaning_options(scene):
    strength = getattr(getattr(scene, 'dreamy_v2', None), 'clean_atmosphere', 0.)
    return dict(clean_original=aligned_original(scene), cleanup=strength) if strength > 0 else {}


def base_photo(g, tree, scene, original, high_size):
    source = g.node('CompositorNodeImage', 'Original detail source')
    # Image nodes carry an image datablock, not an input socket.
    source.image = original
    image = source.outputs['Image']
    photo = next((obj for obj in scene.objects if obj.name == 'PHOTO - 2.5D surface'), None)
    material = photo.active_material if photo else None
    emission = next((node for node in material.node_tree.nodes
                     if node.label == 'Preserve original photo for camera'), None) if material else None
    brightness = float(emission.inputs['Strength'].default_value) if emission else 1.
    original_full = resize(tree, image, high_size) if tuple(original.size) != high_size else image
    return g.vector('SCALE', original_full, brightness)


def restore_detail(tree, scene, raw, original, low_size, high_size):
    """Reconstruct the photograph's fine detail over the lower-resolution light pass."""
    g = chromatic.Graph(tree)
    base = base_photo(g, tree, scene, original, high_size)
    # The previous chained absolute Scale nodes left a centered, smaller
    # domain after compositor realization. Use a native same-domain low-pass
    # filter instead; only the raw lighting pass needs actual resizing.
    # Separate detail at a scale large enough to remove small blotches left
    # by denoising the sparsely sampled volume, but not broad light gradients.
    radius = max(1.0, max(high_size) * .00125,
                 max(h / max(1, l) for h, l in zip(high_size, low_size)) * .65)
    base_up = g.blur(base, radius, 'Same-domain photo low pass')
    raw_up = resize(tree, raw, high_size)
    raw_low = g.blur(raw_up, radius, 'Smooth sampled illumination')
    detail = g.vector('SUBTRACT', base, base_up)
    # Attenuate detail where the atmosphere has darkened the underlying surface.
    luma = (.2126, .7152, .0722)
    transmission = g.math('MINIMUM', 1., g.math('MAXIMUM', 0., g.math('DIVIDE',
                             g.vector('DOT_PRODUCT', raw_low, luma),
                             g.math('MAXIMUM', .001, g.vector('DOT_PRODUCT', base_up, luma)))))
    combined = g.vector('ADD', raw_low, g.vector('SCALE', detail, transmission))
    # Keep original alpha semantics; Dreamy photo projects typically use opaque images.
    channels = g.split(combined)
    return g.color(channels['X'], channels['Y'], channels['Z'], g.rgb(raw_up)['Alpha'])


def clean_lighting(tree, scene, raw, original, low_size, high_size, strength, detail=False):
    """Guided local affine illumination estimate in scene-linear RGB.

    Use the source photo as a guide, not as a denoising target. Fit scalar
    transmission and RGB illumination offset locally, then smooth only those
    coefficients. Regularization favors preserving the source in flat regions.
    No claim of physically measured transmission is made.
    """
    g = chromatic.Graph(tree)
    m, v = g.math, g.vector
    base = base_photo(g, tree, scene, original, high_size)
    rendered = resize(tree, raw, high_size) if low_size != high_size else raw
    luma = (.2126, .7152, .0722)
    guide = v('DOT_PRODUCT', base, luma)
    measured = v('DOT_PRODUCT', rendered, luma)
    radius = max(1.5, max(high_size) * .0035)
    def smooth(value, label):
        # Blur scalar via the red channel of a uniform vector, not an implicit
        # color-to-float luminance transformation.
        return g.blur(value, radius, label)
    def scalar(value, label):
        return g.rgb(smooth(g.color(value, value, value), label))['Red']
    mean_base = smooth(base, 'Photo mean')
    mean_render = smooth(rendered, 'Rendered mean')
    mean_y = v('DOT_PRODUCT', mean_base, luma)
    mean_r = v('DOT_PRODUCT', mean_render, luma)
    var = m('MAXIMUM', 0., m('SUBTRACT', scalar(m('MULTIPLY',guide,guide),'Guide square mean'),
                                m('MULTIPLY',mean_y,mean_y)))
    cov = m('SUBTRACT', scalar(m('MULTIPLY',guide,measured),'Guide/render product mean'),
                        m('MULTIPLY',mean_y,mean_r))
    prior = m('MINIMUM', 1., m('MAXIMUM', 0., m('DIVIDE',mean_r,m('MAXIMUM',.0001,mean_y))))
    reg = m('ADD', .000001, m('MULTIPLY', .006, m('MULTIPLY',mean_y,mean_y)))
    a = m('MINIMUM', 1., m('MAXIMUM', 0., m('DIVIDE',
        m('ADD',cov,m('MULTIPLY',reg,prior)),m('ADD',var,reg))))
    b = v('SUBTRACT', mean_render, v('SCALE',mean_base,a))
    a_smooth = scalar(a,'Stable transmission')
    b_smooth = smooth(b,'Stable added illumination')
    cleaned = v('ADD',v('SCALE',base,a_smooth),b_smooth)
    # Do not clamp HDR highlights. A negative reconstructed light value is
    # nonphysical; floor only negative channels before color management.
    cleaned = v('MAXIMUM', cleaned, (0.,0.,0.))
    if detail and strength < 1.:
        reference = restore_detail(tree, scene, raw, original, low_size, high_size)
    else:
        reference = rendered
    combined = v('ADD', reference, v('SCALE',v('SUBTRACT',cleaned,reference),strength))
    channels = g.split(combined)
    return g.color(channels['X'], channels['Y'], channels['Z'], g.rgb(rendered)['Alpha'])


def raw_render(scene, path):
    settings = scene.render.image_settings
    saved = (scene.render.filepath, scene.render.use_compositing, settings.file_format,
             settings.color_mode, settings.color_depth)
    try:
        scene.render.use_compositing = False
        settings.file_format = 'OPEN_EXR'
        settings.color_mode = 'RGBA'
        settings.color_depth = '32'
        scene.render.filepath = str(path)
        result = bpy.ops.render.render(write_still=True)
        if 'FINISHED' not in result or not path.is_file():
            raise RuntimeError('Cycles önizlemesi tamamlanamadı.')
    finally:
        (scene.render.filepath, scene.render.use_compositing, settings.file_format,
         settings.color_mode, settings.color_depth) = saved
