import math
import os
import tempfile
from datetime import datetime

import bpy
import blf
from bpy.types import Operator, Panel, PropertyGroup
from bpy_extras.view3d_utils import location_3d_to_region_2d
from mathutils import Vector

LUX_SENSOR_TAG = 'lux_sensor_probe'


def is_lux_probe(obj):
    return bool(obj and obj.type == 'EMPTY' and obj.get(LUX_SENSOR_TAG, False))


def get_lux_probes(context, only_selected=False):
    objs = context.selected_objects if only_selected else context.scene.objects
    return [obj for obj in objs if is_lux_probe(obj)]


def _tag_view3d_redraw():
    wm = bpy.context.window_manager
    for window in wm.windows:
        for area in window.screen.areas:
            if area.type == 'VIEW_3D':
                area.tag_redraw()


def _snapshot_measurement_visibility(scene, keep_objects):
    state = {}
    keep_ids = {obj.as_pointer() for obj in keep_objects if obj is not None}

    for obj in scene.objects:
        if obj.as_pointer() in keep_ids:
            continue

        obj_state = {
            'hide_render': obj.hide_render,
        }

        for attr in (
            'visible_camera',
            'visible_diffuse',
            'visible_glossy',
            'visible_transmission',
            'visible_volume_scatter',
            'visible_shadow',
        ):
            if hasattr(obj, attr):
                obj_state[attr] = getattr(obj, attr)

        state[obj.name_full] = obj_state

        if obj.type == 'LIGHT':
            continue

        obj.hide_render = True
        if hasattr(obj, 'visible_camera'):
            obj.visible_camera = False
        if hasattr(obj, 'visible_diffuse'):
            obj.visible_diffuse = False
        if hasattr(obj, 'visible_glossy'):
            obj.visible_glossy = False
        if hasattr(obj, 'visible_transmission'):
            obj.visible_transmission = False
        if hasattr(obj, 'visible_volume_scatter'):
            obj.visible_volume_scatter = False
        if hasattr(obj, 'visible_shadow'):
            obj.visible_shadow = False

    return state


def _restore_measurement_visibility(scene, state):
    for obj_name, obj_state in state.items():
        obj = scene.objects.get(obj_name)
        if obj is None:
            continue

        obj.hide_render = obj_state['hide_render']
        for attr, value in obj_state.items():
            if attr == 'hide_render':
                continue
            if hasattr(obj, attr):
                setattr(obj, attr, value)


def _create_probe_plane(scene, probe):
    settings = probe.lux_probe_settings
    half = max(settings.probe_size_m * 0.5, 0.0005)

    mesh = bpy.data.meshes.new('_LuxProbeTempMesh')
    mesh.from_pydata(
        [
            (-half, -half, 0.0),
            (half, -half, 0.0),
            (half, half, 0.0),
            (-half, half, 0.0),
        ],
        [],
        [(0, 1, 2, 3)],
    )
    mesh.update()

    plane = bpy.data.objects.new('_LuxProbeTempPlane', mesh)
    scene.collection.objects.link(plane)
    plane.matrix_world = probe.matrix_world.copy()

    mat = bpy.data.materials.new('_LuxProbeTempMat')
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    nodes.clear()
    out_node = nodes.new('ShaderNodeOutputMaterial')
    diff_node = nodes.new('ShaderNodeBsdfDiffuse')
    diff_node.inputs['Color'].default_value = (1.0, 1.0, 1.0, 1.0)
    diff_node.inputs['Roughness'].default_value = 1.0
    links.new(diff_node.outputs['BSDF'], out_node.inputs['Surface'])

    plane.data.materials.append(mat)
    return plane, mesh, mat


