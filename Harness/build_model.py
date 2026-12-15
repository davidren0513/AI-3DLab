#!/usr/bin/env python3
"""Build real CAD/Blender artifacts; dimensions are mm, GLB and Blender use metres."""
from __future__ import annotations
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _export_glb_from_stl(stl_path, glb_path):
    import trimesh
    mesh = trimesh.load(stl_path, force='mesh')
    presentation = mesh.copy()
    presentation.apply_scale(0.001)
    # STL/CAD is Z-up; glTF viewers and Blender's importer expect Y-up.
    presentation.apply_transform(trimesh.transformations.rotation_matrix(-math.pi / 2, [1, 0, 0]))
    presentation.export(glb_path)
    return mesh


def _core_mesh_checks(mesh):
    import numpy as np
    return {
        'finite': bool(np.isfinite(mesh.vertices).all()),
        'watertight': bool(mesh.is_watertight),
        'consistent_winding': bool(mesh.is_winding_consistent),
        'positive_volume': bool(mesh.volume > 0),
        'nonzero_dimensions': bool((mesh.extents > 0).all()),
    }


def _repair_mesh_in_blender(args):
    import bpy
    import bmesh
    bpy.ops.object.select_all(action='SELECT')
    bpy.ops.object.delete(use_global=False)
    bpy.ops.wm.stl_import(filepath=str(args.input))
    meshes = [o for o in bpy.context.scene.objects if o.type == 'MESH']
    if not meshes:
        raise ValueError('No mesh imported for repair')
    bpy.ops.object.select_all(action='DESELECT')
    for obj in meshes:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = meshes[0]
    if len(meshes) > 1:
        bpy.ops.object.join()
    obj = bpy.context.active_object

    mode = (args.repair_mode or 'bmesh').strip().lower()
    if mode == 'bmesh':
        bm = bmesh.new()
        bm.from_mesh(obj.data)
        bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-4)
        bmesh.ops.dissolve_degenerate(bm, edges=bm.edges, dist=1e-5)
        loose_verts = [v for v in bm.verts if not v.link_faces]
        if loose_verts:
            bmesh.ops.delete(bm, geom=loose_verts, context='VERTS')
        boundary_edges = [e for e in bm.edges if e.is_boundary]
        if boundary_edges:
            bmesh.ops.holes_fill(bm, edges=boundary_edges, sides=16)
        non_manifold = [e for e in bm.edges if not e.is_manifold]
        if non_manifold:
            bmesh.ops.holes_fill(bm, edges=non_manifold, sides=16)
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        bm.to_mesh(obj.data)
        bm.free()
        obj.data.update()
    elif mode == 'voxel':
        bm = bmesh.new()
        bm.from_mesh(obj.data)
        bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-4)
        boundary_edges = [e for e in bm.edges if e.is_boundary]
        if boundary_edges:
            bmesh.ops.holes_fill(bm, edges=boundary_edges, sides=16)
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        bm.to_mesh(obj.data)
        bm.free()
        obj.data.update()
        dims = obj.dimensions
        max_dim = max(float(dims.x), float(dims.y), float(dims.z), 1.0)
        voxel = max(max_dim / 200.0, 0.05)
        mod = obj.modifiers.new(name='PrintLabVoxelRepair', type='REMESH')
        mod.mode = 'VOXEL'
        mod.voxel_size = voxel
        mod.use_smooth_shade = False
        bpy.ops.object.modifier_apply(modifier=mod.name)
        bm = bmesh.new()
        bm.from_mesh(obj.data)
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        bm.to_mesh(obj.data)
        bm.free()
        obj.data.update()
    else:
        raise ValueError(f'Unknown repair mode: {mode}')

    bpy.ops.wm.stl_export(filepath=str(args.output), export_selected_objects=True)


