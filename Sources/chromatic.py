"""Scene-linear photographic dispersion for the Dreamy compositor."""
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import zlib

import bpy

LABEL = 'Dreamy · Organic Chromatic Aberration'
DEPTH = 'Dreamy · Relative camera depth'
PROFILES = {
    'SUBTLE': ('Subtle Cinema', {}),
    'VINTAGE': ('Vintage Anamorphic', {'strength': .59, 'lateral': .46, 'longitudinal': .28,
                                      'softness': .48, 'axis_x': 1.6, 'axis_y': .62}),
    'DREAMY': ('Dreamy Optics', {'lateral': .25, 'longitudinal': .69, 'softness': .64,
                                'focus': .45, 'saturation': .73}),
    'CLASSIC': ('Classic Lens', {'lateral': .59, 'longitudinal': .10, 'falloff': 1.75,
                                'axis_x': 1., 'axis_y': 1.}),
    'EXPRESSIVE': ('Expressive Cinema', {'strength': .78, 'lateral': .65, 'longitudinal': .67,
                                         'softness': .44, 'falloff': .85, 'axis_x': 1.35,
                                         'axis_y': .85, 'saturation': .88, 'width': .42}),
}
# Label, default, minimum, maximum. Max Width is a percent of the longest side.
FIELDS = {
    'strength': ('Genel yoğunluk', .48, 0., 1.5),
    'lateral': ('Yanal aberasyon', .38, 0., 1.),
    'longitudinal': ('Boylamsal aberasyon', .39, 0., 1.),
    'softness': ('Optik yumuşaklık', .32, 0., 1.),
    'focus': ('Odak düzlemi', .45, 0., 1.),
    'red': ('Kırmızı ayrışması', .80, -1., 1.),
    'blue': ('Mavi ayrışması', .94, -1., 1.),
    'falloff': ('Radyal artış eğrisi', 1.35, .35, 4.),
    'center_x': ('Optik merkez X', .50, 0., 1.),
    'center_y': ('Optik merkez Y', .50, 0., 1.),
    'axis_x': ('Yatay ayrışma oranı', 1., .1, 2.),
    'axis_y': ('Dikey ayrışma oranı', 1., .1, 2.),
    'saturation': ('Saçak doygunluğu', .76, 0., 1.),
    'width': ('En geniş saçak (%)', .20, 0., .8),
    'edge': ('Kenar duyarlılığı', .20, 0., 1.),
    'mix': ('Efekt karışımı', 1., 0., 1.),
}


PROBE_VALUES = {'strength': FIELDS['strength'][3], 'lateral': 1.,
                'width': FIELDS['width'][3], 'mix': 1., 'saturation': 1.}


