bl_info = {
    'name': 'Dreamy Atmosphere Controls V2',
    'author': 'PhotoRelighting',
    'version': (2, 4, 3),
    'blender': (5, 2, 0),
    'location': 'Image Editor / 3D View > Sidebar > Dreamy V2',
    'description': 'Independent 3D lighting and native compositor Bloom controls',
    'category': '3D View',
}
import bpy
import json
from pathlib import Path
import time
import uuid
import preview_cache as cache
import final_export
import metal_preview
import chromatic
import compositor_transfer as transfer
import live_transfer
import optics_editor
import subprocess
from bpy.app.handlers import persistent
from bpy_extras.io_utils import ExportHelper
from bpy.props import FloatProperty, FloatVectorProperty, BoolProperty, StringProperty, PointerProperty, IntProperty, EnumProperty

DIRTY = 'dreamy_v2_3d_dirty'
COMPARE = 'dreamy_v2_compare'


def labeled(tree, label):
    return next((n for n in tree.nodes if n.label == label), None) if tree else None


def material_tree(scene, name):
    ob = scene.objects.get(name)
    if ob and ob.type == 'MESH' and ob.data.materials:
        mat = ob.data.materials[0]
        if mat:
            return mat.node_tree
    return None


def photo_tree(scene):
    return material_tree(scene, 'PHOTO - 2.5D surface')


def haze_tree(scene):
    return material_tree(scene, 'ATMOSPHERE - volume scatter')


def comp_tree(scene):
    return getattr(scene, 'compositing_node_group', None)


def valid(scene):
    return bool(labeled(photo_tree(scene), 'EMISSION STRENGTH') and
                labeled(haze_tree(scene), 'HAZE DENSITY') and
                all(labeled(comp_tree(scene), 'Bloom ' + str(i)) for i in range(1, 4)))

# key: (section, node label, input, UI label, reset, minimum, maximum, tooltip)
SPECS = {
    'lower': ('photo', 'EMISSION THRESHOLD - soft mask', 'From Min', 'Parlaklık eşiği', .15, 0., .95, 'Düşük değer daha fazla yüzeyi ışık kaynağı yapar.'),
    'upper': ('photo', 'EMISSION THRESHOLD - soft mask', 'From Max', 'Tam yayılım eşiği', .8, .01, 1., 'Maksimum yayılımın başladığı parlaklık; alt eşikten büyük tutulur.'),
    'power': ('photo', 'EMISSION STRENGTH', 1, 'Işık gücü', 4., 0., 10., 'Yüzeylerden yayılan ışığın şiddeti.'),
    'bounce': ('photo', 'Subtle bounce response', 'Scale', 'Yüzey yansıması', .22, 0., .5, 'Dolaylı aydınlanmanın görünür yüzeye katkısı.'),
    'rough': ('photo', 'Approximate diffuse surface', 'Roughness', 'Dağınık yansıma', .5, 0., 1., 'Yaklaşık difüz yüzey pürüzlülüğü.'),
    'photo_level': ('photo', 'Preserve original photo for camera', 'Strength', 'Fotoğraf parlaklığı', 1., .7, 1.3, 'Kameraya görünen orijinal fotoğrafın parlaklığı.'),
    'density': ('haze', 'HAZE DENSITY', 'Density', 'Pus yoğunluğu', .035, 0., .15, 'Havadaki ışık saçılımı yoğunluğu.'),
    'anisotropy': ('haze', 'HAZE DENSITY', 'Anisotropy', 'Saçılım yönü', 0., -.5, .8, 'Negatif geri, pozitif ileri, sıfır izotropik saçılım.'),
    'haze_color': ('haze', 'HAZE DENSITY', 'Color', 'Pus rengi', (1.,1.,1.,1.), 0., 1., 'Hacimsel saçılım rengi.'),
}
for i, (threshold, strength, size, tint) in enumerate([
    (.05, .22, .5, (.88,.94,1.,1.)),
    (.12, .24, 1., (.90,.96,1.,1.)),
    (.30, .16, .92, (.25,.85,1.,1.)),
], 1):
    for key, socket, title, default, low, high, tip in [
        ('threshold','Threshold','Parlaklık eşiği',threshold,0.,1.,'Düşük eşik orta tonları da parlatır.'),
        ('smooth','Smoothness','Yumuşaklık',.1,0.,.5,'Parlaklık eşiğindeki geçiş.'),
        ('strength','Strength','Yoğunluk',strength,0.,2.,'Parıltı şiddeti.'),
        ('size','Size','Yayılım',size,0.,1.,'Parıltının genişliği.'),
        ('saturation','Saturation','Doygunluk',1.,0.,2.,'Parıltının renk doygunluğu.'),
        ('tint','Tint','Renk',tint,0.,1.,'Parıltının renk tonu.'),
    ]:
        SPECS[f'b{i}_{key}'] = ('comp',f'Bloom {i}',socket,title,default,low,high,tip)


def socket_for(scene, key):
    section, label, socket, *_ = SPECS[key]
    tree = {'photo':photo_tree,'haze':haze_tree,'comp':comp_tree}[section](scene)
    n = labeled(tree, label)
    if n is None:
        return None, tree
    try:
        return n.inputs[socket], tree
    except (KeyError, IndexError):
        return None, tree


def redraw():
    wm = getattr(bpy.context, 'window_manager', None)
    if wm:
        for w in wm.windows:
            for a in w.screen.areas:
                if a.type in {'IMAGE_EDITOR','VIEW_3D','NODE_EDITOR'}:
                    a.tag_redraw()


def change(scene, key, value):
    sock, tree = socket_for(scene, key)
    if sock is None:
        return
    _, _, _, _, default, low, high, _ = SPECS[key]
    if isinstance(default, tuple):
        value = tuple(max(low,min(high,float(v))) for v in value)
    else:
        value = max(low,min(high,float(value)))
        if key == 'lower':
            other,_ = socket_for(scene,'upper')
            if other:
                value = max(low,min(value,other.default_value-.01))
        elif key == 'upper':
            other,_ = socket_for(scene,'lower')
            if other:
                value = min(high,max(value,other.default_value+.01))
    sock.default_value = value
    tree.update_tag()
    if SPECS[key][0] != 'comp':
        scene[DIRTY] = True
    else:
        request_bloom(scene)
    redraw()


def getter(key):
    def get(self):
        s,_ = socket_for(self.id_data,key)
        d = SPECS[key][4]
        if s is None:
            return d
        return tuple(s.default_value) if isinstance(d,tuple) else float(s.default_value)
    return get


def setter(key):
    def set(self,value):
        change(self.id_data,key,value)
    return set