def _create_probe_camera(scene, probe):
    settings = probe.lux_probe_settings
    cam_data = bpy.data.cameras.new('_LuxProbeTempCamData')
    cam_data.type = 'ORTHO'
    cam_data.ortho_scale = max(settings.probe_size_m * 1.2, 0.01)

    cam_obj = bpy.data.objects.new('_LuxProbeTempCam', cam_data)
    scene.collection.objects.link(cam_obj)
    cam_obj.matrix_world = probe.matrix_world.copy()

    normal = probe.matrix_world.to_3x3() @ Vector((0.0, 0.0, 1.0))
    normal.normalize()
    distance = max(settings.probe_size_m * 2.0, 0.05)
    cam_obj.location = probe.matrix_world.translation + normal * distance
    return cam_obj, cam_data


def _find_output_socket(node, candidates):
    for name in candidates:
        socket = node.outputs.get(name)
        if socket is not None:
            return socket

    normalized_candidates = {name.lower().replace(' ', '').replace('_', '') for name in candidates}
    for socket in node.outputs:
        socket_name = socket.name.lower().replace(' ', '').replace('_', '')
        if socket_name in normalized_candidates:
            return socket
    return None


def _resolve_compositor_scene(scene):
    candidates = [scene]

    original_scene = getattr(scene, 'original', None)
    if original_scene is not None and original_scene not in candidates:
        candidates.append(original_scene)

    scene_name = getattr(scene, 'name', None)
    if scene_name:
        main_scene = bpy.data.scenes.get(scene_name)
        if main_scene is not None and main_scene not in candidates:
            candidates.append(main_scene)

    for candidate in candidates:
        if candidate is None:
            continue
        if hasattr(candidate, 'use_nodes') and hasattr(candidate, 'node_tree'):
            return candidate

    return None


def _resolve_render_scene(scene):
    candidates = []

    scene_name = getattr(scene, 'name', None)
    if scene_name:
        main_scene = bpy.data.scenes.get(scene_name)
        if main_scene is not None:
            candidates.append(main_scene)

    original_scene = getattr(scene, 'original', None)
    if original_scene is not None and original_scene not in candidates:
        candidates.append(original_scene)

    if scene not in candidates:
        candidates.append(scene)

    for candidate in candidates:
        if candidate is not None and hasattr(candidate, 'render') and hasattr(candidate, 'collection'):
            return candidate

    return scene


def _ensure_scene_node_tree(scene):
    compositor_scene = _resolve_compositor_scene(scene)
    if compositor_scene is None:
        raise RuntimeError('No compositor-capable Scene data-block was found. Blender 5.1 alpha may be exposing a runtime Scene without compositor RNA.')

    compositor_scene.use_nodes = True
    node_tree = getattr(compositor_scene, 'node_tree', None)
    if node_tree is None:
        raise RuntimeError('Scene compositor node tree is unavailable in this Blender session.')
    return compositor_scene, node_tree


def _setup_temp_compositor(scene, mode):
    compositor_scene, node_tree = _ensure_scene_node_tree(scene)
    nodes = node_tree.nodes
    links = node_tree.links

    old_active_name = nodes.active.name if nodes.active else None

    rlayers = nodes.new('CompositorNodeRLayers')
    viewer = nodes.new('CompositorNodeViewer')
    viewer.use_alpha = False

    rlayers.name = '_LuxProbe_RLayers'
    viewer.name = '_LuxProbe_Viewer'

    link_mode = mode
    direct_socket = _find_output_socket(rlayers, ['Diffuse Direct', 'DiffDir', 'DiffuseDir'])

    if mode == 'DIRECT_ONLY' and direct_socket is None:
        nodes.remove(viewer)
        nodes.remove(rlayers)
        return None, None, old_active_name, None

    if direct_socket is not None:
        links.new(direct_socket, viewer.inputs['Image'])
    else:
        combined_socket = _find_output_socket(rlayers, ['Image', 'Combined'])
        if combined_socket is None:
            nodes.remove(viewer)
            nodes.remove(rlayers)
            return None, None, old_active_name, None
        links.new(combined_socket, viewer.inputs['Image'])
        link_mode = 'COMBINED_FALLBACK'

    nodes.active = viewer
    return compositor_scene, rlayers, viewer, old_active_name, link_mode


