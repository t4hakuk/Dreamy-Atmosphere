"""Transfer a still-image optics recipe between open local Blender sessions."""
import json
import os
from pathlib import Path
import stat
import subprocess
import time
from uuid import uuid4

import bpy

import compositor_transfer as transfer

SESSION = uuid4().hex
ROOT = Path('/tmp') / f'dreamy-optics-{os.getuid()}'
LEASE_SECONDS = 20
PROTOCOL = 2


def session_root():
    ROOT.mkdir(mode=0o700, exist_ok=True)
    info = ROOT.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise OSError('Yerel Dreamy aktarım klasörüne güvenli erişim sağlanamadı.')
    return ROOT


def session_dir():
    path = session_root() / SESSION
    path.mkdir(mode=0o700, exist_ok=True)
    return path


def write_json(path, data):
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(data), encoding='utf-8')
    temp.replace(path)


def announce(scene):
    project = Path(bpy.data.filepath)
    identity = str(project.resolve()) if bpy.data.filepath else ''
    path = session_dir()
    write_json(path / 'target.json', {'project': identity, 'scene': scene.name,
                                      'label': project.parent.name if identity else scene.name,
                                      'time': time.time(), 'protocol': PROTOCOL, 'pid': os.getpid()})
    return identity


def unannounce():
    (ROOT / SESSION / 'target.json').unlink(missing_ok=True)


def targets(scene=None):
    results = []
    for folder in session_root().iterdir():
        if folder.name == SESSION or not folder.is_dir() or folder.is_symlink():
            continue
        try:
            target = json.loads((folder / 'target.json').read_text(encoding='utf-8'))
            if target.get('protocol') == PROTOCOL and time.time() - target['time'] < LEASE_SECONDS:
                os.kill(target['pid'], 0)
                results.append((folder.name, target))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    results.sort(key=lambda item: -item[1]['time'])
    sibling = scene.get('dreamy_transfer_sibling') if scene is not None else None
    if sibling and bpy.data.filepath:
        expected = str(Path(bpy.data.filepath).with_name(sibling).resolve())
        return [item for item in results if item[1]['project'] == expected][:1]
    return results


def paired_project(scene):
    sibling = scene.get('dreamy_transfer_sibling')
    if sibling == 'Dreamy.blend' and bpy.data.filepath:
        path = Path(bpy.data.filepath).with_name(sibling).resolve()
        if path.is_file():
            return path
    return None


def write_recipe(scene, destination):
    source = scene.compositing_node_group
    if not source:
        raise ValueError('Kaynak sahnenin compositor zinciri yok.')
    pending = destination.with_suffix('.partial.blend')
    recipe = source.copy()
    try:
        transfer.prepare(recipe)
        recipe['dreamy_imported_view'] = transfer.view_values(scene)
        recipe.name = f'Dreamy optik · {Path(bpy.data.filepath).stem or scene.name}'
        bpy.data.libraries.write(str(pending), {recipe}, path_remap='ABSOLUTE')
        pending.replace(destination)
        return recipe.name
    finally:
        pending.unlink(missing_ok=True)
        bpy.data.node_groups.remove(recipe)


def send(scene, target_id, *, track=False):
    target = next((entry for key, entry in targets(scene) if key == target_id), None)
    if target is None:
        raise ValueError('Dreamy hedefi artık açık değil.')
    destination = session_root() / target_id
    ticket = uuid4().hex
    bundle = destination / f'{ticket}.blend'
    try:
        recipe = write_recipe(scene, bundle)
        write_json(destination / f'{ticket}.json',
                   {'project': target['project'], 'scene': target['scene'], 'recipe': recipe, 'track': track})
    except Exception:
        bundle.unlink(missing_ok=True)
        raise
    return bundle if track else target['label']


def launch_paired(scene):
    project = paired_project(scene)
    if project is None:
        raise ValueError('Aynı klasörde Dreamy.blend bulunamadı.')
    directory = session_dir()
    bundle = directory / f'launch-{uuid4().hex}.blend'
    try:
        write_recipe(scene, bundle)
        script = Path(__file__).resolve().with_name('open_project.py')
        subprocess.run(['/usr/bin/open', '-n', '-a', '/Applications/Blender.app', '--args',
                        '--factory-startup', '--disable-autoexec', str(project),
                        '--python', str(script), '--', '--dreamy-recipe', str(bundle)],
                       check=True, timeout=10, capture_output=True)
    except Exception:
        bundle.unlink(missing_ok=True)
        raise
    return bundle


def consume_launch(scene, bundle):
    # The explicit launch argument belongs to this project and this process.
    try:
        with bpy.data.libraries.load(str(bundle), link=False) as (available, selected):
            names = [name for name in available.node_groups if name.startswith('Dreamy optik · ')]
            if len(names) != 1:
                raise ValueError('Aktarım içindeki optik grup bulunamadı.')
            selected.node_groups = names
        recipe = selected.node_groups[0]
        transfer.install(scene, recipe)
        write_json(bundle.with_suffix('.result.json'), {'ok': True})
        return recipe.name
    except Exception as error:
        write_json(bundle.with_suffix('.result.json'), {'ok': False, 'error': str(error)})
        raise
    finally:
        bundle.unlink(missing_ok=True)


def receive(scene):
    project = announce(scene)
    directory = session_dir()
    applied = None
    error = None
    for ticket in sorted(directory.glob('*.json'), key=lambda path: path.stat().st_mtime_ns):
        if ticket.name == 'target.json' or ticket.name.endswith('.result.json'):
            continue
        bundle = ticket.with_suffix('.blend')
        recipe = None
        description = {}
        ticket_error = None
        try:
            description = json.loads(ticket.read_text(encoding='utf-8'))
            if (description['project'], description['scene']) != (project, scene.name):
                raise ValueError('Aktarım sırasında Dreamy hedefindeki proje değişti.')
            with bpy.data.libraries.load(str(bundle), link=False) as (available, selected):
                name = description['recipe']
                if name not in available.node_groups:
                    raise ValueError('Aktarım içindeki optik grup bulunamadı.')
                selected.node_groups = [name]
            recipe = selected.node_groups[0]
            if not recipe or recipe.bl_idname != 'CompositorNodeTree':
                raise ValueError('Aktarılan dosya geçerli bir optik grup içermiyor.')
            transfer.install(scene, recipe)
            applied = recipe.name
        except (OSError, RuntimeError, ValueError, TypeError, KeyError) as failure:
            error = ticket_error = str(failure)
            if recipe and recipe.users == 0:
                bpy.data.node_groups.remove(recipe)
        finally:
            if description.get('track'):
                write_json(bundle.with_suffix('.result.json'), {'ok': ticket_error is None, 'error': ticket_error})
            ticket.unlink(missing_ok=True)
            bundle.unlink(missing_ok=True)
    return applied, error