def mute_get(i):
    def get(self):
        n = labeled(comp_tree(self.id_data),f'Bloom {i}')
        return bool(n.mute) if n else False
    return get


def mute_set(i):
    def set(self,value):
        tree = comp_tree(self.id_data)
        n = labeled(tree,f'Bloom {i}')
        if n:
            n.mute = bool(value)
            tree.update_tag()
            request_bloom(self.id_data)
            redraw()
    return set


class DREAMYV2_PG_settings(bpy.types.PropertyGroup):
    pass

DREAMYV2_PG_settings.__annotations__ = {
    'clean_atmosphere': FloatProperty(name='Atmosfer temizliği', default=.75, min=0., max=1.,
        description='Fotoğrafı rehber alarak sadece hesaplanan ışık alanındaki lekelenmeyi azalt. 0: kapalı.',
        precision=2, update=lambda s,c: request_bloom(s.id_data))
}
for key, (_,_,_,title,default,lo,hi,tip) in SPECS.items():
    args = dict(name=title, description=tip, default=default, min=lo, max=hi,
                get=getter(key), set=setter(key))
    if isinstance(default,tuple):
        prop = FloatVectorProperty(size=4, subtype='COLOR', **args)
    else:
        prop = FloatProperty(precision=3, **args)
    DREAMYV2_PG_settings.__annotations__[key] = prop
for i in range(1,4):
    DREAMYV2_PG_settings.__annotations__[f'b{i}_mute'] = BoolProperty(name='Kapalı',get=mute_get(i),set=mute_set(i))


def find_original(scene):
    tree = photo_tree(scene)
    return next((n.image for n in tree.nodes if n.type == 'TEX_IMAGE' and n.image), None) if tree else None


def fingerprint(scene):
    values = []
    for key, spec in SPECS.items():
        if spec[0] == 'comp':
            continue
        sock, _ = socket_for(scene, key)
        values.append(list(sock.default_value) if isinstance(spec[4], tuple) else sock.default_value)
    values.extend((scene.render.resolution_percentage, scene.cycles.samples))
    return json.dumps(values)


def cached_image(mode, scene=None):
    scene = scene or bpy.context.scene
    name, filename = {
        'RAW': (cache.RAW, 'Preview.exr'),
        'AFTER': ((cache.PHOTO_AFTER, 'PreviewOptics.png') if scene.dreamy_optics_preview.source == 'PHOTO'
                  else (cache.AFTER, 'Preview.png')),
    }[mode]
    path = cache.project_directory() / filename
    image = bpy.data.images.get(name)
    return image if image and min(image.size) else cache.load_image(path, name) if path.is_file() else None


def show_preview(scene, mode):
    image = find_original(scene) if mode == 'ORIGINAL' else cached_image(mode, scene)
    if image is None:
        raise RuntimeError('Önce 3B önizlemeyi hesapla.')
    for window in bpy.context.window_manager.windows:
        if window.scene == scene:
            for area in window.screen.areas:
                if area.type == 'IMAGE_EDITOR':
                    set_image(area, image)
    return image


# Blender timers coalesce consecutive slider events on the UI thread.
_refresh_deadline = 0.0
_optics_dirty = {}
_optics_bypass = set()
_optics_probe = set()
_preview_errors = {}


def request_bloom(scene):
    global _refresh_deadline
    if not scene.get('dreamy_schema'):
        return
    _optics_dirty[scene.name] = None
    _refresh_deadline = time.monotonic() + .09
    if not bpy.app.timers.is_registered(update_bloom):
        bpy.app.timers.register(update_bloom, first_interval=.10)


def update_bloom():
    remaining = _refresh_deadline - time.monotonic()
    if remaining > 0:
        return remaining
    if bpy.app.is_job_running('RENDER'):
        return .2
    for name in tuple(_optics_dirty):
        _optics_dirty.pop(name, None)
        scene = bpy.data.scenes.get(name)
        if not scene:
            continue
        options = scene.dreamy_optics_preview
        photo = options.source == 'PHOTO'
        raw = find_original(scene) if photo else cached_image('RAW')
        if raw is None:
            continue
        try:
            chromatic.sync(scene, probe=scene.name in _optics_probe)
            completed = cache.refresh(scene, raw, bypass_chromatic=scene.name in _optics_bypass,
                                      photo_preview=photo, max_side=int(options.detail) if photo else 0,
                                      chromatic_probe=scene.name in _optics_probe,
                                      **({} if photo else cache.cleaning_options(scene)),
                                      is_current=lambda: scene.name not in _optics_dirty)
            if completed is None:
                continue
            _preview_errors.pop(name, None)
            if scene.get(COMPARE) == 'AFTER':
                show_preview(scene, 'AFTER')
        except (RuntimeError, OSError, ValueError) as error:
            _preview_errors[name] = str(error)
            print('Dreamy Bloom:', error)
    redraw()
    return .10 if _optics_dirty else None


def fit_image(window, area):
    region = next((r for r in area.regions if r.type == 'WINDOW'), None)
    if region:
        with bpy.context.temp_override(window=window, area=area, region=region):
            bpy.ops.image.view_all(fit_view=True)


def activate_panel(window, area):
    sidebar = next((r for r in area.regions if r.type == 'UI'), None)
    if sidebar:
        sidebar.active_panel_category = 'Dreamy V2'


def set_image(area, image):
    if area.type == 'IMAGE_EDITOR' and image is not None:
        sp = area.spaces.active
        sp.image = image
        if hasattr(sp,'show_region_ui'):
            sp.show_region_ui = True
        if hasattr(sp,'overlay'):
            sp.overlay.show_overlays = False
        area.tag_redraw()


class DREAMYV2_OT_preview(bpy.types.Operator):
    bl_idname = 'dreamyv2.preview'
    bl_label = 'Büyük fotoğraf önizlemesi'
    def execute(self,context):
        try:
            scene = context.scene
            context.area.type = 'IMAGE_EDITOR'
            mode = 'AFTER' if cached_image('AFTER') else 'ORIGINAL'
            scene[COMPARE] = mode
            area = context.area
            set_image(area, show_preview(scene, mode))
            region = next((r for r in area.regions if r.type == 'WINDOW'),None)
            if region:
                try:
                    with context.temp_override(area=area,region=region):
                        bpy.ops.image.view_all(fit_view=True)
                except (RuntimeError,TypeError):
                    pass
            return {'FINISHED'}
        except Exception as e:
            self.report({'ERROR'},str(e))
            return {'CANCELLED'}