def _cleanup_temp_compositor(compositor_scene, rlayers, viewer, old_active_name):
    if compositor_scene is None:
        return

    node_tree = getattr(compositor_scene, 'node_tree', None)
    if not getattr(compositor_scene, 'use_nodes', False) or node_tree is None:
        return

    nodes = node_tree.nodes
    if old_active_name:
        prev_node = nodes.get(old_active_name)
        if prev_node is not None:
            nodes.active = prev_node

    for node in (viewer, rlayers):
        try:
            if node is not None and getattr(node, "id_data", None) == node_tree:
                nodes.remove(node)
        except (ReferenceError, RuntimeError):
            pass


def _calculate_luminance_avg(image):
    pixels = image.pixels[:]
    if not pixels:
        return 0.0

    acc = 0.0
    count = 0
    for i in range(0, len(pixels), 4):
        r = pixels[i]
        g = pixels[i + 1]
        b = pixels[i + 2]
        acc += (0.2126 * r) + (0.7152 * g) + (0.0722 * b)
        count += 1

    return acc / count if count else 0.0


def _render_scene_to_temp_image(render_scene):
    render = render_scene.render
    image_settings = render.image_settings

    state = {
        'filepath': render.filepath,
        'use_file_extension': render.use_file_extension,
        'file_format': image_settings.file_format,
        'color_mode': image_settings.color_mode,
        'color_depth': image_settings.color_depth,
        'exr_codec': getattr(image_settings, 'exr_codec', None),
    }

    try:
        with tempfile.TemporaryDirectory(prefix='lux_sensor_') as tempdir:
            filepath_no_ext = os.path.join(tempdir, 'lux_probe')
            filepath = bpy.path.ensure_ext(filepath_no_ext, '.exr')
            render.filepath = filepath_no_ext
            render.use_file_extension = True
            image_settings.file_format = 'OPEN_EXR'
            image_settings.color_mode = 'RGB'
            image_settings.color_depth = '32'
            if hasattr(image_settings, 'exr_codec'):
                image_settings.exr_codec = 'ZIP'

            bpy.ops.render.render(write_still=True, use_viewport=False, scene=render_scene.name)

            image = bpy.data.images.load(filepath, check_existing=False)
            try:
                return _calculate_luminance_avg(image)
            finally:
                bpy.data.images.remove(image)
    finally:
        render.filepath = state['filepath']
        render.use_file_extension = state['use_file_extension']
        image_settings.file_format = state['file_format']
        image_settings.color_mode = state['color_mode']
        image_settings.color_depth = state['color_depth']
        if state['exr_codec'] is not None:
            image_settings.exr_codec = state['exr_codec']


def _get_viewer_image_after_render(existing_viewer_image_names):
    # Blender writes viewer output to an image datablock named like "Viewer Node".
    candidate_names = [img.name for img in bpy.data.images if img.name.startswith('Viewer Node')]
    new_names = [name for name in candidate_names if name not in existing_viewer_image_names]

    for name in new_names + candidate_names:
        img = bpy.data.images.get(name)
        if img is not None and len(img.pixels) > 0:
            return img
    return None


