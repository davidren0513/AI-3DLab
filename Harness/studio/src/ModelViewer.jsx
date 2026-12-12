import React, { useEffect, useRef, useState } from 'react';
import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { TransformControls } from 'three/addons/controls/TransformControls.js';
import { RotateCcw, Move, Box, LoaderCircle, RotateCw, Maximize2 } from 'lucide-react';

function materialRoughMetal(subtype = '', material = '') {
  const s = `${material} ${subtype}`.toLowerCase();
  if (s.includes('silk') || s.includes('丝绸') || s.includes('metal')) return { metalness: 0.26, roughness: 0.28 };
  if (s.includes('matte') || s.includes('哑光') || s.includes('cf')) return { metalness: 0.0, roughness: 0.78 };
  if (s.includes('petg') || s.includes('tpu')) return { metalness: 0.06, roughness: 0.42 };
  return { metalness: 0.05, roughness: 0.54 };
}

// Printing Z-up -> glTF Y-up rotation: Rx(-90°) maps (px, py, pz) -> (px, pz, -py)
const Q_ZUP_TO_YUP = new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(1, 0, 0), -Math.PI / 2);
const Q_YUP_TO_ZUP = Q_ZUP_TO_YUP.clone().invert();

function baseQuatZup(axis) {
  const ax = String(axis || 'z').toLowerCase();
  if (ax === 'x') return new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 1, 0), Math.PI / 2);
  if (ax === 'y') return new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(1, 0, 0), -Math.PI / 2);
  return new THREE.Quaternion();
}

function planeToGlQuat(p) {
  const baseQ = baseQuatZup(p.axis);
  const rx = THREE.MathUtils.degToRad(Number(p.rot_x || 0));
  const ry = THREE.MathUtils.degToRad(Number(p.rot_y || 0));
  const rz = THREE.MathUtils.degToRad(Number(p.rot_z || 0));
  // Extrinsic XYZ in Z-up: Rz * Ry * Rx * baseQ
  const qx = new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(1, 0, 0), rx);
  const qy = new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 1, 0), ry);
  const qz = new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 0, 1), rz);
  const zupQ = qz.multiply(qy).multiply(qx).multiply(baseQ);
  return Q_ZUP_TO_YUP.clone().multiply(zupQ);
}