class Graph:
    """Wire native compositor operations using named sockets where available."""

    def __init__(self, tree):
        self.tree = tree
        self.index = 0

    def node(self, kind, label='', **inputs):
        node = self.tree.nodes.new(kind)
        node.label = label
        node.location = (220 * (self.index // 7), -148 * (self.index % 7))
        self.index += 1
        for key, value in inputs.items():
            self.set(node.inputs[key.replace('_', ' ')], value)
        return node

    def set(self, input_socket, value):
        if isinstance(value, bpy.types.NodeSocket):
            self.tree.links.new(value, input_socket)
        else:
            input_socket.default_value = value

    def math(self, op, a, b=0., label=''):
        node = self.node('ShaderNodeMath', label)
        node.operation = op
        self.set(node.inputs[0], a)
        if node.inputs[1].enabled:
            self.set(node.inputs[1], b)
        return node.outputs[0]

    def vector(self, op, a, b=None, label=''):
        node = self.node('ShaderNodeVectorMath', label)
        node.operation = op
        self.set(node.inputs[0], a)
        if b is not None:
            self.set(node.inputs['Scale'] if op == 'SCALE' else node.inputs[1], b)
        return next(socket for socket in node.outputs if socket.enabled)

    def xyz(self, x=0., y=0., z=0.):
        return self.node('ShaderNodeCombineXYZ', X=x, Y=y, Z=z).outputs[0]

    def split(self, vector):
        return self.node('ShaderNodeSeparateXYZ', Vector=vector).outputs

    def rgb(self, image):
        return self.node('CompositorNodeSeparateColor', Image=image).outputs

    def color(self, r, g, b, a=1.):
        return self.node('CompositorNodeCombineColor', Red=r, Green=g, Blue=b, Alpha=a).outputs[0]

    def switch(self, condition, off, on, label):
        return self.node('CompositorNodeSwitch', label, Switch=condition, Off=off, On=on).outputs[0]

    def blur(self, image, radius, label):
        # Linked pixel-size vector supports spatially varying Gaussian radius.
        return self.node('CompositorNodeBlur', label, Image=image,
                         Size=self.xyz(radius, radius)).outputs[0]


def lateral(g, image, controls, normalizer, width):
    m, v = g.math, g.vector
    uv = g.node('CompositorNodeImageCoordinates', Image=image).outputs['Normalized']
    center = g.xyz(controls['center_x'], controls['center_y'])
    delta = v('MULTIPLY', v('SUBTRACT', uv, center), normalizer)
    radius = m('MINIMUM', m('MULTIPLY', v('LENGTH', delta), 2.), 1.)
    falloff_power = m('ADD', controls['falloff'], m('MULTIPLY', controls['softness'], .45))
    falloff = m('POWER', radius, falloff_power)
    direction = v('MULTIPLY', v('NORMALIZE', delta),
                  g.xyz(controls['axis_x'], controls['axis_y']))
    direction = v('SCALE', direction, m('DIVIDE', 1., m('MAXIMUM', 1., v('LENGTH', direction))))
    # A unit in metric space spans the longest image side. Convert back to UV space.
    combined = m('ADD', m('ABSOLUTE', controls['red']), m('ABSOLUTE', controls['blue']))
    budget = m('DIVIDE', width, m('MAXIMUM', 1., combined))
    shift = v('DIVIDE', v('SCALE', direction, m('MULTIPLY', falloff, budget)), normalizer)
    shift = v('SCALE', shift, controls['lateral'])

    def sample(strength, sign, channel):
        displaced = v('ADD', uv, v('SCALE', shift, m('MULTIPLY', sign, strength)))
        xy = g.split(displaced)
        coords = g.xyz(xy['X'], xy['Y'], 1.)
        mapped = g.node('CompositorNodeMapUV', channel + ' wavelength',
                        Image=image, UV=coords, Interpolation='Bilinear',
                        Extension_X='Extend', Extension_Y='Extend').outputs[0]
        return g.rgb(mapped)[channel]

    original = g.rgb(image)
    return g.color(sample(controls['red'], 1., 'Red'), original['Green'],
                   sample(controls['blue'], -1., 'Blue'), original['Alpha'])


def longitudinal(g, image, depth, controls, radius):
    m = g.math
    # Model disparity is higher for nearby objects. Convert to near=0, far=1.
    distance = m('SUBTRACT', 1., g.rgb(depth)['Red'])
    signed = m('SUBTRACT', distance, controls['focus'])
    signed = m('MULTIPLY', signed, controls['depth_sign'])
    absolute = m('ABSOLUTE', signed)
    # Smooth near-focus transition, with exact zero at the focus plane.
    magnitude = m('MINIMUM', 1., m('MULTIPLY', absolute, 1.65))
    magnitude = m('MULTIPLY', magnitude, magnitude)
    radius = m('MULTIPLY', radius, controls['longitudinal'])
    # A local depth contrast guard attenuates the effect at occlusion boundaries.
    smoothed = g.blur(depth, m('MAXIMUM', 1., radius), 'Depth boundary neighborhood')
    jump = m('ABSOLUTE', m('SUBTRACT', g.rgb(depth)['Red'], g.rgb(smoothed)['Red']))
    guard = m('MAXIMUM', 0., m('SUBTRACT', 1., m('MULTIPLY', jump, 10.)))
    radius = m('MULTIPLY', radius, m('MULTIPLY', magnitude, guard))
    front = m('MINIMUM', 1., m('MAXIMUM', 0., m('MULTIPLY', signed, -12.)))
    # The soft near/far transition also goes to zero at the focus via magnitude.
    back = m('MINIMUM', 1., m('MAXIMUM', 0., m('MULTIPLY', signed, 12.)))
    soft_ratio = m('MULTIPLY', controls['softness'], .22)
    radius = m('DIVIDE', radius, m('ADD', 1., soft_ratio))
    base = m('MULTIPLY', radius, soft_ratio)
    magenta = m('ADD', base, m('MULTIPLY', radius, front))
    green = m('ADD', base, m('MULTIPLY', radius, back))
    # Native small kernels can round down. Below a pixel, blend in a bounded
    # kernel by variance so the effect converges smoothly to zero at focus.
    minimum = 1.35
    original = g.rgb(image)
    rb = g.rgb(g.blur(image, m('MAXIMUM', minimum, magenta), 'Red and blue focus radius'))
    g_blur = g.rgb(g.blur(image, m('MAXIMUM', minimum, green), 'Green focus radius'))

    def contribution(channel, blurred, radius):
        ratio = m('MINIMUM', 1., m('DIVIDE', radius, minimum))
        weight = m('MULTIPLY', ratio, ratio)
        base = original[channel]
        return m('ADD', base, m('MULTIPLY', weight, m('SUBTRACT', blurred[channel], base)))

    return g.color(contribution('Red', rb, magenta), contribution('Green', g_blur, green),
                   contribution('Blue', rb, magenta), original['Alpha'])


def create_group():
    tree = bpy.data.node_groups.new(LABEL, 'CompositorNodeTree')
    for name, socket in (('Image', 'NodeSocketColor'), ('Depth', 'NodeSocketColor'),
                         ('Lateral active', 'NodeSocketBool'), ('Depth active', 'NodeSocketBool'),
                         ('Depth sign', 'NodeSocketFloat')):
        tree.interface.new_socket(name=name, in_out='INPUT', socket_type=socket)
    for key, (_, value, low, high) in FIELDS.items():
        socket = tree.interface.new_socket(name=key, in_out='INPUT', socket_type='NodeSocketFloat')
        socket.default_value, socket.min_value, socket.max_value = value, low, high
    tree.interface.new_socket(name='Image', in_out='OUTPUT', socket_type='NodeSocketColor')
    g = Graph(tree)
    inp = g.node('NodeGroupInput').outputs
    controls = {key: inp[key] for key in FIELDS}
    controls['depth_sign'] = inp['Depth sign']
    # Convert before sampling to keep the original alpha on semitransparent edges.
    straight = g.node('CompositorNodePremulKey', Image=inp['Image'],
                      Type='To Straight').outputs[0]
    dimensions = g.node('CompositorNodeImageInfo', Image=straight).outputs['Dimensions']
    dim = g.split(dimensions)
    longest = g.math('MAXIMUM', dim['X'], dim['Y'])
    normalizer = g.vector('SCALE', dimensions, g.math('DIVIDE', 1., longest))
    width = g.math('MULTIPLY', g.math('MULTIPLY', controls['width'], .01), controls['strength'])
    radial = lateral(g, straight, controls, normalizer, width)
    shifted = g.switch(inp['Lateral active'], straight, radial, 'Independent lateral bypass')
    radius = g.math('MULTIPLY', g.math('MULTIPLY', longest, width),
                    g.math('ADD', .55, g.math('MULTIPLY', .45, controls['softness'])))
    blurred = longitudinal(g, shifted, inp['Depth'], controls, radius)
    optical = g.switch(inp['Depth active'], shifted, blurred, 'Independent depth bypass')
    # Remove luma from the chromatic delta, preserving diffuse detail and base palette.
    delta = g.vector('SUBTRACT', optical, straight)
    luminance = g.vector('DOT_PRODUCT', delta, (.2126, .7152, .0722))
    chroma = g.vector('SUBTRACT', delta, g.xyz(luminance, luminance, luminance))
    length = g.vector('LENGTH', delta)
    edge_response = g.math('MINIMUM', 1., g.math('MULTIPLY', length, 18.))
    edge_mix = g.math('SUBTRACT', 1., g.math('MULTIPLY', controls['edge'],
                       g.math('SUBTRACT', 1., edge_response)))
    amount = g.math('MULTIPLY', edge_mix, g.math('MULTIPLY', controls['mix'], controls['saturation']))
    result = g.split(g.vector('ADD', straight, g.vector('SCALE', chroma, amount)))
    rgba = g.color(result['X'], result['Y'], result['Z'], g.rgb(straight)['Alpha'])
    premul = g.node('CompositorNodePremulKey', Image=rgba,
                    Type='To Premultiplied').outputs[0]
    g.set(g.node('NodeGroupOutput').inputs['Image'], premul)
    return tree


def output_socket(tree):
    return next((n.inputs.get('Image') for n in tree.nodes
                 if n.type == 'GROUP_OUTPUT' and n.is_active_output), None)


def route(tree, enabled):
    node = tree.nodes.get(LABEL)
    output = output_socket(tree)
    if not node or output is None or not node.inputs['Image'].is_linked:
        return
    original = node.inputs['Image'].links[0].from_socket
    source = node.outputs['Image'] if enabled else original
    if not output.is_linked or output.links[0].from_socket != source:
        tree.links.new(source, output)


def active(tree):
    output = output_socket(tree) if tree else None
    return bool(output and output.is_linked and output.links[0].from_node.name == LABEL)


def camera_aligned(scene):
    camera = scene.camera
    photo = scene.objects.get('PHOTO - 2.5D surface')
    if not camera or not photo or photo.modifiers or camera.type != 'CAMERA' or camera.data.type != 'PERSP':
        return False
    # These are the projection parameters used by geometry.py for the source relief.
    identity = (1., 0., 0., 0., 0., 1., 0., 0., 0., 0., 1., 0., 0., 0., 0., 1.)
    return (not scene.render.use_border
            and abs(scene.render.pixel_aspect_x - scene.render.pixel_aspect_y) < 1e-5
            and abs(camera.data.lens - 50.) < 1e-4 and abs(camera.data.sensor_width - 36.) < 1e-4
            and camera.data.sensor_fit == 'HORIZONTAL'
            and abs(camera.data.shift_x) + abs(camera.data.shift_y) < 1e-5
            and all(abs(a-b) < 1e-5 for ob in (camera, photo)
                    for a, b in zip((v for row in ob.matrix_world for v in row), identity)))


def depth_available(scene):
    tree = scene.compositing_node_group
    depth = tree.nodes.get(DEPTH) if tree else None
    return bool(depth and depth.image and camera_aligned(scene)
                and tuple(depth.image.size) == (scene.render.resolution_x, scene.render.resolution_y))


def png_chunk(kind, data):
    return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))