class DREAMYV2_OT_layout(bpy.types.Operator):
    bl_idname = 'dreamyv2.layout'
    bl_label = '3B görünümüne dön'
    def execute(self,context):
        context.area.type = 'VIEW_3D'
        sp = context.area.spaces.active
        sp.show_region_ui = True
        if sp.region_3d:
            sp.region_3d.view_perspective = 'CAMERA'
        return {'FINISHED'}


class DREAMYV2_OT_compare(bpy.types.Operator):
    bl_idname = 'dreamyv2.compare'
    bl_label = 'Fotoğraf karşılaştır'
    mode: StringProperty(default='AFTER')
    def execute(self,context):
        scene = context.scene
        try:
            if self.mode not in {'ORIGINAL', 'RAW', 'AFTER'}:
                return {'CANCELLED'}
            show_preview(scene, self.mode)
            scene[COMPARE] = self.mode
            if context.window and context.area and context.area.type == 'IMAGE_EDITOR':
                fit_image(context.window, context.area)
            return {'FINISHED'}
        except Exception as e:
            self.report({'WARNING'},str(e))
            return {'CANCELLED'}


class DREAMYV2_OT_reset(bpy.types.Operator):
    bl_idname = 'dreamyv2.reset'
    bl_label = 'Başlangıç değerine dön'
    bl_options = {'UNDO'}
    key: StringProperty()
    def execute(self,context):
        scene = context.scene
        if self.key in SPECS:
            change(scene,self.key,SPECS[self.key][4])
        elif self.key.startswith('b') and self.key.endswith('_mute'):
            setattr(scene.dreamy_v2,self.key,False)
        elif self.key == 'resolution':
            scene.render.resolution_percentage = 10
            scene[DIRTY] = True
        elif self.key == 'samples':
            scene.cycles.samples = 8
            scene[DIRTY] = True
        else:
            # Restore both thresholds together before applying individual values.
            if self.key in {'ALL','LIGHT'}:
                a,t = socket_for(scene,'lower'); b,_ = socket_for(scene,'upper')
                if a is not None and b is not None:
                    a.default_value=.15; b.default_value=.8; t.update_tag()
            for k,spec in SPECS.items():
                if self.key == 'ALL' or (self.key == 'LIGHT' and spec[0] != 'comp') or (self.key == 'BLOOM' and spec[0] == 'comp'):
                    change(scene,k,spec[4])
            if self.key in {'ALL','BLOOM'}:
                for i in range(1,4):
                    setattr(scene.dreamy_v2,f'b{i}_mute',False)
            if self.key in {'ALL','LIGHT'}:
                scene.dreamy_v2.clean_atmosphere=.75
            if self.key == 'ALL':
                reset_chromatic(scene)
                scene.render.resolution_percentage=10
                scene.cycles.samples=8
        redraw()
        return {'FINISHED'}


def select_metal(context):
    prefs = context.preferences.addons['cycles'].preferences
    old_type = prefs.compute_device_type
    try:
        prefs.compute_device_type = 'METAL'
        prefs.refresh_devices()
        devices = [d for d in prefs.devices if d.type == 'METAL' and getattr(d, 'meets_driver_requirement', True)]
        if not devices:
            raise RuntimeError('Uyumlu Metal GPU bulunamadı.')
        for device in prefs.devices:
            if device.type in {'METAL', 'CPU'}:
                device.use = device in devices
        return ', '.join(device.name for device in devices)
    except (TypeError, ValueError, RuntimeError) as error:
        prefs.compute_device_type = old_type
        raise RuntimeError(str(error)) from error


class DREAMYV2_OT_device(bpy.types.Operator):
    bl_idname = 'dreamyv2.device'
    bl_label = 'Render aygıtı seç'
    metal: BoolProperty(default=True)
    balanced: BoolProperty(default=False, options={'HIDDEN'})
    def execute(self,context):
        scene = context.scene
        if scene.render.engine != 'CYCLES':
            self.report({'ERROR'},'Cycles kullanılmıyor.')
            return {'CANCELLED'}
        if not self.metal:
            metal_preview.cancel()
            scene.cycles.device = 'CPU'
            self.report({'INFO'},'CPU seçildi.')
            return {'FINISHED'}
        if not scene.get('dreamy_schema') or not valid(scene):
            self.report({'WARNING'}, 'Dreamy projesini aç.')
            return {'CANCELLED'}
        try:
            if self.balanced:
                longest = max(scene.render.resolution_x, scene.render.resolution_y)
                scene.render.resolution_percentage = max(1, min(100, round(1280 * 100 / longest)))
                scene.cycles.samples = 8
            start_metal_preview(scene)
            return {'FINISHED'}
        except (OSError, RuntimeError, ValueError) as error:
            self.report({'WARNING'}, str(error))
            return {'CANCELLED'}


def start_metal_preview(scene, device='GPU'):
    if final_export.job:
        raise RuntimeError('Önce dışa aktarımın tamamlanmasını bekle.')
    metal_preview.start(scene, fingerprint(scene), device)
    bpy.app.timers.register(poll_metal_preview, first_interval=.25, persistent=True)
    redraw()


def complete_3d_preview(scene, path):
    """Replace the 3D cache, never the selected optical source or recipe."""
    chromatic.sync(scene)
    cache.refresh(scene, cache.load_image(path, cache.RAW),
                  bypass_chromatic=scene.name in _optics_bypass,
                  chromatic_probe=scene.name in _optics_probe,
                  **cache.cleaning_options(scene))
    scene[cache.FINGERPRINT] = fingerprint(scene)
    scene[DIRTY] = False
    scene[COMPARE] = 'AFTER'
    # A photo-only look is intentionally distinct from the atmospheric result.
    # Preserve the user's choice, including changes made while the worker ran.
    # Keep both results available; do not overwrite/recompute PreviewOptics.png
    # unless it is missing or an independent optical edit requested a refresh.
    if scene.dreamy_optics_preview.source == 'PHOTO' and cached_image('AFTER', scene) is None:
        request_bloom(scene)
    else:
        show_preview(scene, 'AFTER')


