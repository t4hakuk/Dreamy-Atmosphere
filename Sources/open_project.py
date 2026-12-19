"""Register the bundled controls for this Blender process only."""
from pathlib import Path
import sys

import bpy

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import dreamy_controls_v2
import optics_editor
import live_transfer

if not hasattr(bpy.types.Scene, 'dreamy_v2'):
    dreamy_controls_v2.register()
scene = bpy.context.scene
if scene.get('dreamy_transfer_sibling'):
    try:
        optics_editor.set_detail(scene, int(scene.get('dreamy_editor_detail', optics_editor.DEFAULT_DETAIL)))
    except Exception as error:
        print('Dreamy optics preview:', error, flush=True)
dreamy_controls_v2.on_load()
if '--dreamy-recipe' in sys.argv:
    bundle = Path(sys.argv[sys.argv.index('--dreamy-recipe') + 1])
    try:
        applied = live_transfer.consume_launch(scene, bundle)
        scene.dreamy_optics_preview.source = 'PHOTO'
        scene[dreamy_controls_v2.COMPARE] = 'AFTER'
        dreamy_controls_v2._live_transfer_message[scene.name] = (applied, 'CHECKMARK')
        dreamy_controls_v2.request_bloom(scene)
    except Exception as error:
        dreamy_controls_v2._live_transfer_message[scene.name] = (str(error), 'ERROR')
        print('Dreamy transfer:', error, flush=True)



# A newly registered panel's category appears only after the first redraw.
attempts = 0
framed_compositors = set()


def set_startup_view():
    global attempts
    attempts += 1
    for window in bpy.context.window_manager.windows:
        if not dreamy_controls_v2.valid(window.scene):
            if window.scene.compositing_node_group:
                workspace = bpy.data.workspaces.get('Compositing')
                if workspace and window.workspace != workspace:
                    window.workspace = workspace
                    return .2 if attempts < 40 else None
                waiting_for_viewer = False
                for area in window.screen.areas:
                    if area.type == 'IMAGE_EDITOR' and window.scene.get('dreamy_transfer_sibling'):
                        viewer = bpy.data.images.get('Viewer Node')
                        if not viewer or min(viewer.size) == 0:
                            waiting_for_viewer = True
                        elif area.spaces.active.image != viewer:
                            area.spaces.active.image = viewer
                            dreamy_controls_v2.fit_image(window, area)
                    if area.type != 'NODE_EDITOR' or area.spaces.active.tree_type != 'CompositorNodeTree':
                        continue
                    area.spaces.active.show_region_ui = True
                    if window.scene.get('dreamy_transfer_sibling'):
                        area.spaces.active.show_backdrop = False
                    region = next((r for r in area.regions if r.type == 'WINDOW'), None)
                    key = area.as_pointer()
                    if region and key not in framed_compositors:
                        with bpy.context.temp_override(window=window, area=area, region=region):
                            if bpy.ops.node.view_all.poll():
                                bpy.ops.node.view_all()
                                framed_compositors.add(key)
                    sidebar = next((region for region in area.regions if region.type == 'UI'), None)
                    if sidebar:
                        try:
                            sidebar.active_panel_category = 'Dreamy'
                        except (TypeError, ValueError, RuntimeError):
                            if attempts < 10:
                                return .2
                if waiting_for_viewer and attempts < 40:
                    return .2
            continue
        for area in window.screen.areas:
            if area.type != 'IMAGE_EDITOR':
                continue
            try:
                dreamy_controls_v2.activate_panel(window, area)
                dreamy_controls_v2.fit_image(window, area)
            except (TypeError, ValueError, RuntimeError):
                if attempts < 10:
                    return .2
    return None


bpy.app.timers.register(set_startup_view, first_interval=.25)
