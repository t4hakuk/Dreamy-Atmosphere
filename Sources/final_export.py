"""Run the full-resolution Cycles export independently of the Blender UI."""
from dataclasses import dataclass
import os
import platform
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import uuid

import bpy

if __name__ == '__main__':
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import chromatic
import preview_cache as cache


@dataclass
class Export:
    process: subprocess.Popen
    snapshot_dir: Path
    staged: Path
    target: Path
    project: str
    log: Path
    log_offset: int
    started_at: float
    progress: str = 'Blender hazırlanıyor'
    cancelled: bool = False
    device: str = 'CPU'
    arguments: tuple = ()
    last_activity: float = 0.0
    fallback: str = ''


job = None
status = {}
EXTENSIONS = {'PNG': ('.png',), 'JPEG': ('.jpg', '.jpeg')}


def with_format(target, file_format):
    extensions = EXTENSIONS[file_format]
    return target if target.suffix.lower() in extensions else target.with_suffix(extensions[0])


def format_for(path):
    return 'JPEG' if path.suffix.lower() in EXTENSIONS['JPEG'] else 'PNG'



def default_target(folder, file_format='PNG'):
    tag = time.strftime('%Y%m%d-%H%M%S') + '-' + uuid.uuid4().hex[:6]
    return folder / f'Dreamy-Final-{tag}{EXTENSIONS[file_format][0]}'


def output_paths(folder, target=None):
    target = target if target is not None else default_target(folder)
    if not target.parent.is_dir():
        raise ValueError('Seçilen kayıt klasörü bulunamadı.')
    if target.is_dir():
        raise ValueError('Fotoğraf için bir dosya adı seç.')
    extension = EXTENSIONS[format_for(target)][0]
    staged = target.parent / f'.dreamy-export-{uuid.uuid4().hex}{extension}'
    return staged, target


def choose_device(requested):
    if requested == 'AUTO':
        return 'GPU' if sys.platform == 'darwin' and platform.machine() == 'arm64' else 'CPU'
    return requested