def poll_metal_preview():
    completed, error = metal_preview.poll()
    if not completed:
        redraw()
        return .25 if metal_preview.job else None
    report = error
    icon = 'ERROR' if error else 'CHECKMARK'
    try:
        scene = bpy.data.scenes.get(completed.scene_name)
        if bpy.data.filepath == completed.project and scene and not completed.cancelled:
            scene.cycles.device = 'CPU'
            scene['dreamy_metal_verified'] = False
            if not error:
                if fingerprint(scene) == completed.fingerprint:
                    source = completed.folder / 'Raw.exr'
                    path = cache.project_directory() / 'Preview.exr'
                    # The worker can be on a different filesystem.
                    staged = path.with_name('.dreamy-metal-' + uuid.uuid4().hex + '.exr')
                    try:
                        import shutil
                        shutil.copyfile(source, staged)
                        staged.replace(path)
                    finally:
                        staged.unlink(missing_ok=True)
                    complete_3d_preview(scene, path)
                else:
                    report = 'Ayarlar değişti. 3B önizlemeyi tekrar hesapla.'
                    icon = 'INFO'
                if completed.device == 'GPU':
                    scene.cycles.device = 'GPU'
                    scene['dreamy_metal_verified'] = True
                    report = report or 'Metal GPU önizlemesi tamamlandı.'
                else:
                    report = (completed.fallback_reason + ' · CPU kullanıldı.' if completed.fallback_reason
                              else 'CPU önizlemesi tamamlandı.')
                    icon = 'INFO'
        if report:
            metal_preview.status[completed.project] = (icon, report)
    except (OSError, RuntimeError, ValueError, TypeError) as failure:
        metal_preview.status[completed.project] = ('ERROR', str(failure))
    finally:
        # Keep a readable log beside the project for diagnosis.
        try:
            import shutil
            shutil.copyfile(completed.folder / 'Render.log',
                            Path(completed.project).parent / 'MetalPreview.log')
        except OSError:
            pass
        metal_preview.finish()
        redraw()
    return None


class DREAMYV2_OT_cancel_metal(bpy.types.Operator):
    bl_idname = 'dreamyv2.cancel_metal'
    bl_label = '3B önizlemeyi iptal et'

    def execute(self, context):
        metal_preview.cancel()
        return {'FINISHED'}


class DREAMYV2_OT_render(bpy.types.Operator, ExportHelper):
    bl_idname = 'dreamyv2.render'
    bl_label = '3B ışıklandırmayı hesapla'
    final: BoolProperty(default=False, options={'HIDDEN', 'SKIP_SAVE'})
    filename_ext = '.png'
    filter_glob: StringProperty(default='*.png;*.jpg;*.jpeg', options={'HIDDEN'})
    export_scale: IntProperty(name='Çözünürlük %', min=1, max=100, default=100)
    export_samples: IntProperty(name='Maksimum örnek', min=1, max=128, default=32)
    export_device: EnumProperty(name='Render aygıtı', items=(
        ('AUTO', 'Otomatik (Metal öncelikli)', 'Apple Silicon GPU ile dene, hata olursa CPU'),
        ('GPU', 'Metal GPU', 'GPU ile başla, gerekirse CPU ile devam et'),
        ('CPU', 'CPU', 'İşlemci ile render al'),
    ), default='AUTO')
    export_mode: EnumProperty(name='3B hesaplama', items=(
        ('DETAIL', 'Detay korumalı (%50 3B)', 'Özgün fotoğraf detayını tam çıktı boyutunda korur'),
        ('FULL', 'Tam çözünürlüklü 3B', 'Bütün ışık hesabı çıktı çözünürlüğünde'),
    ), default='FULL')
    export_format: EnumProperty(name='Dosya biçimi', items=(
        ('PNG', 'PNG (16 bit)', 'Kayıpsız 16 bit RGB'),
        ('JPEG', 'JPEG (8 bit)', 'Sıkıştırılmış 8 bit RGB'),
    ), default='PNG')
    jpeg_quality: IntProperty(name='JPEG kalitesi', min=1, max=100, default=95, subtype='PERCENTAGE')

    def draw(self, context):
        self.layout.prop(self, 'export_format')
        if self.export_format == 'JPEG':
            self.layout.prop(self, 'jpeg_quality')
        self.layout.prop(self, 'export_scale')
        self.layout.prop(self, 'export_samples')
        self.layout.prop(self, 'export_device')
        self.layout.prop(self, 'export_mode')
        if context.scene.name in _optics_probe:
            self.layout.label(text='Test vurgusu çıktıya dahil değil.', icon='INFO')
        if context.scene.dreamy_optics_preview.source == 'PHOTO':
            self.layout.label(text='Çıktıda 3B ışıklandırma hesaplanır.', icon='INFO')

    def check(self, context):
        if not self.filepath or self.filepath.endswith('/'):
            return False
        updated = str(final_export.with_format(Path(self.filepath), self.export_format))
        if self.filepath != updated:
            self.filepath = updated
            return True
        return False

    def invoke(self, context, event):
        if not self.final or not bpy.data.filepath or not context.scene.get('dreamy_schema'):
            return self.execute(context)
        self.filepath = str(final_export.default_target(cache.project_directory(), self.export_format))
        return ExportHelper.invoke(self, context, event)

    def execute(self,context):
        scene = context.scene
        if bpy.app.is_job_running('RENDER'):
            self.report({'WARNING'},'Render zaten çalışıyor.')
            return {'CANCELLED'}
        if not bpy.data.filepath or not scene.get('dreamy_schema'):
            self.report({'ERROR'}, 'Bu işlem için uygulamada oluşturulmuş bir Dreamy projesi aç.')
            return {'CANCELLED'}
        path = cache.project_directory()
        target = None
        if self.final:
            if self.filepath:
                selected = Path(bpy.path.abspath(self.filepath))
                if selected.is_dir():
                    self.report({'ERROR'}, 'Fotoğraf için bir dosya adı seç.')
                    return {'CANCELLED'}
                target = final_export.with_format(selected, self.export_format)
            else:
                target = final_export.default_target(path, self.export_format)
        if metal_preview.job:
            self.report({'WARNING'}, '3B önizleme zaten hazırlanıyor.')
            return {'CANCELLED'}
        if not self.final and not bpy.app.background:
            try:
                start_metal_preview(scene, scene.cycles.device)
                return {'FINISHED'}
            except (OSError, RuntimeError, ValueError) as error:
                self.report({'ERROR'}, str(error))
                return {'CANCELLED'}
        if self.final and not bpy.app.background:
            if final_export.job:
                self.report({'WARNING'}, 'Fotoğraf dışa aktarımı zaten sürüyor.')
                return {'CANCELLED'}
            try:
                chromatic.sync(scene)
                final_export.start(path, target, self.export_scale, self.export_samples, self.jpeg_quality,
                                   self.export_device, self.export_mode)
                self.report({'INFO'}, 'Fotoğraf arka planda hazırlanıyor.')
                redraw()
                return {'FINISHED'}
            except (OSError, RuntimeError, ValueError) as error:
                self.report({'ERROR'}, str(error))
                return {'CANCELLED'}
        staged = None
        try:
            if self.final:
                staged, target = final_export.output_paths(path, target)
                chromatic.sync(scene)
                final_export.render_to(staged, self.export_scale, self.export_samples, self.jpeg_quality,
                                       self.export_device, self.export_mode)
                staged.replace(target)
                self.report({'INFO'}, 'Fotoğraf kaydedildi.')
            else:
                staged = path / ('.dreamy-' + uuid.uuid4().hex + '.exr')
                try:
                    cache.raw_render(scene, staged)
                except RuntimeError:
                    if scene.cycles.device == 'CPU':
                        raise
                    scene.cycles.device = 'CPU'
                    staged.unlink(missing_ok=True)
                    cache.raw_render(scene, staged)
                    self.report({'WARNING'}, 'Metal render tamamlanamadı. CPU kullanıldı.')
                staged.replace(path / 'Preview.exr')
                complete_3d_preview(scene, path / 'Preview.exr')
            return {'FINISHED'}
        except (RuntimeError, OSError, ValueError) as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        finally:
            if staged is not None:
                staged.unlink(missing_ok=True)
            redraw()


