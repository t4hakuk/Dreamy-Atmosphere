"""Append an editable still-image compositor recipe into a Dreamy project."""
from pathlib import Path

import bpy
import chromatic

RECIPE = 'Dreamy · Imported optics'
SELECT = 'Dreamy · Optics source'
INPUT = 'Dreamy image'


def linked(socket):
    return socket.links[0].from_socket if socket and socket.is_linked else None


def endpoint(tree):
    viewers = [n for n in tree.nodes if n.type == 'VIEWER' and linked(n.inputs.get('Image'))]
    viewers.sort(key=lambda n: (not getattr(n, 'is_active_output', False), n != tree.nodes.active))
    if viewers:
        return linked(viewers[0].inputs.get('Image'))
    out = chromatic.output_socket(tree)
    return linked(out)


def dependencies(socket):
    seen = set()
    queue = [socket.node]
    while queue:
        node = queue.pop()
        if node in seen:
            continue
        seen.add(node)
        queue.extend(link.from_node for item in node.inputs for link in item.links if link.is_valid)
    return seen


def prepare(tree, source_name=''):
    result = endpoint(tree)
    if not result:
        raise ValueError('Kaynak compositor’da bağlı bir Viewer veya görüntü çıkışı bulunamadı.')
    used = dependencies(result)
    candidates = [n for n in used if n.type in {'IMAGE', 'R_LAYERS'}]
    if source_name:
        candidates = [n for n in candidates if n.name == source_name or n.label == source_name]
    if len(candidates) != 1:
        raise ValueError('Ana görüntü tekil olmalı. Birden fazla görüntü varsa Ana giriş alanına düğüm adını yaz.')
    source = candidates[0]
    primary = source.outputs.get('Image')
    if primary is None or not (primary == result or any(l.to_node in used for l in primary.links)):
        raise ValueError('Ana düğümün Image çıkışı kullanılmalı.')
    if any(l.to_node in used for out in source.outputs if out != primary for l in out.links):
        raise ValueError('Zincir ana görüntünün ek geçişlerine bağlı. Yalnızca Image çıkışı aktarılabilir.')
    visited = set()

    def check_group(group):
        if group in visited:
            return
        visited.add(group)
        if any(n.type in {'OUTPUT_FILE', 'R_LAYERS', 'MOVIECLIP', 'MASK'} for n in group.nodes):
            raise ValueError('İç düğüm grubu sahneye veya dosya çıktısına bağlı.')
        for n in group.nodes:
            if n.type == 'GROUP' and n.node_tree:
                check_group(n.node_tree)

    for n in used:
        if n == source:
            continue
        if n.type in {'R_LAYERS', 'MOVIECLIP', 'MASK'}:
            raise ValueError('Zincir başka bir sahne, video veya maske kaynağına bağlı.')
        if n.type == 'GROUP' and n.node_tree:
            check_group(n.node_tree)
    for n in list(tree.nodes):
        if n not in used:
            tree.nodes.remove(n)
    tree.interface.clear()
    tree.interface.new_socket(name=INPUT, in_out='INPUT', socket_type='NodeSocketColor')
    tree.interface.new_socket(name='Image', in_out='OUTPUT', socket_type='NodeSocketColor')
    incoming = tree.nodes.new('NodeGroupInput')
    incoming.location = source.location
    for link in list(primary.links):
        tree.links.new(incoming.outputs[INPUT], link.to_socket)
    output = tree.nodes.new('NodeGroupOutput')
    output.location = (result.node.location.x + 260, result.node.location.y)
    tree.links.new(incoming.outputs[INPUT] if result == primary else result, output.inputs['Image'])
    tree.nodes.remove(source)
    return tree


def view_values(scene):
    view = scene.view_settings
    return {'view_transform': view.view_transform, 'look': view.look,
            'exposure': view.exposure, 'gamma': view.gamma}