def render_to(path, percentage=100, samples=8, jpeg_quality=95, device='CPU',
              mode='FULL', work_directory=None):
    # Render illumination separately from full-resolution optical effects. A
    # completed linear pass can be reused if the GPU compositor needs retrying.
    import dreamy_controls_v2 as panel

    scene = bpy.context.scene
    device = choose_device(device)
    previous = (scene.render.resolution_percentage, scene.cycles.samples, scene.cycles.device,
                scene.cycles.use_adaptive_sampling, scene.cycles.adaptive_min_samples,
                scene.render.compositor_device)
    own_directory = work_directory is None
    folder = Path(tempfile.mkdtemp(prefix='dreamy-final-pass-')) if own_directory else Path(work_directory)
    try:
        original = panel.find_original(scene)
        detail = (mode == 'DETAIL' and percentage > 1 and original is not None
                  and chromatic.camera_aligned(scene)
                  and tuple(original.size) == (scene.render.resolution_x, scene.render.resolution_y))
        if mode == 'DETAIL' and not detail:
            print('Dreamy: hizalı fotoğraf yok, tam 3B render kullanılıyor.', flush=True)
        size = (max(1, scene.render.resolution_x * percentage // 100),
                max(1, scene.render.resolution_y * percentage // 100))
        scene.render.resolution_percentage = max(1, (percentage + 1) // 2) if detail else percentage
        scene.cycles.samples = samples
        scene.cycles.use_adaptive_sampling = True
        scene.cycles.adaptive_min_samples = min(16, samples)
        scene.cycles.device = device
        raw_path = folder / 'Linear-complete.exr'
        if not raw_path.is_file():
            if device == 'GPU':
                print('Metal:', panel.select_metal(bpy.context), flush=True)
            print(f'DREAMY: Cycles {device}, %{scene.render.resolution_percentage} 3B çözünürlük, '
                  f'{samples} örnek, çıktı {size[0]} × {size[1]}', flush=True)
            pending = folder / 'Linear-working.exr'
            cache.raw_render(scene, pending)
            pending.replace(raw_path)
        else:
            print('DREAMY: Hazır doğrusal ışık verisi yeniden kullanılıyor.', flush=True)
        raw = bpy.data.images.load(str(raw_path), check_existing=False)
        if not cache.DREAMYV2_RENDER_cache.is_registered:
            bpy.utils.register_class(cache.DREAMYV2_RENDER_cache)
        scene.render.compositor_device = 'GPU' if device == 'GPU' else 'CPU'
        print('DREAMY: Compositing tam çıktı çözünürlüğünde', flush=True)
        completed = folder / ('Completed' + path.suffix)
        try:
            cache.refresh(scene, raw, output_path=completed, jpeg_quality=jpeg_quality,
                          detail_original=original if detail else None, target_size=size,
                          **cache.cleaning_options(scene))
        finally:
            bpy.data.images.remove(raw)
        shutil.copyfile(completed, path)
        print('DREAMY: Saved:', path, flush=True)
    finally:
        (scene.render.resolution_percentage, scene.cycles.samples, scene.cycles.device,
         scene.cycles.use_adaptive_sampling, scene.cycles.adaptive_min_samples,
         scene.render.compositor_device) = previous
        if own_directory:
            shutil.rmtree(folder, ignore_errors=True)


def spawn(snapshot_dir, log_path, arguments, device):
    snapshot = snapshot_dir / 'Render.blend'
    threads = max(1, (os.cpu_count() or 2) - 2)
    args = [bpy.app.binary_path, '--background', '--factory-startup', '--disable-autoexec',
            '--log', 'render', '--log-level', 'info', str(snapshot), '--threads', str(threads),
            '--python-exit-code', '12', '--python', __file__, '--',
            *arguments, device, str(snapshot_dir)]
    with log_path.open('ab', buffering=0) as log:
        offset = log.tell()
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', PYTHONUNBUFFERED='1')
        process = subprocess.Popen(args, stdout=log, stderr=subprocess.STDOUT, env=env)
    return process, offset


def start(workspace, target=None, percentage=100, samples=8, jpeg_quality=95,
          device='CPU', mode='FULL'):
    global job
    staged, target = output_paths(workspace, target)
    snapshot_dir = Path(tempfile.mkdtemp(prefix='dreamy-render-'))
    snapshot = snapshot_dir / 'Render.blend'
    project = bpy.data.filepath
    try:
        result = bpy.ops.wm.save_as_mainfile(filepath=str(snapshot), copy=True, relative_remap=False)
        if 'FINISHED' not in result or not snapshot.is_file():
            raise RuntimeError('Geçici render kopyası oluşturulamadı.')
        device = choose_device(device)
        log_path = workspace / 'FinalRender.log'
        arguments = (str(percentage), str(samples), str(jpeg_quality), str(staged), mode)
        process, offset = spawn(snapshot_dir, log_path, arguments, device)
        started = time.monotonic()
        job = Export(process, snapshot_dir, staged, target, project, log_path, offset, started,
                     device=device, arguments=arguments, last_activity=started)
        status.pop(project, None)
        bpy.app.timers.register(poll, first_interval=.25, persistent=True)
    except (OSError, RuntimeError, ValueError):
        shutil.rmtree(snapshot_dir, ignore_errors=True)
        raise


def cancel():
    if job and job.process.poll() is None:
        job.cancelled = True
        job.process.kill()

def redraw():
    manager = bpy.context.window_manager
    if manager:
        for window in manager.windows:
            for area in window.screen.areas:
                area.tag_redraw()


def read_progress(export):
    with export.log.open('rb') as log:
        log.seek(export.log_offset)
        for line in log:
            if not line.endswith(b'\n'):
                break
            export.log_offset += len(line)
            export.last_activity = time.monotonic()
            message = line.decode('utf-8', errors='replace')
            if 'Compositing' in message or 'Executing compositor' in message:
                export.progress = 'Işık efektleri birleştiriliyor'
            elif 'Saved:' in message:
                export.progress = 'Fotoğraf yazılıyor'
            elif match := re.search(r'Sample (\d+/\d+)', message):
                remaining = re.search(r'Remaining: ([\d:.]+)', message)
                tiles = re.search(r'Rendered (\d+/\d+) Tiles', message)
                export.progress = 'Örnek ' + match[1]
                if tiles:
                    export.progress = 'Parça ' + tiles[1] + ' · ' + export.progress
                if remaining:
                    export.progress += ' · Kalan ~' + remaining[1]
            elif 'Loading denoising kernels' in message:
                export.progress = 'Gürültü giderici hazırlanıyor'
            elif 'Synchronizing object' in message or 'Updating Images' in message:
                export.progress = 'Sahne ve dokular hazırlanıyor'


def poll():
    global job
    if job is None:
        return None
    code = job.process.poll()
    if code is None:
        try:
            read_progress(job)
        except OSError:
            pass
        if job.device == 'GPU' and time.monotonic() - job.last_activity > 180:
            job.fallback = 'Metal 180 sn boyunca ilerleme bildirmedi'
            job.process.kill()
        redraw()
        return .25
    if not job.cancelled and job.device == 'GPU' and (code != 0 or not job.staged.is_file()):
        job.fallback = job.fallback or f'Metal işlemi başarısız (kod {code})'
        job.device = 'CPU'
        job.progress = 'CPU ile yeniden deneniyor'
        job.staged.unlink(missing_ok=True)
        try:
            job.process, job.log_offset = spawn(job.snapshot_dir, job.log, job.arguments, 'CPU')
            job.last_activity = time.monotonic()
            redraw()
            return .25
        except OSError:
            pass
    try:
        if job.cancelled:
            status[job.project] = ('INFO', 'Dışa aktarım iptal edildi.')
        elif code == 0 and job.staged.is_file():
            job.staged.replace(job.target)
            status[job.project] = ('CHECKMARK', f'Kaydedildi ({job.device}): ' + job.target.name)
        else:
            status[job.project] = ('ERROR', 'Fotoğraf dışa aktarılamadı. FinalRender.log dosyasına bak.')
    except OSError:
        status[job.project] = ('ERROR', 'Fotoğraf seçilen klasöre yazılamadı.')
    finally:
        job.staged.unlink(missing_ok=True)
        shutil.rmtree(job.snapshot_dir, ignore_errors=True)
        job = None
        redraw()
    return None


if __name__ == '__main__':
    arguments = sys.argv[sys.argv.index('--') + 1:]
    percentage, samples, jpeg_quality, path = arguments[:4]
    if len(arguments) == 4:
        render_to(Path(path), int(percentage), int(samples), int(jpeg_quality))
    else:
        mode, device, folder = arguments[4:]
        render_to(Path(path), int(percentage), int(samples), int(jpeg_quality), device, mode, folder)