export default function ModelViewer({
  url,
  cover,
  name,
  interactive = true,
  previewSolidColor = null,
  cutPlanes = [],
  selectedPlaneId = '',
  gizmoMode = 'translate',
  onGizmoModeChange = null,
  onCutPlaneChange = null,
  showGrid = false,
}) {
  const host = useRef(null);
  const reset = useRef(null);
  const sceneRef = useRef(null);
  const cameraRef = useRef(null);
  const orbitRef = useRef(null);
  const tcRef = useRef(null);
  const modelRef = useRef(null);
  const modelSizeRef = useRef(new THREE.Vector3(0.1, 0.1, 0.1));
  const origMatsRef = useRef(new Map());
  const previewMatRef = useRef(null);
  const cutGroupRef = useRef(null);
  const planeMeshesRef = useRef(new Map());
  const draggingGizmoRef = useRef(false);
  const onCutPlaneChangeRef = useRef(onCutPlaneChange);
  const cutPlanesRef = useRef(cutPlanes);
  const selectedPlaneIdRef = useRef(selectedPlaneId);
  const renderOnceRef = useRef(null);
  const [state, setState] = useState('loading');

  onCutPlaneChangeRef.current = onCutPlaneChange;
  cutPlanesRef.current = cutPlanes;
  selectedPlaneIdRef.current = selectedPlaneId;

  function applyPreviewColor(colorSpec) {
    const model = modelRef.current;
    if (!model) return;
    if (previewMatRef.current) {
      previewMatRef.current.dispose();
      previewMatRef.current = null;
    }
    if (colorSpec && colorSpec.hex) {
      const { metalness, roughness } = materialRoughMetal(colorSpec.subtype, colorSpec.material);
      const mat = new THREE.MeshStandardMaterial({
        color: new THREE.Color(colorSpec.hex),
        metalness,
        roughness,
      });
      previewMatRef.current = mat;
      model.traverse((o) => {
        if (o.isMesh) o.material = mat;
      });
    } else {
      model.traverse((o) => {
        if (o.isMesh && origMatsRef.current.has(o)) {
          o.material = origMatsRef.current.get(o);
        }
      });
    }
    renderOnceRef.current?.();
  }

  function extractPlanePatchFromNode(node, planeId) {
    const size = modelSizeRef.current;
    const maxSpan = Math.max(size.x, size.y, size.z, 0.001);
    const sx = Math.max(size.x, 0.0001);
    const sy = Math.max(size.y, 0.0001);
    const sz = Math.max(size.z, 0.0001);

    // glTF Y-up position -> printing Z-up normalized 0..1
    const pos_x = THREE.MathUtils.clamp(node.position.x / sx + 0.5, 0.04, 0.96);
    const pos_z = THREE.MathUtils.clamp(node.position.y / sy + 0.5, 0.04, 0.96);
    const pos_y = THREE.MathUtils.clamp(0.5 - node.position.z / sz, 0.04, 0.96);

    // glTF quaternion -> printing Z-up quaternion & orthonormal frame (u, v, n)
    const zupQ = Q_YUP_TO_ZUP.clone().multiply(node.quaternion);
    const uVec = new THREE.Vector3(1, 0, 0).applyQuaternion(zupQ).normalize();
    const vVec = new THREE.Vector3(0, 1, 0).applyQuaternion(zupQ).normalize();
    const nVec = new THREE.Vector3(0, 0, 1).applyQuaternion(zupQ).normalize();

    const prevPlane = (cutPlanesRef.current || []).find((p) => p.id === planeId) || { axis: 'z' };
    const relQ = zupQ.clone().multiply(baseQuatZup(prevPlane.axis).invert());
    const euler = new THREE.Euler().setFromQuaternion(relQ, 'ZYX');

    const size_u = THREE.MathUtils.clamp(node.scale.x / maxSpan, 0.14, 1.45);
    const size_v = THREE.MathUtils.clamp(node.scale.y / maxSpan, 0.14, 1.45);

    return {
      pos_x: Number(pos_x.toFixed(3)),
      pos_y: Number(pos_y.toFixed(3)),
      pos_z: Number(pos_z.toFixed(3)),
      ratio: Number((prevPlane.axis === 'x' ? pos_x : prevPlane.axis === 'y' ? pos_y : pos_z).toFixed(3)),
      rot_x: Math.round(THREE.MathUtils.radToDeg(euler.x)),
      rot_y: Math.round(THREE.MathUtils.radToDeg(euler.y)),
      rot_z: Math.round(THREE.MathUtils.radToDeg(euler.z)),
      size_u: Number(size_u.toFixed(2)),
      size_v: Number(size_v.toFixed(2)),
      cut_scope: size_u < 0.98 || size_v < 0.98 ? 'local' : 'full',
      normal: [Number(nVec.x.toFixed(4)), Number(nVec.y.toFixed(4)), Number(nVec.z.toFixed(4))],
      u_axis: [Number(uVec.x.toFixed(4)), Number(uVec.y.toFixed(4)), Number(uVec.z.toFixed(4))],
      v_axis: [Number(vVec.x.toFixed(4)), Number(vVec.y.toFixed(4)), Number(vVec.z.toFixed(4))],
    };
  }

  function syncCutPlanes(planes, activeId, mode) {
    const scene = sceneRef.current;
    const tc = tcRef.current;
    if (!scene || draggingGizmoRef.current) return;

    if (tc) tc.detach();

    if (cutGroupRef.current) {
      cutGroupRef.current.traverse((o) => {
        o.geometry?.dispose();
        if (o.material) (Array.isArray(o.material) ? o.material : [o.material]).forEach((m) => m.dispose());
      });
      scene.remove(cutGroupRef.current);
      cutGroupRef.current = null;
      planeMeshesRef.current.clear();
    }

    if (!Array.isArray(planes) || planes.length === 0 || !modelRef.current) {
      renderOnceRef.current?.();
      return;
    }

    const size = modelSizeRef.current;
    const maxSpan = Math.max(size.x, size.y, size.z, 0.001);
    const group = new THREE.Group();
    const planeColors = [0x06b6d4, 0xf59e0b, 0xec4899, 0x10b981, 0x8b5cf6];

    planes.forEach((p, idx) => {
      const col = planeColors[idx % planeColors.length];
      const isActive = p.id === activeId || (!activeId && idx === 0);
      const isLocal = p.cut_scope === 'local' || Number(p.size_u ?? 1.15) < 0.98 || Number(p.size_v ?? 1.15) < 0.98;

      const node = new THREE.Group();
      node.userData.planeId = p.id;

      // Unit 1x1 cutting rectangle in local X-Y plane with local normal along +Z
      const quadGeom = new THREE.PlaneGeometry(1, 1);
      const quadMat = new THREE.MeshBasicMaterial({
        color: isLocal ? 0xf59e0b : col,
        transparent: true,
        opacity: isActive ? 0.3 : 0.16,
        side: THREE.DoubleSide,
        depthWrite: false,
      });
      const quad = new THREE.Mesh(quadGeom, quadMat);

      const edgeGeom = new THREE.EdgesGeometry(quadGeom);
      const edgeMat = new THREE.LineBasicMaterial({
        color: isActive ? 0x0284c7 : col,
        transparent: true,
        opacity: isActive ? 1.0 : 0.65,
      });
      const edges = new THREE.LineSegments(edgeGeom, edgeMat);

      // Subtle normal indicator stem pointing along +Z (or -Z if flipped) to show local cut side
      const dir = p.flip_normal ? -1 : 1;
      const stemPts = [new THREE.Vector3(0, 0, 0), new THREE.Vector3(0, 0, 0.24 * dir)];
      const stemGeom = new THREE.BufferGeometry().setFromPoints(stemPts);
      const stemMat = new THREE.LineBasicMaterial({ color: isLocal ? 0xf59e0b : 0x06b6d4 });
      const stem = new THREE.Line(stemGeom, stemMat);

      node.add(quad, edges, stem);

      // Position in glTF Y-up space
      const px = p.pos_x ?? (p.axis === 'x' ? (p.ratio ?? 0.5) : 0.5);
      const py = p.pos_y ?? (p.axis === 'y' ? (p.ratio ?? 0.5) : 0.5);
      const pz = p.pos_z ?? (p.axis === 'z' ? (p.ratio ?? 0.5) : 0.5);
      node.position.set(
        (Number(px) - 0.5) * size.x,
        (Number(pz) - 0.5) * size.y,
        (0.5 - Number(py)) * size.z
      );

      // Orientation in glTF Y-up space
      node.quaternion.copy(planeToGlQuat(p));

      // Size in glTF meters (scale.x = width, scale.y = height, scale.z = normal stem length)
      const su = Math.max(0.14, Math.min(1.45, Number(p.size_u ?? 1.15)));
      const sv = Math.max(0.14, Math.min(1.45, Number(p.size_v ?? 1.15)));
      node.scale.set(maxSpan * su, maxSpan * sv, maxSpan * 0.45);

      group.add(node);
      planeMeshesRef.current.set(p.id, node);
    });

    cutGroupRef.current = group;
    scene.add(group);

    if (tc && interactive) {
      const targetNode = planeMeshesRef.current.get(activeId) || planeMeshesRef.current.get(planes[0].id);
      if (targetNode) {
        tc.setMode(mode || 'translate');
        tc.attach(targetNode);
      }
    }

    renderOnceRef.current?.();
  }

  useEffect(() => {
    if (!url) {
      setState('empty');
      return;
    }
    const el = host.current;
    if (!el) return;
    let renderer, scene, camera, controls, tc, frame, disposed = false;
    const objects = [];
    setState('loading');
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, preserveDrawingBuffer: true });
      renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
      renderer.outputColorSpace = THREE.SRGBColorSpace;
      renderer.toneMapping = THREE.ACESFilmicToneMapping;
      renderer.toneMappingExposure = 0.92;
      renderer.setClearColor(0, 0);
      renderer.shadowMap.enabled = true;
      renderer.shadowMap.type = THREE.PCFSoftShadowMap;
      renderer.domElement.setAttribute('aria-label', `${name} 三维模型，可拖动或用方向键旋转，用滚轮或加减键缩放`);
      renderer.domElement.setAttribute('role', 'img');
      renderer.domElement.tabIndex = interactive ? 0 : -1;
      el.appendChild(renderer.domElement);

      scene = new THREE.Scene();
      sceneRef.current = scene;
      camera = new THREE.PerspectiveCamera(35, 1, 0.001, 1000);
      cameraRef.current = camera;
      controls = new OrbitControls(camera, renderer.domElement);
      orbitRef.current = controls;
      controls.enableDamping = true;
      controls.dampingFactor = 0.08;
      controls.enablePan = false;
      controls.enabled = interactive;
      controls.minPolarAngle = 0.1;
      controls.maxPolarAngle = Math.PI * 0.88;

      const renderOnce = () => {
        if (!disposed) renderer.render(scene, camera);
      };
      renderOnceRef.current = renderOnce;
      const renderHidden = () => {
        if (document.hidden) renderOnce();
      };
      controls.addEventListener('change', renderHidden);

      // Interactive 3D TransformControls gizmo for custom oblique & resized cut planes
      tc = new TransformControls(camera, renderer.domElement);
      tc.setSpace('local');
      tc.setSize(0.85);
      tcRef.current = tc;
      const tcHelper = tc.getHelper();
      scene.add(tcHelper);

      const onTcDragging = (ev) => {
        draggingGizmoRef.current = Boolean(ev.value);
        controls.enabled = interactive && !ev.value;
        if (!ev.value && tc.object && onCutPlaneChangeRef.current) {
          const pid = tc.object.userData.planeId;
          if (pid) {
            const patch = extractPlanePatchFromNode(tc.object, pid);
            onCutPlaneChangeRef.current(pid, patch);
          }
        }
      };
      const onTcChange = () => {
        renderOnce();
      };
      tc.addEventListener('dragging-changed', onTcDragging);
      tc.addEventListener('change', onTcChange);

      scene.add(new THREE.HemisphereLight(0xffffff, 0x64748b, 1.55));
      const key = new THREE.DirectionalLight(0xffffff, 2.6);
      key.position.set(3, 5, 4);
      scene.add(key);
      const fill = new THREE.DirectionalLight(0xe2e8f0, 1.25);
      fill.position.set(-3, 1, -2);
      scene.add(fill);
      const rim = new THREE.DirectionalLight(0xffffff, 0.85);
      rim.position.set(0, -2, -4);
      scene.add(rim);

      const keyboard = (e) => {
        if (!interactive || !['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', '+', '-', '='].includes(e.key)) return;
        e.preventDefault();
        const offset = camera.position.clone().sub(controls.target);
        const spherical = new THREE.Spherical().setFromVector3(offset);
        if (e.key === 'ArrowLeft') spherical.theta -= 0.12;
        if (e.key === 'ArrowRight') spherical.theta += 0.12;
        if (e.key === 'ArrowUp') spherical.phi = Math.max(0.1, spherical.phi - 0.12);
        if (e.key === 'ArrowDown') spherical.phi = Math.min(Math.PI * 0.88, spherical.phi + 0.12);
        if (e.key === '+' || e.key === '=') spherical.radius = Math.max(controls.minDistance, spherical.radius * 0.9);
        if (e.key === '-') spherical.radius = Math.min(controls.maxDistance, spherical.radius * 1.1);
        camera.position.copy(controls.target).add(new THREE.Vector3().setFromSpherical(spherical));
        controls.update();
      };
      renderer.domElement.addEventListener('keydown', keyboard);

      const resize = () => {
        if (disposed) return;
        const w = el.clientWidth;
        const h = el.clientHeight;
        renderer.setSize(w, h, false);
        camera.aspect = w / Math.max(h, 1);
        camera.updateProjectionMatrix();
      };
      const observer = new ResizeObserver(resize);
      observer.observe(el);
      resize();

      new GLTFLoader().load(
        url,
        (g) => {
          if (disposed) {
            g.scene.traverse((o) => {
              o.geometry?.dispose();
              if (o.material) (Array.isArray(o.material) ? o.material : [o.material]).forEach((m) => m.dispose());
            });
            return;
          }
          const model = g.scene;
          objects.push(model);
          const box = new THREE.Box3().setFromObject(model);
          if (box.isEmpty()) {
            setState('error');
            return;
          }
          const size = box.getSize(new THREE.Vector3());
          const center = box.getCenter(new THREE.Vector3());
          model.position.sub(center);
          scene.add(model);

          modelRef.current = model;
          modelSizeRef.current = size;
          origMatsRef.current = new Map();
          model.traverse((o) => {
            if (o.isMesh) origMatsRef.current.set(o, o.material);
          });

          const scale = Math.max(size.x, size.y, size.z, 0.001);
          if (showGrid) {
            const gridSize = Math.max(size.x, size.z) * 1.9;
            const grid = new THREE.GridHelper(gridSize, 12, 0x94a3b8, 0xcbd5e1);
            grid.position.y = -size.y / 2 - scale * 0.004;
            if (Array.isArray(grid.material)) {
              grid.material.forEach((m) => {
                m.transparent = true;
                m.opacity = 0.42;
              });
            } else if (grid.material) {
              grid.material.transparent = true;
              grid.material.opacity = 0.42;
            }
            scene.add(grid);
            objects.push(grid);
          }

          camera.near = scale / 100;
          camera.far = scale * 100;
          camera.updateProjectionMatrix();
          controls.minDistance = scale * 0.8;
          controls.maxDistance = scale * 8;
          const initial = new THREE.Vector3(scale * 1.4, scale * 0.95, scale * 1.75);
          reset.current = () => {
            camera.position.copy(initial);
            controls.target.set(0, 0, 0);
            controls.update();
          };
          reset.current();
          if (previewSolidColor) applyPreviewColor(previewSolidColor);
          if (cutPlanesRef.current?.length) {
            syncCutPlanes(cutPlanesRef.current, selectedPlaneIdRef.current, gizmoMode);
          }
          renderer.render(scene, camera);
          setState('ready');
        },
        undefined,
        () => {
          if (!disposed) setState('error');
        }
      );

      const tick = () => {
        if (disposed) return;
        controls.update();
        renderer.render(scene, camera);
        frame = requestAnimationFrame(tick);
      };
      tick();

      return () => {
        disposed = true;
        cancelAnimationFrame(frame);
        observer.disconnect();
        renderer.domElement.removeEventListener('keydown', keyboard);
        controls.removeEventListener('change', renderHidden);
        tc.removeEventListener('dragging-changed', onTcDragging);
        tc.removeEventListener('change', onTcChange);
        tc.detach();
        scene.remove(tcHelper);
        tc.dispose();
        tcRef.current = null;
        controls.dispose();
        if (previewMatRef.current) {
          previewMatRef.current.dispose();
          previewMatRef.current = null;
        }
        if (cutGroupRef.current) {
          cutGroupRef.current.traverse((o) => {
            o.geometry?.dispose();
            if (o.material) (Array.isArray(o.material) ? o.material : [o.material]).forEach((m) => m.dispose());
          });
          cutGroupRef.current = null;
        }
        planeMeshesRef.current.clear();
        objects.forEach((obj) =>
          obj.traverse((o) => {
            o.geometry?.dispose();
            const mat = origMatsRef.current.get(o) || o.material;
            if (mat) {
              (Array.isArray(mat) ? mat : [mat]).forEach((m) => {
                Object.values(m).forEach((v) => v?.isTexture && v.dispose());
                m.dispose();
              });
            }
          })
        );
        origMatsRef.current.clear();
        modelRef.current = null;
        sceneRef.current = null;
        renderOnceRef.current = null;
        renderer.dispose();
        renderer.domElement.remove();
        reset.current = null;
      };
    } catch {
      setState('error');
      renderer?.dispose();
    }
  }, [url, interactive, name, showGrid]);

  useEffect(() => {
    if (state === 'ready') applyPreviewColor(previewSolidColor);
  }, [previewSolidColor, state]);

  useEffect(() => {
    if (state === 'ready') syncCutPlanes(cutPlanes, selectedPlaneId, gizmoMode);
  }, [cutPlanes, selectedPlaneId, gizmoMode, state]);

  const hasPlanes = Array.isArray(cutPlanes) && cutPlanes.length > 0 && state === 'ready' && interactive;

  return (
    <div className={`model-viewer model-${state}`}>
      <div ref={host} className="model-canvas" />
      {(state === 'empty' || state === 'error') &&
        (cover ? (
          <img className="model-fallback" src={cover} alt={`${name} 模型预览`} />
        ) : (
          <div className="model-empty">
            <Box size={48} strokeWidth={1} />
            <span>{state === 'error' ? '三维预览暂不可用' : '模型预览待生成'}</span>
          </div>
        ))}
      {state === 'loading' && (
        <div className="model-loading">
          <LoaderCircle className="spin" size={22} />
          <span>载入模型</span>
        </div>
      )}
      {hasPlanes && typeof onGizmoModeChange === 'function' && (
        <div className="me-gizmo-toolbar" role="group" aria-label="3D 切面操控模式">
          <button
            type="button"
            className={gizmoMode === 'translate' ? 'active' : ''}
            onClick={() => onGizmoModeChange('translate')}
            title="在 3D 视图拖动箭头移动切面位置"
          >
            <Move size={13} /> 移动
          </button>
          <button
            type="button"
            className={gizmoMode === 'rotate' ? 'active' : ''}
            onClick={() => onGizmoModeChange('rotate')}
            title="在 3D 视图拖动旋转环进行任意角度斜切"
          >
            <RotateCw size={13} /> 旋转斜切
          </button>
          <button
            type="button"
            className={gizmoMode === 'scale' ? 'active' : ''}
            onClick={() => onGizmoModeChange('scale')}
            title="调整切面矩形大小（缩小即可局部裁切，不误切周围部位）"
          >
            <Maximize2 size={13} /> 调大小
          </button>
        </div>
      )}
      {state === 'ready' && interactive && (
        <>
          <div className="model-hint">
            <Move size={14} /> {hasPlanes ? '直接拖动 3D 轴柄移动/旋转/缩放切面' : '拖动旋转 · 滚动缩放'}
          </div>
          <button
            className="icon-button model-reset"
            onClick={() => reset.current?.()}
            aria-label="重置模型视角"
            title="重置视角"
          >
            <RotateCcw size={17} />
          </button>
        </>
      )}
      {state === 'error' && cover && <span className="model-hint">静态预览 · 三维模型加载失败</span>}
    </div>
  );
}