def measure_probe_lux(context, probe):
    settings = probe.lux_probe_settings
    if not settings.enabled:
        return None, 'DISABLED', 'Probe is disabled.'

    scene = context.scene
    render_scene = _resolve_render_scene(scene)
    render_view_layer = render_scene.view_layers.get(context.view_layer.name)
    if render_view_layer is None:
        render_view_layer = render_scene.view_layers[0]
    resolved_compositor_scene = _resolve_compositor_scene(render_scene)

    state = {
        'engine': render_scene.render.engine,
        'res_x': render_scene.render.resolution_x,
        'res_y': render_scene.render.resolution_y,
        'res_pct': render_scene.render.resolution_percentage,
        'samples': getattr(render_scene.cycles, 'samples', None),
        'camera': render_scene.camera,
        'use_nodes': render_scene.use_nodes,
        'compositor_use_nodes': getattr(resolved_compositor_scene, 'use_nodes', render_scene.use_nodes) if resolved_compositor_scene is not None else render_scene.use_nodes,
        'pass_diffuse_direct': getattr(render_view_layer, 'use_pass_diffuse_direct', None),
    }

    plane = mesh = mat = cam_obj = cam_data = None
    rlayers = viewer = old_active_name = None
    compositor_scene = resolved_compositor_scene
    visibility_state = {}
    mode_used = settings.mode

    try:
        plane, mesh, mat = _create_probe_plane(render_scene, probe)
        cam_obj, cam_data = _create_probe_camera(render_scene, probe)
        visibility_state = _snapshot_measurement_visibility(
            render_scene,
            keep_objects=(plane, cam_obj),
        )

        render_scene.render.engine = 'CYCLES'
        render_scene.render.resolution_x = settings.resolution
        render_scene.render.resolution_y = settings.resolution
        render_scene.render.resolution_percentage = 100
        if state['samples'] is not None:
            render_scene.cycles.samples = settings.samples

        render_scene.camera = cam_obj

        if hasattr(render_view_layer, 'use_pass_diffuse_direct'):
            render_view_layer.use_pass_diffuse_direct = True

        if compositor_scene is not None:
            compositor_scene, rlayers, viewer, old_active_name, linked_mode = _setup_temp_compositor(render_scene, settings.mode)
            if linked_mode is not None:
                mode_used = linked_mode
                existing_viewer_images = {img.name for img in bpy.data.images if img.name.startswith('Viewer Node')}
                bpy.ops.render.render(write_still=False, use_viewport=False, scene=render_scene.name)

                viewer_image = _get_viewer_image_after_render(existing_viewer_images)
                if viewer_image is not None:
                    luminance = _calculate_luminance_avg(viewer_image)
                else:
                    luminance = _render_scene_to_temp_image(render_scene)
                    mode_used = 'COMBINED_RENDER_FALLBACK'
            else:
                luminance = _render_scene_to_temp_image(render_scene)
                mode_used = 'COMBINED_RENDER_FALLBACK'
        else:
            luminance = _render_scene_to_temp_image(render_scene)
            mode_used = 'COMBINED_RENDER_FALLBACK'

        irradiance_w_m2 = math.pi * luminance
        lux = irradiance_w_m2 * settings.efficacy_lm_per_w

        settings.lux_last_value = lux
        settings.lux_last_time = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        settings.lux_last_mode = mode_used

        return lux, mode_used, None

    finally:
        _cleanup_temp_compositor(compositor_scene, rlayers, viewer, old_active_name)
        _restore_measurement_visibility(render_scene, visibility_state)

        if cam_obj is not None:
            bpy.data.objects.remove(cam_obj, do_unlink=True)
        if cam_data is not None:
            bpy.data.cameras.remove(cam_data, do_unlink=True)
        if plane is not None:
            bpy.data.objects.remove(plane, do_unlink=True)
        if mesh is not None:
            bpy.data.meshes.remove(mesh, do_unlink=True)
        if mat is not None:
            bpy.data.materials.remove(mat, do_unlink=True)

        render_scene.render.engine = state['engine']
        render_scene.render.resolution_x = state['res_x']
        render_scene.render.resolution_y = state['res_y']
        render_scene.render.resolution_percentage = state['res_pct']
        if state['samples'] is not None:
            render_scene.cycles.samples = state['samples']
        render_scene.camera = state['camera']
        render_scene.use_nodes = state['use_nodes']
        if compositor_scene is not None:
            compositor_scene.use_nodes = state['compositor_use_nodes']
        if state['pass_diffuse_direct'] is not None and hasattr(render_view_layer, 'use_pass_diffuse_direct'):
            render_view_layer.use_pass_diffuse_direct = state['pass_diffuse_direct']

        _tag_view3d_redraw()