def _try_auto_repair_stl(stl_path, blender, original_mesh, original_checks):
    """Attempt automatic watertight/manifold repair in Blender when initial STL checks fail.

    Stage 1 ('bmesh'): Lossless topological cleanup (weld micro-seams <= 0.0001mm,
    dissolve degenerate sliver triangles, fill small boundary holes, unify normals).
    Preserves exact CAD dimensions and sharp edges.
    Stage 2 ('voxel'): Adaptive voxel remesh fallback only if Stage 1 still fails
    watertight/winding checks, guarded by dimension and volume drift checks.
    """
    if all(original_checks.values()):
        return {'applied': False}, original_mesh, original_checks

    import numpy as np
    import trimesh

    orig_extents = np.array(original_mesh.extents, dtype=float)
    max_dim = float(np.max(orig_extents)) if len(orig_extents) == 3 else 0.0
    orig_vol = float(original_mesh.volume) if np.isfinite(original_mesh.volume) else 0.0
    if max_dim <= 0 or not np.isfinite(max_dim):
        return {'applied': False, 'attempted': [], 'original_checks': original_checks}, original_mesh, original_checks

    stages = [
        ('bmesh', 'blender_bmesh_clean', '无损拓扑清理与补洞', max(0.5, max_dim * 0.02), (0.85, 1.15)),
        ('voxel', 'blender_voxel_remesh', '体素重建流形修复', max(1.0, max_dim * 0.05), (0.75, 1.25)),
    ]
    attempted = []
    with tempfile.TemporaryDirectory(prefix='printlab-repair-') as td:
        tmp = Path(td)
        orig_copy = tmp / 'orig.stl'
        shutil.copy2(stl_path, orig_copy)
        for mode, method_id, label, max_dim_drift, (vol_lo, vol_hi) in stages:
            attempted.append(method_id)
            cand_stl = tmp / f'repaired_{mode}.stl'
            cmd = [
                blender, '--background', '--factory-startup', '--python-exit-code', '1',
                '--python', str(Path(__file__).resolve()), '--',
                '--worker', 'repair', '--repair-mode', mode,
                '--input', str(orig_copy), '--output', str(cand_stl),
            ]
            run = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
            if run.returncode != 0 or not cand_stl.is_file():
                continue
            try:
                cand_mesh = trimesh.load(cand_stl, force='mesh')
            except Exception:
                continue
            cand_checks = _core_mesh_checks(cand_mesh)
            if not all(cand_checks.values()):
                continue
            cand_extents = np.array(cand_mesh.extents, dtype=float)
            dim_drift = float(np.max(np.abs(cand_extents - orig_extents)))
            if not np.isfinite(dim_drift) or dim_drift > max_dim_drift:
                continue
            cand_vol = float(cand_mesh.volume)
            bbox_vol = float(np.prod(cand_extents)) if len(cand_extents) == 3 else 0.0
            if not np.isfinite(cand_vol) or cand_vol <= 0:
                continue
            if mode == 'voxel' and len(cand_mesh.faces) > 600_000:
                continue
            if bbox_vol > 0 and cand_vol > bbox_vol * 1.05:
                continue
            if mode == 'voxel' and orig_vol > 0 and cand_vol < orig_vol * 0.05:
                continue
            if original_checks.get('watertight') and orig_vol > 0:
                ratio = cand_vol / orig_vol
                if not (vol_lo <= ratio <= vol_hi):
                    continue
            shutil.copy2(cand_stl, stl_path)
            return (
                {
                    'applied': True,
                    'method': method_id,
                    'label': label,
                    'original_checks': dict(original_checks),
                    'original_faces': int(len(original_mesh.faces)),
                    'repaired_faces': int(len(cand_mesh.faces)),
                    'max_dimension_drift_mm': round(dim_drift, 4),
                },
                cand_mesh,
                cand_checks,
            )

    return (
        {
            'applied': False,
            'attempted': attempted,
            'original_checks': dict(original_checks),
        },
        original_mesh,
        original_checks,
    )