def load_depth(scene, folder):
    size = (scene.render.resolution_x, scene.render.resolution_y)

    def packed(path):
        image = bpy.data.images.load(str(path), check_existing=False)
        try:
            if tuple(image.size) != size:
                raise ValueError('Derinlik boyutu fotoğraf kadrajıyla eşleşmiyor.')
            image.colorspace_settings.name = 'Non-Color'
            image.pack()
            image.filepath = '//Depth16.png'
            return image
        except (RuntimeError, OSError, ValueError):
            bpy.data.images.remove(image)
            raise

    try:
        path = folder / 'Depth16.png'
        if path.is_file():
            return packed(path)
    except (RuntimeError, OSError, ValueError) as error:
        print('Dreamy relative depth:', error, flush=True)

    raw_path = folder / 'DepthRaw.npy'
    if not raw_path.is_file():
        return None
    # Build a packed image from a legacy raw map without changing the project files.
    import numpy as np
    try:
        raw = np.load(raw_path, mmap_mode='r', allow_pickle=False)
        if raw.shape != size[::-1] or not np.isfinite(raw).all():
            return None
        low, high = float(raw.min()), float(raw.max())
        if high - low <= 1e-8:
            return None
        normalized = np.rint((raw - low) * (65535. / (high - low))).astype('>u2', order='C')
        rows = np.zeros((size[1], size[0] * 2 + 1), dtype=np.uint8)
        rows[:, 1:] = normalized.view(np.uint8)
        header = struct.pack('>IIBBBBB', *size, 16, 0, 0, 0, 0)
        with TemporaryDirectory(prefix='dreamy-depth-') as temp:
            path = Path(temp) / 'Depth16.png'
            path.write_bytes(b'\x89PNG\r\n\x1a\n' + png_chunk(b'IHDR', header)
                             + png_chunk(b'IDAT', zlib.compress(rows, level=3)) + png_chunk(b'IEND', b''))
            return packed(path)
    except (RuntimeError, OSError, ValueError) as error:
        print('Dreamy relative depth:', error, flush=True)
        return None


