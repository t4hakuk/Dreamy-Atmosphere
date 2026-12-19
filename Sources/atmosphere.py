import bpy


def make_atmosphere(scene, obj, img):
    mat = bpy.data.materials.new('Dreamy - photo and selective emission')
    mat.use_nodes = True
    obj.data.materials.append(mat)
    n = mat.node_tree.nodes; l = mat.node_tree.links; n.clear()
    def node(kind, label, x, y):
        a = n.new(kind); a.label = label; a.location = (x,y); return a
    tex = node('ShaderNodeTexImage','Original photograph',-850,220); tex.image = img; tex.extension='EXTEND'
    uv = node('ShaderNodeUVMap','Original UV',-1080,220); uv.uv_map='Photo UV'; l.new(uv.outputs['UV'],tex.inputs['Vector'])
    bw = node('ShaderNodeRGBToBW','Scene-linear luminance',-600,-160); l.new(tex.outputs['Color'],bw.inputs[0])
    ramp = node('ShaderNodeMapRange','EMISSION THRESHOLD - soft mask',-380,-160)
    ramp.clamp = True; ramp.interpolation_type='SMOOTHSTEP'; ramp.inputs['From Min'].default_value=.15; ramp.inputs['From Max'].default_value=.8; ramp.inputs['To Min'].default_value=0; ramp.inputs['To Max'].default_value=1
    l.new(bw.outputs[0],ramp.inputs['Value'])
    power = node('ShaderNodeMath','EMISSION STRENGTH',-130,-160); power.operation='MULTIPLY'; power.inputs[1].default_value=4.0; l.new(ramp.outputs[0],power.inputs[0])
    light_emit = node('ShaderNodeEmission','Bright pixels illuminate the scene',110,-180); l.new(tex.outputs['Color'],light_emit.inputs['Color']); l.new(power.outputs[0],light_emit.inputs['Strength'])
    photo_emit = node('ShaderNodeEmission','Preserve original photo for camera',110,420); l.new(tex.outputs['Color'],photo_emit.inputs['Color']); photo_emit.inputs['Strength'].default_value=1
    # A subdued diffuse term allows visible bounce lighting without replacing the baked image.
    scale = node('ShaderNodeVectorMath','Subtle bounce response',-360,150); scale.operation='SCALE'; scale.inputs['Scale'].default_value=.22; l.new(tex.outputs['Color'],scale.inputs[0])
    diff = node('ShaderNodeBsdfDiffuse','Approximate diffuse surface',110,150); l.new(scale.outputs['Vector'],diff.inputs['Color']); diff.inputs['Roughness'].default_value=.5
    cam_add = node('ShaderNodeAddShader','Photo + subtle bounce',350,400); l.new(photo_emit.outputs[0],cam_add.inputs[0]); l.new(diff.outputs[0],cam_add.inputs[1])
    other_add = node('ShaderNodeAddShader','Selective emitter + bounce',350,-120); l.new(light_emit.outputs[0],other_add.inputs[0]); l.new(diff.outputs[0],other_add.inputs[1])
    ray = node('ShaderNodeLightPath','Separate camera appearance from emission',350,710)
    mix = node('ShaderNodeMixShader','Camera / lighting rays',600,240); l.new(ray.outputs['Is Camera Ray'],mix.inputs[0]); l.new(other_add.outputs[0],mix.inputs[1]); l.new(cam_add.outputs[0],mix.inputs[2])
    out = node('ShaderNodeOutputMaterial','',840,240); l.new(mix.outputs[0],out.inputs['Surface'])
    # Enclose the visible photo relief and the air between it and the camera.
    coords = obj.bound_box
    mins = [min(v[i] for v in coords) for i in range(3)]; maxs = [max(v[i] for v in coords) for i in range(3)]
    lo = (mins[0]-.6, mins[1]-.6, mins[2]-.3); hi = (maxs[0]+.6,maxs[1]+.6,-.10)
    bpy.ops.mesh.primitive_cube_add(size=2, location=tuple((a+b)/2 for a,b in zip(lo,hi)))
    fog = bpy.context.object; fog.name='ATMOSPHERE - volume scatter'; fog.scale=tuple((b-a)/2 for a,b in zip(lo,hi)); bpy.ops.object.transform_apply(location=False,rotation=False,scale=True)
    fog.display_type='WIRE'
    volmat = bpy.data.materials.new('Atmosphere - adjustable haze'); volmat.use_nodes=True
    vn=volmat.node_tree.nodes; vl=volmat.node_tree.links; vn.clear()
    scatter=vn.new('ShaderNodeVolumeScatter'); scatter.label='HAZE DENSITY'; scatter.location=(-240,0); scatter.inputs['Density'].default_value=.035; scatter.inputs['Anisotropy'].default_value=0.0
    vout=vn.new('ShaderNodeOutputMaterial'); vout.location=(60,0); vl.new(scatter.outputs[0],vout.inputs['Volume']); fog.data.materials.append(volmat)
    scene.render.engine='CYCLES'; scene.cycles.device='CPU'; scene.cycles.samples=24; scene.cycles.use_denoising=True; scene.cycles.max_bounces=6; scene.cycles.volume_bounces=2
    scene.render.resolution_percentage=10
    scene.cycles.samples=8
    scene.render.image_settings.file_format='PNG'; scene.render.image_settings.color_mode='RGB'; scene.render.image_settings.color_depth='8'
    scene.view_settings.view_transform='Standard'
    make_bloom_tree(scene)


def make_bloom_tree(scene, photo=None):
    tree = bpy.data.node_groups.new('Dreamy - triple Bloom', 'CompositorNodeTree')
    tree.interface.new_socket(name='Image', in_out='OUTPUT', socket_type='NodeSocketColor')
    source = tree.nodes.new('CompositorNodeImage' if photo else 'CompositorNodeRLayers')
    source.location = (-540, 0)
    if photo:
        source.image = photo
    image = source.outputs['Image']
    for index, (threshold, strength, size, tint) in enumerate([
        (.05, .22, .5, (.88, .94, 1, 1)),
        (.12, .24, 1., (.90, .96, 1, 1)),
        (.30, .16, .92, (.25, .85, 1, 1)),
    ], 1):
        glare = tree.nodes.new('CompositorNodeGlare')
        glare.label = f'Bloom {index}'
        glare.location = (-250 + (index-1)*240, 0)
        for key, value in [('Type', 'Bloom'), ('Quality', 'High'), ('Threshold', threshold),
                           ('Smoothness', .1), ('Strength', strength), ('Size', size),
                           ('Saturation', 1.), ('Tint', tint)]:
            glare.inputs[key].default_value = value
        tree.links.new(image, glare.inputs['Image'])
        image = glare.outputs['Image']
    output = tree.nodes.new('NodeGroupOutput')
    output.location = (540, 0)
    tree.links.new(image, output.inputs['Image'])
    if photo:
        viewer = tree.nodes.new('CompositorNodeViewer')
        viewer.location = (540, -180)
        tree.links.new(image, viewer.inputs['Image'])
        tree.nodes.active = viewer
    scene.compositing_node_group = tree