class LuxProbeSettings(PropertyGroup):
    enabled: bpy.props.BoolProperty(
        name='Enabled',
        default=True,
    )
    efficacy_lm_per_w: bpy.props.FloatProperty(
        name='Efficacy (lm/W)',
        description='Conversion factor from irradiance W/m^2 to illuminance lux',
        default=380.0,
        min=50.0,
        max=683.0,
    )
    probe_size_m: bpy.props.FloatProperty(
        name='Probe Size (m)',
        default=0.01,
        min=0.001,
        max=1.0,
        subtype='DISTANCE',
    )
    samples: bpy.props.IntProperty(
        name='Samples',
        default=64,
        min=1,
        max=4096,
    )
    resolution: bpy.props.IntProperty(
        name='Resolution',
        default=64,
        min=16,
        max=512,
    )
    mode: bpy.props.EnumProperty(
        name='Mode',
        items=[
            ('DIRECT_ONLY', 'Direct Only', 'Measure diffuse direct pass only'),
            ('COMBINED_FALLBACK', 'Combined Fallback', 'Fallback to combined pass if direct pass is unavailable'),
        ],
        default='DIRECT_ONLY',
    )
    show_overlay: bpy.props.BoolProperty(
        name='Show Overlay',
        default=True,
    )
    lux_last_value: bpy.props.FloatProperty(
        name='Last Lux',
        default=0.0,
        precision=3,
    )
    lux_last_time: bpy.props.StringProperty(
        name='Last Measured',
        default='',
    )
    lux_last_mode: bpy.props.StringProperty(
        name='Last Mode',
        default='',
    )


class LUXSENSOR_OT_add_lux_probe(Operator):
    bl_idname = 'lux_sensor.add_lux_probe'
    bl_label = 'Add Lux Probe'
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT'

    def execute(self, context):
        bpy.ops.object.empty_add(type='PLAIN_AXES', location=context.scene.cursor.location)
        probe = context.object
        probe.name = 'Lux Probe'
        probe.empty_display_size = 0.1
        probe[LUX_SENSOR_TAG] = True
        self.report({'INFO'}, f'Created Lux Probe: {probe.name}')
        return {'FINISHED'}


class LUXSENSOR_OT_measure_lux_selected(Operator):
    bl_idname = 'lux_sensor.measure_lux_selected'
    bl_label = 'Measure Lux (Selected)'
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT'

    def execute(self, context):
        probes = get_lux_probes(context, only_selected=True)
        if not probes:
            self.report({'ERROR'}, 'Select at least one Lux Probe.')
            return {'CANCELLED'}

        measured = 0
        for probe in probes:
            try:
                lux, mode_used, err = measure_probe_lux(context, probe)
            except Exception as exc:
                self.report({'ERROR'}, f'{probe.name}: measurement failed ({exc})')
                continue

            if err is not None:
                self.report({'INFO'}, f'{probe.name}: {err}')
                continue

            measured += 1
            self.report({'INFO'}, f'{probe.name}: {lux:.2f} lux ({mode_used})')

        if measured == 0:
            return {'CANCELLED'}
        return {'FINISHED'}


class LUXSENSOR_OT_measure_lux_all(Operator):
    bl_idname = 'lux_sensor.measure_lux_all'
    bl_label = 'Measure All Probes'
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT'

    def execute(self, context):
        probes = get_lux_probes(context, only_selected=False)
        if not probes:
            self.report({'ERROR'}, 'No Lux Probes found in scene.')
            return {'CANCELLED'}

        measured = 0
        failed = 0
        for probe in probes:
            try:
                lux, mode_used, err = measure_probe_lux(context, probe)
            except Exception as exc:
                failed += 1
                self.report({'ERROR'}, f'{probe.name}: measurement failed ({exc})')
                continue

            if err is not None:
                self.report({'INFO'}, f'{probe.name}: {err}')
                continue

            measured += 1
            self.report({'INFO'}, f'{probe.name}: {lux:.2f} lux ({mode_used})')

        if measured == 0:
            return {'CANCELLED'}

        self.report({'INFO'}, f'Measured {measured} probes, {failed} failed.')
        return {'FINISHED'}