def attach_depth(scene, tree, optical):
    if tree.nodes.get(DEPTH) or not camera_aligned(scene):
        return
    image = load_depth(scene, Path(bpy.data.filepath).parent)
    if image is None:
        return
    g = Graph(tree)
    image_node = g.node('CompositorNodeImage', DEPTH)
    image_node.name = DEPTH
    image_node.image = image
    image_node.location = (optical.location.x - 420, optical.location.y - 260)
    scaled = g.node('CompositorNodeScale', 'Align depth to render pixels',
                    Image=image_node.outputs['Image'], Type='Render Size',
                    Frame_Type='Stretch', Interpolation='Nearest')
    scaled.location = (optical.location.x - 210, optical.location.y - 260)
    tree.links.new(scaled.outputs['Image'], optical.inputs['Depth'])


def ensure(scene):
    tree = scene.compositing_node_group
    if not tree:
        return None
    existing = tree.nodes.get(LABEL)
    if existing:
        return existing
    out = output_socket(tree)
    if out is None or not out.is_linked:
        return None
    source = out.links[0].from_socket
    group = create_group()
    node = tree.nodes.new('CompositorNodeGroup')
    node.name = LABEL
    node.label = LABEL
    node.node_tree = group
    node.location = (out.node.location.x, out.node.location.y)
    out.node.location.x += 240
    tree.links.new(source, node.inputs['Image'])
    return node


