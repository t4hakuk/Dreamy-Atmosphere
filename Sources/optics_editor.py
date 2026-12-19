"""Use a bounded-resolution working image in the paired 2D compositor."""
from pathlib import Path
import subprocess
import tempfile

import bpy

DEFAULT_DETAIL = 2560
PREFIX = 'Dreamy · Optik önizleme'


def set_detail(scene, maximum=DEFAULT_DETAIL):
    original = Path(bpy.data.filepath).with_name('Photo.png')
    if not original.is_file():
        raise ValueError('Projenin Photo.png dosyası bulunamadı.')
    tree = scene.compositing_node_group
    nodes = [node for node in tree.nodes if node.type == 'IMAGE' and node.image and
             (Path(node.image.filepath).name == 'Photo.png' or node.image.name.startswith(PREFIX))]
    if len(nodes) != 1:
        raise ValueError('Optik önizleme için tek bir fotoğraf girişi gerekli.')
    node = nodes[0]
    old = node.image
    # The original is always kept in the project; sips creates a local proxy.
    if maximum:
        with tempfile.TemporaryDirectory(prefix='dreamy-optik-') as directory:
            proxy = Path(directory) / 'Photo-preview.png'
            subprocess.run(['/usr/bin/sips', '-Z', str(maximum), str(original),
                            '--out', str(proxy)], check=True, capture_output=True, timeout=30)
            image = bpy.data.images.load(str(proxy), check_existing=False)
            image.name = PREFIX
            image.pack()
    else:
        image = bpy.data.images.load(str(original), check_existing=False)
        image.pack()
    node.image = image
    scene.render.resolution_x, scene.render.resolution_y = image.size
    scene.render.resolution_percentage = 100
    scene['dreamy_editor_detail'] = maximum
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == 'IMAGE_EDITOR' and area.spaces.active.image == old:
                area.spaces.active.image = image
    if old.users == 0:
        bpy.data.images.remove(old)
    return tuple(image.size)