def apply_view(scene, values):
    if not values:
        return
    for name, value in values.items():
        setattr(scene.view_settings, name, value)


def load_recipe(path, tree_name='', source_name=''):
    existing_groups = set(bpy.data.node_groups)
    existing_scenes = set(bpy.data.scenes)
    result = None
    try:
        with bpy.data.libraries.load(str(path), link=False) as (available, selected):
            if tree_name:
                if tree_name not in available.node_groups:
                    raise ValueError('Yazılan compositor grubu dosyada bulunamadı.')
                selected.node_groups = [tree_name]
            else:
                selected.scenes = available.scenes
                selected.node_groups = available.node_groups
        from_scenes = [s.compositing_node_group for s in selected.scenes if s and s.compositing_node_group]
        candidates = list(dict.fromkeys(from_scenes or [t for t in selected.node_groups
                        if t and t.bl_idname == 'CompositorNodeTree']))
        candidates = [t for t in candidates if endpoint(t)]
        if len(candidates) != 1:
            raise ValueError('Tek bir compositor zinciri seçilemedi. Compositor grup adını yaz.')
        result = candidates[0].copy()
        owner = next((s for s in selected.scenes if s and s.compositing_node_group == candidates[0]), None)
        if owner:
            result['dreamy_imported_view'] = view_values(owner)
        prepare(result, source_name)
        result.name = f'Dreamy optik · {Path(path).stem}'
        return result
    except Exception:
        if result:
            bpy.data.node_groups.remove(result)
        raise
    finally:
        for scene in set(bpy.data.scenes) - existing_scenes:
            bpy.data.scenes.remove(scene)
        for group in set(bpy.data.node_groups) - existing_groups:
            if group != result and group.users == 0:
                bpy.data.node_groups.remove(group)


def install(scene, recipe, import_view=True):
    tree = scene.compositing_node_group
    optic = chromatic.ensure(scene)
    if not optic:
        raise ValueError('Dreamy compositor çıkışı bulunamadı.')
    render = [n for n in tree.nodes if n.type == 'R_LAYERS']
    if len(render) != 1:
        raise ValueError('Dreamy sahnesinde tek bir Render Layers kaynağı olmalı.')
    selector = tree.nodes.get(SELECT)
    if selector is None:
        baseline = linked(optic.inputs['Image'])
        selector = tree.nodes.new('CompositorNodeSwitch')
        selector.name = SELECT
        selector.label = 'Optik zinciri seç'
        selector.location = (optic.location.x - 215, optic.location.y - 300)
        tree.links.new(baseline, selector.inputs['Off'])
        tree.links.new(selector.outputs['Image'], optic.inputs['Image'])
    group = tree.nodes.get(RECIPE)
    if group is None:
        group = tree.nodes.new('CompositorNodeGroup')
        group.name = RECIPE
        group.location = (selector.location.x - 245, selector.location.y - 160)
    previous = group.node_tree
    group.node_tree = recipe
    group.label = recipe.name
    tree.links.new(render[0].outputs['Image'], group.inputs[INPUT])
    tree.links.new(group.outputs['Image'], selector.inputs['On'])
    if 'dreamy_baseline_view' not in scene:
        scene['dreamy_baseline_view'] = view_values(scene)
    selector['dreamy_apply_view'] = import_view
    select(scene, True)
    if previous and previous != recipe and previous.users == 0:
        bpy.data.node_groups.remove(previous)
    chromatic.sync(scene)



def select(scene, imported):
    tree = scene.compositing_node_group
    selector = tree.nodes.get(SELECT)
    group = tree.nodes.get(RECIPE)
    if selector is None or group is None:
        return
    selector.inputs['Switch'].default_value = imported
    if selector.get('dreamy_apply_view', False):
        recipe_view = group.node_tree.get('dreamy_imported_view')
        apply_view(scene, recipe_view if imported else scene.get('dreamy_baseline_view'))
    tree.update_tag()