def sync(scene, create=False, probe=False):
    settings = scene.dreamy_aberration
    tree = scene.compositing_node_group
    node = ensure(scene) if create or probe or settings.enabled else tree and tree.nodes.get(LABEL)
    if not node:
        return
    # Existing projects keep their values and node graph. Expand the interface
    # limits before applying new values so older groups accept stronger settings.
    for socket in node.node_tree.interface.items_tree:
        if socket.item_type == 'SOCKET' and socket.in_out == 'INPUT' and socket.name in FIELDS:
            _, _, lower, upper = FIELDS[socket.name]
            if abs(socket.min_value - lower) > 1e-6:
                socket.min_value = lower
            if abs(socket.max_value - upper) > 1e-6:
                socket.max_value = upper
    if (settings.enabled or probe) and settings.longitudinal > 0 and bpy.data.filepath:
        attach_depth(scene, tree, node)
    for key in FIELDS:
        node.inputs[key].default_value = getattr(settings, key)
    node.inputs['Depth sign'].default_value = -1. if settings.reverse else 1.
    node.inputs['Lateral active'].default_value = bool(settings.lateral > 0 and (settings.red or settings.blue))
    node.inputs['Depth active'].default_value = settings.longitudinal > 0 and depth_available(scene)
    active = bool(settings.enabled and settings.strength > 0 and settings.width > 0
                  and settings.mix > 0 and settings.saturation > 0
                  and (node.inputs['Lateral active'].default_value or node.inputs['Depth active'].default_value))
    route(tree, active)
    tree.update_tag()
