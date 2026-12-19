"""Run Metal previews in an isolated Blender process with a bounded CPU fallback."""
from dataclasses import dataclass
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile
import time

import bpy

if __name__ == '__main__':
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import preview_cache as cache


@dataclass
class PreviewJob:
    folder: Path
    project: str
    scene_name: str
    fingerprint: str
    process: subprocess.Popen
    started: float
    device: str
    cancelled: bool = False
    fallback_reason: str = ''
    last_activity: float = 0.0
    log_size: int = 0


job = None
status = {}
TIMEOUT = 90


def launch(folder, device):
    snapshot = folder / 'Render.blend'
    args = [bpy.app.binary_path, '--background', '--factory-startup', '--disable-autoexec',
            '--log', 'render', '--log-level', 'info', str(snapshot), '--threads', str(max(1, (os.cpu_count() or 2) - 2)),
            '--python-exit-code', '12', '--python', __file__, '--',
            str(folder / 'Raw.exr'), device]
    with (folder / 'Render.log').open('ab', buffering=0) as log:
        return subprocess.Popen(args, stdout=log, stderr=subprocess.STDOUT,
                                env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1',
                                         PYTHONUNBUFFERED='1'))


def start(scene, fingerprint, device='GPU'):
    global job
    if job:
        raise RuntimeError('3B önizleme zaten hazırlanıyor.')
    if not bpy.data.filepath:
        raise ValueError('Önce Dreamy projesini aç.')
    folder = Path(tempfile.mkdtemp(prefix='dreamy-metal-preview-'))
    try:
        snapshot = folder / 'Render.blend'
        result = bpy.ops.wm.save_as_mainfile(filepath=str(snapshot), copy=True, relative_remap=False)
        if 'FINISHED' not in result:
            raise RuntimeError('Geçici sahne hazırlanamadı.')
        process = launch(folder, device)
        job = PreviewJob(folder, bpy.data.filepath, scene.name, fingerprint, process,
                         time.monotonic(), device, last_activity=time.monotonic())
        status.pop(bpy.data.filepath, None)
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise


def cancel():
    if job:
        job.cancelled = True
        if job.process.poll() is None:
            job.process.kill()


def finish():
    global job
    if job:
        shutil.rmtree(job.folder, ignore_errors=True)
        job = None


def poll():
    """Return (completed job, error); GPU timeout/failure automatically retries on CPU."""
    if not job:
        return None, None
    code = job.process.poll()
    if code is None:
        log_size = (job.folder / 'Render.log').stat().st_size
        if log_size != job.log_size:
            job.log_size = log_size
            job.last_activity = time.monotonic()
    if not job.cancelled and job.device == 'GPU' and code is None and time.monotonic() - job.last_activity >= TIMEOUT:
        job.fallback_reason = 'Metal 90 saniye boyunca ilerleme bildirmedi'
        job.process.kill()
        return None, None
    if code is None:
        return None, None
    if job.cancelled:
        return job, '3B önizleme iptal edildi.'
    output = job.folder / 'Raw.exr'
    if code == 0 and output.is_file():
        return job, None
    if job.device == 'GPU':
        job.fallback_reason = job.fallback_reason or f'Metal render başarısız (kod {code})'
        output.unlink(missing_ok=True)
        job.device = 'CPU'
        job.started = time.monotonic()
        job.last_activity = job.started
        try:
            job.process = launch(job.folder, 'CPU')
        except OSError as error:
            return job, str(error)
        return None, None
    return job, f'CPU önizlemesi başarısız (kod {code}).'


def render(output, device):
    import dreamy_controls_v2 as panel
    scene = bpy.context.scene
    if device == 'GPU':
        print('Metal:', panel.select_metal(bpy.context), flush=True)
    scene.cycles.device = device
    scene.cycles.adaptive_min_samples = min(scene.cycles.samples, 4)
    print(f'Dreamy {device}: {scene.render.resolution_percentage}% / {scene.cycles.samples} samples', flush=True)
    cache.raw_render(scene, output)
    print('Dreamy preview complete:', device, flush=True)


if __name__ == '__main__':
    output, device = sys.argv[sys.argv.index('--') + 1:]
    render(Path(output), device)