def blender_worker(args):
    import bpy
    from mathutils import Vector
    bpy.ops.object.select_all(action='SELECT')
    bpy.ops.object.delete(use_global=False)
    out = Path(args.output)
    if args.worker == 'build':
        namespace = runpy.run_path(args.source)
        params = json.loads(Path(args.params).read_text(encoding="utf-8"))
        result = namespace['build'](params)
        objects = [result] if isinstance(result, bpy.types.Object) else list(result)
        bpy.ops.object.select_all(action='DESELECT')
        for obj in objects:
            obj.select_set(True)
        bpy.context.view_layer.objects.active = objects[0]
        bpy.ops.wm.save_as_mainfile(filepath=str(Path(args.source).parent / 'model.blend'))
        bpy.ops.wm.stl_export(filepath=str(out / 'model.stl'), export_selected_objects=True,
                              global_scale=1000.0, apply_modifiers=True)
        bpy.ops.export_scene.gltf(filepath=str(out / 'model.glb'), export_format='GLB',
                                  use_selection=True, export_apply=True)
    else:
        bpy.ops.import_scene.gltf(filepath=str(out / 'model.glb'))
    meshes = [o for o in bpy.context.scene.objects if o.type == 'MESH']
    if not meshes:
        raise ValueError('No mesh to render')
    points = [o.matrix_world @ Vector(c) for o in meshes for c in o.bound_box]
    low = Vector(tuple(min(p[i] for p in points) for i in range(3)))
    high = Vector(tuple(max(p[i] for p in points) for i in range(3)))
    centre = (low + high) / 2
    extent = max(high - low)
    mat = bpy.data.materials.new('PrintLab warm clay')
    mat.diffuse_color = (0.53, 0.61, 0.53, 1)
    for obj in meshes:
        obj.data.materials.clear()
        obj.data.materials.append(mat)
    scene = bpy.context.scene
    scene.render.engine = 'BLENDER_WORKBENCH'
    scene.display.shading.light = 'STUDIO'
    scene.display.shading.studiolight_rotate_z = 0.35
    scene.display.shading.color_type = 'MATERIAL'
    scene.display.shading.show_shadows = True
    scene.display.shading.show_cavity = True
    scene.display.shading.cavity_type = 'BOTH'
    scene.display.shading.background_type = 'WORLD'
    scene.world.color = (0.82, 0.81, 0.77)
    scene.render.resolution_x = 1200
    scene.render.resolution_y = 900
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = 'PNG'
    scene.render.film_transparent = False
    scene.view_settings.view_transform = 'Standard'
    cam_data = bpy.data.cameras.new('Preview camera')
    cam = bpy.data.objects.new('Preview camera', cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam
    cam_data.type = 'ORTHO'
    cam_data.ortho_scale = extent * 1.75
    preview = Path(args.preview)
    preview.mkdir(parents=True, exist_ok=True)
    for name, direction in [('cover', (1.5, -2, 1.6)), ('front', (0, -3, 0)),
                            ('right', (3, 0, 0)), ('top', (0, 0, 3))]:
        cam.location = centre + Vector(direction) * max(extent, 0.01)
        cam.rotation_euler = (centre - cam.location).to_track_quat('-Z', 'Y').to_euler()
        cam_data.clip_start = 0.00001
        cam_data.clip_end = 100
        scene.render.filepath = str(preview / (name + '.png'))
        bpy.ops.render.render(write_still=True)


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--project')
    p.add_argument('--revision', default='v001')
    p.add_argument('--engine', choices=['cadquery', 'blender'])
    p.add_argument('--worker', choices=['build', 'render', 'repair'])
    p.add_argument('--repair-mode', choices=['bmesh', 'voxel'], default='bmesh')
    p.add_argument('--input')
    p.add_argument('--source')
    p.add_argument('--params')
    p.add_argument('--output')
    p.add_argument('--preview')
    p.add_argument('--build-envelope', help='Parent-resolved device dimensional envelope as JSON')
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else sys.argv[1:]
    args = p.parse_args(argv)
    if args.worker == 'repair':
        _repair_mesh_in_blender(args)
        return
    if args.worker:
        blender_worker(args)
        return
    if not args.project or not args.engine or not __import__('re').fullmatch(r'v\d{3,}', args.revision):
        p.error('--project, --engine and a vNNN revision are required')
    root = Path(os.environ.get('PRINTLAB_ROOT', Path(__file__).resolve().parent.parent)).expanduser().resolve()
    project = Path(args.project).resolve()
    project.relative_to((root / 'Project').resolve())
    src = project / 'Design' / args.revision
    out = project / 'Exports' / args.revision
    preview = project / 'Preview' / args.revision
    existing_build_json = out / 'build.json'
    if existing_build_json.exists():
        try:
            existing_meta = json.loads(existing_build_json.read_text(encoding='utf-8'))
        except Exception:
            existing_meta = {}
        if existing_meta.get('verified') is not False:
            raise ValueError('Revision already built; create a new revision instead of overwriting')
    out.mkdir(parents=True, exist_ok=True)
    preview.mkdir(parents=True, exist_ok=True)
    config = json.loads((root / 'Runtime/config.json').read_text(encoding="utf-8"))
    blender = config.get('blender_path')
    if not blender or not Path(blender).is_file():
        raise ValueError('Blender is required for verified model previews')
    params = json.loads((src / 'params.json').read_text(encoding="utf-8"))
    inputs = {str(f.relative_to(src)): digest(f) for f in sorted(src.rglob('*'))
              if f.is_file() and f.suffix != '.blend' and '__pycache__' not in f.parts}
    version = {}
    repair_info = {'applied': False}
    if args.engine == 'cadquery':
        import cadquery as cq
        namespace = runpy.run_path(str(src / 'model.py'))
        model = namespace['build'](params)
        if not isinstance(model, (cq.Workplane, cq.Shape)):
            raise TypeError('CadQuery build(params) must return a Workplane or Shape')
        shape = model.val() if isinstance(model, cq.Workplane) else model
        if not shape.isValid():
            raise ValueError('Invalid CAD solid')
        cq.exporters.export(model, str(out / 'model.step'))
        try:
            bb = shape.BoundingBox()
            max_span = max(float(bb.xlen), float(bb.ylen), float(bb.zlen), 1.0)
            stl_tol = min(0.025, max(0.005, max_span / 1000.0))
        except Exception:
            stl_tol = 0.025
        cq.exporters.export(model, str(out / 'model.stl'), tolerance=stl_tol, angularTolerance=0.1)
        for name, direction in [('front',(0,-1,0)),('right',(1,0,0)),('top',(0,0,1))]:
            cq.exporters.export(model, str(preview / (name + '.svg')), opt={'projectionDir':direction,'showHidden':False})
        import trimesh
        stl_path = out / 'model.stl'
        mesh = trimesh.load(stl_path, force='mesh')
        initial_checks = _core_mesh_checks(mesh)
        if not all(initial_checks.values()):
            repair_info, mesh, _ = _try_auto_repair_stl(stl_path, blender, mesh, initial_checks)
        _export_glb_from_stl(stl_path, out / 'model.glb')
        version['cadquery'] = cq.__version__
        worker = 'render'
    else:
        worker = 'build'
    cmd = [blender, '--background', '--factory-startup', '--python-exit-code', '1',
           '--python', str(Path(__file__).resolve()), '--', '--worker', worker,
           '--source', str(src/'model.py'), '--params', str(src/'params.json'),
           '--output', str(out), '--preview', str(preview)]
    run = subprocess.run(cmd, capture_output=True, text=True, timeout=240)
    (preview / 'render.log').write_text(run.stdout + run.stderr, encoding="utf-8")
    if run.returncode:
        raise RuntimeError('Blender failed; see ' + str(preview / 'render.log'))
    if args.engine == 'blender':
        import trimesh
        stl_path = out / 'model.stl'
        mesh = trimesh.load(stl_path, force='mesh')
        initial_checks = _core_mesh_checks(mesh)
        if not all(initial_checks.values()):
            repair_info, mesh, _ = _try_auto_repair_stl(stl_path, blender, mesh, initial_checks)
            if repair_info.get('applied'):
                _export_glb_from_stl(stl_path, out / 'model.glb')
                rerender_cmd = [
                    blender, '--background', '--factory-startup', '--python-exit-code', '1',
                    '--python', str(Path(__file__).resolve()), '--', '--worker', 'render',
                    '--source', str(src/'model.py'), '--params', str(src/'params.json'),
                    '--output', str(out), '--preview', str(preview),
                ]
                rerender = subprocess.run(rerender_cmd, capture_output=True, text=True, timeout=240)
                (preview / 'render.log').write_text(rerender.stdout + rerender.stderr, encoding="utf-8")
                if rerender.returncode:
                    raise RuntimeError('Blender preview re-render failed; see ' + str(preview / 'render.log'))
    after_inputs = {str(f.relative_to(src)): digest(f) for f in sorted(src.rglob('*'))
                    if f.is_file() and f.suffix != '.blend' and '__pycache__' not in f.parts}
    if after_inputs != inputs:
        raise RuntimeError('Design inputs changed during build; outputs are not verified. Rebuild a stable revision.')
    import numpy as np
    import trimesh
    envelope = json.loads(args.build_envelope) if args.build_envelope else {
        'known': False, 'reason': 'Device envelope was not supplied by the workspace'}
    if envelope.get('known'):
        dimensions = envelope.get('dimensions_mm')
        if (not isinstance(dimensions, list) or len(dimensions) != 3
                or any(type(n) not in {int, float} or not math.isfinite(n) or n <= 0 for n in dimensions)):
            raise ValueError('Invalid device dimensional envelope')
    mesh = trimesh.load(out / 'model.stl', force='mesh')
    checks = _core_mesh_checks(mesh)
    if envelope.get('known'):
        checks['within_configured_print_volume'] = bool((mesh.extents <= envelope['dimensions_mm']).all())
    expected = params.get('expected_dimensions_mm')
    if expected:
        checks['expected_dimensions'] = bool(np.allclose(mesh.extents, expected, atol=0.15))
    version['blender'] = subprocess.check_output([blender,'--version'],text=True).splitlines()[0]
    verification_limits = ['No full wall-thickness or mechanical load analysis', 'Physical fit and print quality require a test print']
    if repair_info.get('applied'):
        verification_limits.append(
            f"Auto mesh repair applied ({repair_info.get('method')}): {repair_info.get('label')}"
        )
    data = {'engine':args.engine,'revision':args.revision,'built_at':datetime.now(timezone.utc).isoformat(),
            'units':{'parameters':'mm','geometry_engine':'mm' if args.engine == 'cadquery' else 'm','stl':'mm','glb':'m'},'dimensions_mm':[round(float(x),3) for x in mesh.extents],
            'volume_mm3':round(float(mesh.volume),3),'checks':checks,'verified':all(checks.values()),
            'target_build_envelope': envelope, 'preview_required': True,
            'verification_limits': verification_limits,
            'tools':version,'source_sha256':{str(f.relative_to(project)):digest(f) for f in sorted(src.rglob('*')) if f.is_file() and '__pycache__' not in f.parts},
            'artifacts':{str(f.relative_to(project)):digest(f) for d in [out,preview] for f in sorted(d.glob('*')) if f.is_file()}}
    if repair_info.get('applied') or repair_info.get('attempted'):
        data['mesh_repair'] = repair_info
    (out / 'build.json').write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n', encoding="utf-8")
    (preview / 'dimensions.json').write_text(json.dumps({'dimensions_mm':data['dimensions_mm'],'checks':checks},indent=2)+'\n', encoding="utf-8")
    print(json.dumps(data,ensure_ascii=False))
    if not data['verified']:
        sys.exit(2)


if __name__ == '__main__':
    main()