class DREAMYV2_OT_cancel_export(bpy.types.Operator):
    bl_idname = 'dreamyv2.cancel_export'
    bl_label = 'Dışa aktarımı iptal et'

    def execute(self, context):
        final_export.cancel()
        return {'FINISHED'}


_applying_profile = False


def change_chromatic(settings, context):
    if not _applying_profile:
        request_bloom(settings.id_data)


def apply_profile(settings):
    global _applying_profile
    _applying_profile = True
    values = chromatic.PROFILES[settings.profile][1]
    try:
        for key, (_, default, _, _) in chromatic.FIELDS.items():
            setattr(settings, key, values.get(key, default))
        settings.reverse = False
    finally:
        _applying_profile = False
    change_chromatic(settings, None)


def reset_chromatic(scene):
    settings = scene.dreamy_aberration
    settings.enabled = False
    settings.profile = 'SUBTLE'
    apply_profile(settings)
    _optics_bypass.discard(scene.name)
    _optics_probe.discard(scene.name)


class DREAMYV2_PG_chromatic(bpy.types.PropertyGroup):
    enabled: BoolProperty(name='Kromatik aberasyon', default=False, update=change_chromatic)
    reverse: BoolProperty(name='Ön/arka renkleri ters çevir', default=False, update=change_chromatic)
    profile: EnumProperty(name='Hazır ayar', default='SUBTLE', update=lambda s, c: apply_profile(s),
                          items=[(key, name, 'Estetik lens simülasyonu')
                                 for key, (name, _) in chromatic.PROFILES.items()])


for key, (label, default, low, high) in chromatic.FIELDS.items():
    options = dict(name=label, default=default, min=low, max=high, precision=3,
                   update=change_chromatic)
    if key == 'focus':
        options['description'] = 'Göreli odak konumu. 0 yakın, 1 uzak.'
    if key == 'width':
        options['description'] = 'Görüntünün uzun kenarının yüzdesi.'
    DREAMYV2_PG_chromatic.__annotations__[key] = FloatProperty(**options)


class DREAMYV2_OT_reset_chromatic(bpy.types.Operator):
    bl_idname = 'dreamyv2.reset_chromatic'
    bl_label = 'Kromatik aberasyonu sıfırla'
    bl_options = {'UNDO'}

    def execute(self, context):
        reset_chromatic(context.scene)
        return {'FINISHED'}


class DREAMYV2_OT_compare_chromatic(bpy.types.Operator):
    bl_idname = 'dreamyv2.compare_chromatic'
    bl_label = 'Kromatik aberasyonu geçici gizle/göster'

    def execute(self, context):
        scene = context.scene
        _optics_probe.discard(scene.name)
        if scene.name in _optics_bypass:
            _optics_bypass.remove(scene.name)
        else:
            _optics_bypass.add(scene.name)
        scene[COMPARE] = 'AFTER'
        request_bloom(scene)
        redraw()
        return {'FINISHED'}


@persistent
def on_save(*args):
    for scene in bpy.data.scenes:
        if scene.get('dreamy_schema') and valid(scene):
            chromatic.sync(scene)


@persistent
def on_load(*args):
    _optics_dirty.clear()
    _optics_bypass.clear()
    _optics_probe.clear()
    _preview_errors.clear()
    context = bpy.context
    scene = context.scene
    if scene and scene.get('dreamy_schema') and valid(scene):
        scene[DIRTY] = not (cached_image('RAW') and scene.get(cache.FINGERPRINT) == fingerprint(scene))
        # Re-evaluate saved Bloom values after reopening using the linear cache.
        request_bloom(scene)


def reset_button(row,key):
    op=row.operator('dreamyv2.reset',text='',icon='LOOP_BACK')
    op.key=key


def draw_field(layout,scene,key):
    if socket_for(scene,key)[0] is None:
        layout.label(text=SPECS[key][3]+' — bulunamadı',icon='ERROR')
        return
    row=layout.row(align=True)
    row.prop(scene.dreamy_v2,key,slider=not isinstance(SPECS[key][4],tuple))
    reset_button(row,key)