class LUXSENSOR_PT_lux_sensor(Panel):
    bl_idname = 'OBJECT_PT_lux_sensor'
    bl_label = 'Lux Sensor'
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'Lux Sensor'

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False

        row = layout.row(align=True)
        row.operator('lux_sensor.add_lux_probe', icon='EMPTY_AXIS')

        row = layout.row(align=True)
        row.operator('lux_sensor.measure_lux_selected', icon='LIGHT')
        row.operator('lux_sensor.measure_lux_all', icon='OUTLINER_OB_LIGHT')

        selected = get_lux_probes(context, only_selected=True)
        if len(selected) == 1:
            probe = selected[0]
            settings = probe.lux_probe_settings

            layout.separator()
            layout.label(text=f'Active Probe: {probe.name}')

            box = layout.box()
            box.prop(settings, 'enabled')
            box.prop(settings, 'mode')
            box.prop(settings, 'efficacy_lm_per_w')
            box.prop(settings, 'probe_size_m')
            box.prop(settings, 'samples')
            box.prop(settings, 'resolution')
            box.prop(settings, 'show_overlay')

            result_box = layout.box()
            result_box.label(text=f'Last Lux: {settings.lux_last_value:.2f}')
            result_box.label(text=f'Last Mode: {settings.lux_last_mode or "-"}')
            result_box.label(text=f'Last Time: {settings.lux_last_time or "-"}')
        elif len(selected) > 1:
            layout.separator()
            layout.label(text=f'{len(selected)} Lux Probes selected.')
        else:
            total = len(get_lux_probes(context, only_selected=False))
            layout.separator()
            layout.label(text=f'Lux Probes in scene: {total}')


_draw_handle = None


def _draw_text_with_outline(font_id, x, y, text):
    # Black outline first (8 directions), then white foreground text.
    blf.color(font_id, 0.0, 0.0, 0.0, 1.0)
    for ox, oy in (
        (-1, -1), (0, -1), (1, -1),
        (-1, 0),           (1, 0),
        (-1, 1),  (0, 1),  (1, 1),
    ):
        blf.position(font_id, x + ox, y + oy, 0)
        blf.draw(font_id, text)

    blf.color(font_id, 1.0, 1.0, 1.0, 1.0)
    blf.position(font_id, x, y, 0)
    blf.draw(font_id, text)


def _draw_lux_overlay():
    context = bpy.context
    if context is None or context.region is None or context.region_data is None:
        return

    region = context.region
    rv3d = context.region_data

    font_id = 0
    try:
        blf.size(font_id, 16)
    except TypeError:
        blf.size(font_id, 16, 72)

    for obj in context.visible_objects:
        if not is_lux_probe(obj):
            continue

        settings = obj.lux_probe_settings
        if not settings.enabled or not settings.show_overlay:
            continue
        if not settings.lux_last_time:
            continue

        pos = location_3d_to_region_2d(region, rv3d, obj.matrix_world.translation)
        if pos is None:
            continue

        _draw_text_with_outline(font_id, pos.x + 12, pos.y + 8, f'{settings.lux_last_value:.1f} lx')


classes = (
    LuxProbeSettings,
    LUXSENSOR_OT_add_lux_probe,
    LUXSENSOR_OT_measure_lux_selected,
    LUXSENSOR_OT_measure_lux_all,
    LUXSENSOR_PT_lux_sensor,
)


def register():
    global _draw_handle

    for cls in classes:
        bpy.utils.register_class(cls)

    bpy.types.Object.lux_probe_settings = bpy.props.PointerProperty(type=LuxProbeSettings)

    if _draw_handle is None:
        _draw_handle = bpy.types.SpaceView3D.draw_handler_add(
            _draw_lux_overlay,
            (),
            'WINDOW',
            'POST_PIXEL',
        )


def unregister():
    global _draw_handle

    if _draw_handle is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_draw_handle, 'WINDOW')
        _draw_handle = None

    if hasattr(bpy.types.Object, 'lux_probe_settings'):
        del bpy.types.Object.lux_probe_settings

    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
