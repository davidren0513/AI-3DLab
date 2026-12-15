from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import build_model
from printlab import core


def test_is_verified_build_allows_retry_only_when_explicitly_unverified(tmp_path):
    missing = tmp_path / "missing.json"
    assert core._is_verified_build(missing) is False

    failed = tmp_path / "failed.json"
    failed.write_text(json.dumps({"verified": False, "checks": {"watertight": False}}), encoding="utf-8")
    assert core._is_verified_build(failed) is False

    passed = tmp_path / "passed.json"
    passed.write_text(json.dumps({"verified": True}), encoding="utf-8")
    assert core._is_verified_build(passed) is True

    legacy = tmp_path / "legacy.json"
    legacy.write_text(json.dumps({"immutable": True}), encoding="utf-8")
    assert core._is_verified_build(legacy) is True


def test_format_build_failure_reports_chinese_checks_and_tiny_hint(tmp_path):
    manifest = tmp_path / "build.json"
    evidence = tmp_path / "P003-v001-build.log"
    manifest.write_text(
        json.dumps(
            {
                "verified": False,
                "dimensions_mm": [7.93, 4.325, 10.0],
                "checks": {
                    "finite": True,
                    "watertight": False,
                    "consistent_winding": True,
                    "positive_volume": True,
                    "nonzero_dimensions": True,
                },
                "mesh_repair": {"applied": False, "attempted": ["blender_bmesh_clean", "blender_voxel_remesh"]},
            }
        ),
        encoding="utf-8",
    )
    msg = core._format_build_failure(manifest, evidence, "")
    assert "网格不水密" in msg
    assert "7.9 × 4.3 × 10.0 mm" in msg
    assert "100mm" in msg
    assert "已尝试自动网格修复" in msg
    assert str(evidence) in msg


def test_format_build_failure_extracts_script_error_without_manifest(tmp_path):
    missing = tmp_path / "build.json"
    evidence = tmp_path / "P003-v001-build.log"
    stderr = "Traceback (most recent call last):\n  File 'model.py', line 9\nValueError: BRep_API: command not done\n"
    msg = core._format_build_failure(missing, evidence, stderr)
    assert "模型构建脚本执行失败" in msg
    assert "ValueError: BRep_API: command not done" in msg


def test_try_auto_repair_fast_path_skips_when_already_watertight(tmp_path, monkeypatch):
    trimesh = pytest.importorskip("trimesh")
    box = trimesh.creation.box(extents=[20.0, 20.0, 20.0])
    stl = tmp_path / "model.stl"
    box.export(str(stl))
    checks = build_model._core_mesh_checks(box)
    assert all(checks.values())

    def fail_if_called(*args, **kwargs):
        raise AssertionError("Blender should not run when mesh is already watertight")

    monkeypatch.setattr(build_model.subprocess, "run", fail_if_called)
    info, mesh, out_checks = build_model._try_auto_repair_stl(stl, "/usr/bin/blender", box, checks)
    assert info == {"applied": False}
    assert out_checks == checks
    assert len(mesh.faces) == len(box.faces)


def test_try_auto_repair_falls_back_to_voxel_when_bmesh_fails(tmp_path, monkeypatch):
    trimesh = pytest.importorskip("trimesh")
    # Create an open (non-watertight) box by dropping 1 face
    box = trimesh.creation.box(extents=[20.0, 20.0, 20.0])
    open_box = trimesh.Trimesh(vertices=box.vertices.copy(), faces=box.faces[:-1].copy(), process=False)
    stl = tmp_path / "broken.stl"
    open_box.export(str(stl))
    orig_checks = build_model._core_mesh_checks(open_box)
    assert orig_checks["watertight"] is False

    calls = []

    def fake_run(cmd, capture_output=True, text=True, timeout=180):
        mode = cmd[cmd.index("--repair-mode") + 1]
        out_path = Path(cmd[cmd.index("--output") + 1])
        calls.append(mode)
        if mode == "bmesh":
            # Simulate bmesh leaving it still open
            open_box.export(str(out_path))
        else:
            # Simulate voxel producing a watertight solid of matching size
            repaired = trimesh.creation.box(extents=[20.05, 19.98, 20.02])
            repaired.export(str(out_path))
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(build_model.subprocess, "run", fake_run)
    info, repaired_mesh, repaired_checks = build_model._try_auto_repair_stl(stl, "/usr/bin/blender", open_box, orig_checks)
    assert calls == ["bmesh", "voxel"]
    assert info["applied"] is True
    assert info["method"] == "blender_voxel_remesh"
    assert repaired_checks["watertight"] is True
    assert trimesh.load(str(stl), force="mesh").is_watertight is True


def test_try_auto_repair_rejects_excessive_dimension_drift(tmp_path, monkeypatch):
    trimesh = pytest.importorskip("trimesh")
    box = trimesh.creation.box(extents=[20.0, 20.0, 20.0])
    open_box = trimesh.Trimesh(vertices=box.vertices.copy(), faces=box.faces[:-1].copy(), process=False)
    stl = tmp_path / "broken.stl"
    open_box.export(str(stl))
    orig_bytes = stl.read_bytes()
    orig_checks = build_model._core_mesh_checks(open_box)

    def fake_run(cmd, capture_output=True, text=True, timeout=180):
        out_path = Path(cmd[cmd.index("--output") + 1])
        # Way too huge -> must be rejected by drift guardrail
        wrong_size = trimesh.creation.box(extents=[60.0, 60.0, 60.0])
        wrong_size.export(str(out_path))
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(build_model.subprocess, "run", fake_run)
    info, mesh, checks = build_model._try_auto_repair_stl(stl, "/usr/bin/blender", open_box, orig_checks)
    assert info["applied"] is False
    assert info["attempted"] == ["blender_bmesh_clean", "blender_voxel_remesh"]
    assert checks["watertight"] is False
    assert stl.read_bytes() == orig_bytes