def draw_controls(layout,context):
    scene=context.scene
    if not valid(scene):
        layout.label(text='DreamyAtmosphere projesini aç.',icon='INFO')
        return
    if context.area.type=='VIEW_3D':
        layout.operator('dreamyv2.preview',icon='IMAGE_DATA')
    else:
        row=layout.row(align=True)
        for label,mode in [('Orijinal','ORIGINAL'),('3B','RAW'),('Sonrası','AFTER')]:
            op=row.operator('dreamyv2.compare',text=label,depress=scene.get(COMPARE,'AFTER')==mode)
            op.mode=mode
        layout.operator('dreamyv2.layout',icon='VIEW3D')
        if scene.get(COMPARE,'AFTER') == 'AFTER':
            layout.prop(scene.dreamy_optics_preview, 'source', text='Sonrası')
            if scene.dreamy_optics_preview.source == 'PHOTO':
                layout.label(text='Fotoğraf optiği · 3B ışık hariç', icon='INFO')
                layout.label(text='Birlikte görmek için Sonrası → 3B render.')
    row=layout.row(align=True)
    row.prop(scene.render,'resolution_percentage',text='Çözünürlük %')
    reset_button(row,'resolution')
    row=layout.row(align=True)
    row.prop(scene.cycles,'samples',text='Örnek sayısı')
    reset_button(row,'samples')
    row=layout.row(align=True)
    row.enabled = not bool(metal_preview.job)
    row.operator('dreamyv2.device',text='Metal GPU').metal=True
    row.operator('dreamyv2.device',text='CPU').metal=False
    quick=layout.row()
    quick.enabled = not bool(metal_preview.job or final_export.job)
    op=quick.operator('dreamyv2.device',text='Dengeli Metal önizleme · ~1280 px',icon='RENDER_STILL')
    op.metal=True
    op.balanced=True
    layout.label(text='3B önizleme aygıtı: '+scene.cycles.device)
    layout.label(text='Dışa aktarım aygıtı kayıtta seçilir.')
    if metal_preview.job:
        elapsed = int(time.monotonic() - metal_preview.job.started)
        layout.label(text=f'3B {metal_preview.job.device} deneniyor · {elapsed} sn', icon='TIME')
        if metal_preview.job.fallback_reason:
            layout.label(text=metal_preview.job.fallback_reason)
        layout.operator('dreamyv2.cancel_metal')
    elif result := metal_preview.status.get(bpy.data.filepath):
        layout.label(text=result[1], icon=result[0])
    if bpy.app.is_job_running('RENDER'):
        layout.label(text='3B render hesaplanıyor…',icon='TIME')
    elif scene.get('dreamy_schema') and (scene.get(DIRTY, True) or scene.get(cache.FINGERPRINT) != fingerprint(scene)):
        layout.label(text='3B önizleme yenilenmeli.',icon='INFO')
    else:
        layout.label(text='3B render tamamlandı.',icon='CHECKMARK')
        if scene.dreamy_optics_preview.source == 'PHOTO':
            layout.label(text='Fotoğraf optiği görünümü korundu.')
    if scene.name in _preview_errors:
        layout.label(text='Optik önizleme güncellenemedi.', icon='ERROR')
    preview_row = layout.row()
    preview_row.enabled = not bool(metal_preview.job)
    preview_row.operator('dreamyv2.render',text='3B önizlemeyi hesapla',icon='RENDER_STILL')
    if final_export.job:
        seconds = int(time.monotonic() - final_export.job.started_at)
        minutes, seconds = divmod(seconds, 60)
        layout.label(text=f'{final_export.format_for(final_export.job.target)} · {final_export.job.device} · {minutes:02}:{seconds:02}', icon='TIME')
        if final_export.job.fallback:
            layout.label(text=final_export.job.fallback, icon='INFO')
        layout.label(text=final_export.job.progress)
        layout.operator('dreamyv2.cancel_export')
    else:
        export_row = layout.row()
        export_row.operator_context = 'INVOKE_DEFAULT'
        export = export_row.operator('dreamyv2.render', text='Fotoğraf dışa aktar…')
        export.final = True
        export.export_format = 'JPEG'
        result = final_export.status.get(bpy.data.filepath)
        if result:
            icon, message = result
            layout.label(text=message, icon=icon)
    layout.operator('dreamyv2.reset',text='Tüm ayarları sıfırla').key='ALL'


def draw_light(layout,context):
    scene=context.scene
    layout.label(text='Değişince 3B renderı yenile.')
    for key in ('lower','upper','power','bounce','rough','photo_level'):
        draw_field(layout,scene,key)
    layout.separator()
    layout.label(text='Atmosfer ve pus')
    for key in ('density','haze_color','anisotropy'):
        draw_field(layout,scene,key)
    row=layout.row()
    row.enabled=cache.aligned_original(scene) is not None
    row.prop(scene.dreamy_v2,'clean_atmosphere',slider=True)
    layout.label(text='3B sonucu temizlenir; yeni render gerekmez.')
    layout.operator('dreamyv2.reset',text='3B ayarları sıfırla').key='LIGHT'


def draw_bloom(layout,context):
    scene=context.scene
    imported = scene.compositing_node_group.nodes.get(transfer.SELECT)
    if imported and imported.inputs['Switch'].default_value:
        layout.label(text='Aktarılan zincir etkin. Compositing’de düzenle.', icon='INFO')
        return
    layout.label(text='Son 3B render üzerinden optik düzenleme.')
    layout.label(text='Yeni 3B render gerekmez.')
    for i in range(1,4):
        box=layout.box()
        row=box.row(align=True)
        row.label(text=f'Bloom {i}')
        row.prop(scene.dreamy_v2,f'b{i}_mute')
        reset_button(row,f'b{i}_mute')
        for suffix in ('threshold','smooth','strength','size','saturation','tint'):
            draw_field(box,scene,f'b{i}_{suffix}')
    layout.operator('dreamyv2.reset',text='Bloom ayarlarını sıfırla').key='BLOOM'


def change_preview_options(options, context):
    scene = options.id_data
    scene[COMPARE] = 'AFTER'
    request_bloom(scene)


class DREAMYV2_PG_optics_preview(bpy.types.PropertyGroup):
    source: EnumProperty(name='Sonrası kaynağı', items=(
        ('RAW', '3B render', 'Işık ve atmosfer içeren EXR'),
        ('PHOTO', 'Fotoğraf', 'Optiği doğrudan fotoğraf üzerinde değerlendir'),
    ), default='RAW', update=change_preview_options)
    detail: EnumProperty(name='Uzun kenar', items=(
        ('1280', '1280 px', 'Hafif önizleme'),
        ('1920', '1920 px', 'Dengeli önizleme'),
        ('3072', '3072 px', 'Ayrıntılı önizleme'),
        ('0', 'Özgün boyut', 'Fotoğrafın piksel boyutunu kullan'),
    ), default='1920', update=change_preview_options)


class DREAMYV2_OT_import_optics(bpy.types.Operator):
    bl_idname = 'dreamyv2.import_optics'
    bl_label = 'Compositor ayarlarını içe aktar'
    bl_options = {'UNDO'}
    filepath: StringProperty(subtype='FILE_PATH')
    filter_glob: StringProperty(default='*.blend', options={'HIDDEN'})
    group_name: StringProperty(name='Compositor grubu')
    source_name: StringProperty(name='Ana görüntü düğümü')
    import_view: BoolProperty(name='Renk yönetimini de al', default=True)

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def draw(self, context):
        self.layout.prop(self, 'import_view')
        self.layout.prop(self, 'group_name')
        self.layout.prop(self, 'source_name')

    def execute(self, context):
        scene = context.scene
        recipe = None
        try:
            recipe = transfer.load_recipe(Path(self.filepath).resolve(), self.group_name, self.source_name)
            transfer.install(scene, recipe, self.import_view)
        except (OSError, ValueError, RuntimeError, TypeError) as error:
            if recipe and recipe.users == 0:
                bpy.data.node_groups.remove(recipe)
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        scene.dreamy_optics_preview.source = 'PHOTO'
        request_bloom(scene)
        self.report({'INFO'}, 'Compositor zinciri aktarıldı.')
        return {'FINISHED'}


class DREAMYV2_OT_select_optics(bpy.types.Operator):
    bl_idname = 'dreamyv2.select_optics'
    bl_label = 'Optik zincirini değiştir'
    bl_options = {'UNDO'}
    imported: BoolProperty(default=True)

    def execute(self, context):
        transfer.select(context.scene, self.imported)
        request_bloom(context.scene)
        return {'FINISHED'}


class DREAMYV2_OT_probe_optics(bpy.types.Operator):
    bl_idname = 'dreamyv2.probe_optics'
    bl_label = 'Saçaklanmayı geçici vurgula'

    def execute(self, context):
        scene = context.scene
        if scene.name in _optics_probe:
            _optics_probe.remove(scene.name)
        else:
            _optics_probe.add(scene.name)
            _optics_bypass.discard(scene.name)
        request_bloom(scene)
        return {'FINISHED'}


class DREAMYV2_OT_apply_probe(bpy.types.Operator):
    bl_idname = 'dreamyv2.apply_probe'
    bl_label = 'Test görünümünü ayarlara uygula'
    bl_options = {'UNDO'}

    def execute(self, context):
        global _applying_profile
        scene = context.scene
        settings = scene.dreamy_aberration
        _applying_profile = True
        try:
            settings.enabled = True
            for key, value in chromatic.PROBE_VALUES.items():
                setattr(settings, key, value)
        finally:
            _applying_profile = False
        _optics_probe.discard(scene.name)
        _optics_bypass.discard(scene.name)
        chromatic.sync(scene)
        request_bloom(scene)
        return {'FINISHED'}


_live_transfer_message = {}
_pending_launch = {}


def receive_live_optics():
    scene = bpy.context.scene
    try:
        if not scene or not scene.get('dreamy_schema') or not valid(scene):
            live_transfer.unannounce()
            if scene and scene.get('dreamy_transfer_sibling'):
                pending = _pending_launch.get(scene.name)
                if pending:
                    bundle, started = pending
                    result = bundle.with_suffix('.result.json')
                    if result.exists():
                        report = json.loads(result.read_text())
                        result.unlink(missing_ok=True)
                        _pending_launch.pop(scene.name, None)
                        _live_transfer_message[scene.name] = (
                            ('Dreamy projesine aktarıldı', 'CHECKMARK') if report['ok']
                            else (report['error'], 'ERROR'))
                    elif time.monotonic() - started > 90:
                        _pending_launch.pop(scene.name, None)
                        _live_transfer_message[scene.name] = ('Blender yanıt vermedi. Tekrar aktarabilirsin.', 'ERROR')
                redraw()
        elif bpy.app.is_job_running('RENDER'):
            live_transfer.announce(scene)
        else:
            applied, error = live_transfer.receive(scene)
            if applied:
                scene.dreamy_optics_preview.source = 'PHOTO'
                scene[COMPARE] = 'AFTER'
                _live_transfer_message[scene.name] = (applied, 'CHECKMARK')
                request_bloom(scene)
            if error:
                _live_transfer_message[scene.name] = (error, 'ERROR')
                redraw()
    except (OSError, RuntimeError, ValueError) as error:
        if scene:
            _live_transfer_message[scene.name] = (str(error), 'ERROR')
    return 1.0


class DREAMYV2_OT_send_live_optics(bpy.types.Operator):
    bl_idname = 'dreamyv2.send_live_optics'
    bl_label = 'Dreamy’ye Aktar'
    target: StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    def execute(self, context):
        scene = context.scene
        try:
            if not self.target and live_transfer.paired_project(scene):
                if scene.name in _pending_launch:
                    return {'CANCELLED'}
                destinations = live_transfer.targets(scene)
                if destinations:
                    bundle = live_transfer.send(scene, destinations[0][0], track=True)
                else:
                    bundle = live_transfer.launch_paired(scene)
                _pending_launch[scene.name] = (bundle, time.monotonic())
                _live_transfer_message[scene.name] = ('Dreamy’ye ayarlar aktarılıyor…', 'TIME')
                redraw()
                return {'FINISHED'}
            else:
                title = live_transfer.send(scene, self.target)
        except (OSError, RuntimeError, ValueError, TypeError, subprocess.SubprocessError) as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        _live_transfer_message[scene.name] = ('Optik zincir gönderildi', 'CHECKMARK')
        self.report({'INFO'}, f'Optik zincir gönderildi · {title}')
        redraw()
        return {'FINISHED'}


class DREAMYV2_OT_editor_detail(bpy.types.Operator):
    bl_idname = 'dreamyv2.editor_detail'
    bl_label = 'Optik önizleme boyutu'
    detail: EnumProperty(items=[('1920','1920 px',''), ('2560','2560 px',''),
                                ('3072','3072 px',''), ('0','Özgün','')], default='2560')

    def execute(self, context):
        try:
            optics_editor.set_detail(context.scene, int(self.detail))
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        return {'FINISHED'}


def draw_editor_header(self, context):
    if (context.space_data.tree_type == 'CompositorNodeTree'
            and context.scene.get('dreamy_transfer_sibling')):
        row = self.layout.row()
        row.enabled = context.scene.name not in _pending_launch
        row.operator('dreamyv2.send_live_optics', text='Dreamy’ye Aktar', icon='EXPORT')


class DREAMYV2_PT_send_optics(bpy.types.Panel):
    bl_label = 'Dreamy’ye Aktar'
    bl_space_type = 'NODE_EDITOR'
    bl_region_type = 'UI'
    bl_category = 'Dreamy'

    @classmethod
    def poll(cls, context):
        return (context.space_data.tree_type == 'CompositorNodeTree' and context.scene
                and context.scene.compositing_node_group and not context.scene.get('dreamy_schema'))

    def draw(self, context):
        scene = context.scene
        if live_transfer.paired_project(scene):
            notice = _live_transfer_message.get(scene.name)
            row = self.layout.row()
            row.enabled = scene.name not in _pending_launch
            row.operator('dreamyv2.send_live_optics', icon='EXPORT')
            if notice:
                self.layout.label(text=notice[0], icon=notice[1])
            self.layout.label(text='Optik önizleme')
            row = self.layout.row(align=True)
            detail = str(scene.get('dreamy_editor_detail', 2560))
            for value, label in [('1920','1920'), ('2560','2560'), ('3072','3072'), ('0','Özgün')]:
                row.operator('dreamyv2.editor_detail', text=label, depress=value == detail).detail = value
            return
        try:
            destinations = live_transfer.targets(context.scene)
        except OSError as error:
            self.layout.label(text=str(error), icon='ERROR')
            return
        if not destinations:
            self.layout.label(text=('Hedef Dreamy projesi bekleniyor…' if context.scene.get('dreamy_transfer_sibling')
                                    else 'Dreamy projesini ayrı pencerede aç.'), icon='INFO')
        for key, target in destinations:
            row = self.layout.row()
            row.label(text=target['label'])
            row.operator('dreamyv2.send_live_optics', icon='EXPORT').target = key


def draw_transfer(layout, context):
    scene = context.scene
    opts = scene.dreamy_optics_preview
    layout.prop(opts, 'source')
    notice = _live_transfer_message.get(scene.name)
    if notice:
        layout.label(text=notice[0], icon=notice[1])
    if opts.source == 'PHOTO':
        layout.prop(opts, 'detail')
    layout.operator('dreamyv2.import_optics', text='Compositor .blend dosyası aktar…', icon='IMPORT')
    selector = scene.compositing_node_group.nodes.get(transfer.SELECT)
    recipe = scene.compositing_node_group.nodes.get(transfer.RECIPE)
    if selector and recipe:
        layout.label(text=recipe.label)
        active = selector.inputs['Switch'].default_value
        row = layout.row(align=True)
        row.operator('dreamyv2.select_optics', text='Yerleşik', depress=not active).imported = False
        row.operator('dreamyv2.select_optics', text='Aktarılan', depress=active).imported = True


def draw_chromatic(layout, context):
    scene = context.scene
    settings = scene.dreamy_aberration
    layout.prop(settings, 'enabled', text='Etkin')
    probe = scene.name in _optics_probe
    layout.operator('dreamyv2.probe_optics', text='Test vurgusunu kapat' if probe else 'Saçaklanmayı test et',
                    depress=probe)
    if probe:
        layout.label(text='Test vurgusu yalnızca önizlemede.', icon='INFO')
        layout.operator('dreamyv2.apply_probe', icon='CHECKMARK')
    controls = layout.column()
    controls.enabled = settings.enabled
    controls.prop(settings, 'profile')
    for key in ('strength', 'lateral', 'longitudinal', 'width', 'softness', 'focus'):
        controls.prop(settings, key, slider=True)
    if settings.enabled and not chromatic.depth_available(scene):
        layout.label(text='Hizalı derinlik yok. Yanal efekt kullanılabilir.', icon='INFO')
    row = layout.row()
    row.enabled = settings.enabled
    hidden = scene.name in _optics_bypass
    row.operator('dreamyv2.compare_chromatic', text='Efekti önizle' if hidden else 'Efekti geçici gizle',
                 depress=hidden)
    layout.operator('dreamyv2.reset_chromatic', text='Sıfırla', icon='LOOP_BACK')


def draw_chromatic_advanced(layout, context):
    settings = context.scene.dreamy_aberration
    layout.enabled = settings.enabled
    for key in ('red', 'blue', 'falloff', 'center_x', 'center_y', 'axis_x', 'axis_y', 'saturation',
                'edge', 'mix'):
        layout.prop(settings, key, slider=True)
    layout.prop(settings, 'reverse')


# Same controls in the geometry workspace and the large image editor.
def panel_class(space,suffix,title,draw,parent=None,closed=False):
    name=f'DREAMYV2_PT_{suffix}'
    attrs={'bl_idname':name,'bl_label':title,'bl_space_type':space,'bl_region_type':'UI','bl_category':'Dreamy V2',
           'draw':lambda self,context:draw(self.layout,context),'__module__':__name__}
    if parent:
        attrs['bl_parent_id']=parent
        attrs['poll']=classmethod(lambda cls,context:valid(context.scene))
    if closed:
        attrs['bl_options']={'DEFAULT_CLOSED'}
    return type(name,(bpy.types.Panel,),attrs)

panels=[]
for space,suffix in [('VIEW_3D','view'),('IMAGE_EDITOR','image')]:
    parent=panel_class(space,suffix,'Dreamy Atmosphere V2',draw_controls)
    panels.extend([parent,panel_class(space,suffix+'_light','1. 3B ışık ve atmosfer',draw_light,parent.bl_idname,True),
                   panel_class(space,suffix+'_bloom','2. Optik Bloom',draw_bloom,parent.bl_idname)])
    panels.append(panel_class(space,suffix+'_transfer','4. Compositor aktarımı',
                              draw_transfer,parent.bl_idname,True))
    optics = panel_class(space,suffix+'_chromatic','3. Kromatik aberasyon',
                         draw_chromatic,parent.bl_idname,True)
    panels.extend([optics, panel_class(space,suffix+'_chromatic_advanced','Gelişmiş ayarlar',
                                      draw_chromatic_advanced,optics.bl_idname,True)])

classes=(DREAMYV2_PG_settings,DREAMYV2_OT_preview,DREAMYV2_OT_layout,DREAMYV2_OT_compare,
         DREAMYV2_OT_reset,DREAMYV2_OT_device,DREAMYV2_OT_cancel_metal,DREAMYV2_OT_render,DREAMYV2_OT_cancel_export,
         DREAMYV2_PG_chromatic,DREAMYV2_OT_compare_chromatic,DREAMYV2_OT_reset_chromatic,
         DREAMYV2_PG_optics_preview,DREAMYV2_OT_import_optics,DREAMYV2_OT_select_optics,
         DREAMYV2_OT_probe_optics,DREAMYV2_OT_apply_probe,DREAMYV2_OT_send_live_optics,DREAMYV2_OT_editor_detail,DREAMYV2_PT_send_optics,*panels)


def register():
    bpy.utils.register_class(cache.DREAMYV2_RENDER_cache)
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.dreamy_v2=PointerProperty(type=DREAMYV2_PG_settings)
    bpy.types.Scene.dreamy_aberration=PointerProperty(type=DREAMYV2_PG_chromatic)
    bpy.types.Scene.dreamy_optics_preview=PointerProperty(type=DREAMYV2_PG_optics_preview)
    bpy.types.NODE_HT_header.append(draw_editor_header)
    bpy.app.handlers.load_post.append(on_load)
    bpy.app.handlers.save_pre.append(on_save)
    if not bpy.app.background:
        bpy.app.timers.register(receive_live_optics, first_interval=.25, persistent=True)


def unregister():
    metal_preview.cancel()
    if bpy.app.timers.is_registered(receive_live_optics):
        bpy.app.timers.unregister(receive_live_optics)
        live_transfer.unannounce()
    if bpy.app.timers.is_registered(update_bloom):
        bpy.app.timers.unregister(update_bloom)
    bpy.types.NODE_HT_header.remove(draw_editor_header)
    bpy.app.handlers.load_post.remove(on_load)
    bpy.app.handlers.save_pre.remove(on_save)
    del bpy.types.Scene.dreamy_optics_preview
    del bpy.types.Scene.dreamy_aberration
    del bpy.types.Scene.dreamy_v2
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
    bpy.utils.unregister_class(cache.DREAMYV2_RENDER_cache)
