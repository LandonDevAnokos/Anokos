// The Anokos logo as a 3D medallion: a blue disc with a sword and the scales
// of justice on both faces. Drag to spin it; it settles back to face front.
import * as THREE from 'three';
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js';

const mount = document.getElementById('logo3d');
const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

function hasWebGL() {
  try {
    const c = document.createElement('canvas');
    return !!(c.getContext('webgl2') || c.getContext('webgl'));
  } catch (e) {
    return false;
  }
}

if (mount && hasWebGL()) init();

function init() {
  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, powerPreference: 'high-performance' });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.05;
  mount.appendChild(renderer.domElement);
  mount.classList.add('is-3d');

  const scene = new THREE.Scene();
  const pmrem = new THREE.PMREMGenerator(renderer);
  scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;

  const camera = new THREE.PerspectiveCamera(28, 1, 0.1, 100);
  camera.position.set(0, 0, 8);

  const key = new THREE.DirectionalLight(0xffffff, 1.4);
  key.position.set(-3, 4, 5);
  scene.add(key);
  const rimLight = new THREE.DirectionalLight(0x6cc4ff, 2.0);
  rimLight.position.set(4, -2, -3);
  scene.add(rimLight);
  scene.add(new THREE.AmbientLight(0x274b8f, 0.35));

  // Materials
  const gold = new THREE.MeshPhysicalMaterial({
    color: 0xffc21a, metalness: 1, roughness: 0.28, clearcoat: 0.4, clearcoatRoughness: 0.2,
  });
  const steel = new THREE.MeshPhysicalMaterial({
    color: 0xf2f5fb, metalness: 0.75, roughness: 0.16, clearcoat: 1, clearcoatRoughness: 0.05,
  });
  const steelDark = new THREE.MeshPhysicalMaterial({ color: 0xb9c6dc, metalness: 0.9, roughness: 0.25 });
  const face = new THREE.MeshPhysicalMaterial({
    map: faceTexture(), metalness: 0.15, roughness: 0.3, clearcoat: 1, clearcoatRoughness: 0.06,
  });
  const edge = new THREE.MeshPhysicalMaterial({ color: 0x0d47b0, metalness: 0.6, roughness: 0.3 });
  const ring = new THREE.MeshPhysicalMaterial({
    color: 0x58bdff, metalness: 0.35, roughness: 0.12, clearcoat: 1, clearcoatRoughness: 0.04,
    emissive: 0x0f5fc0, emissiveIntensity: 0.35,
  });
  const ringThin = new THREE.MeshBasicMaterial({ color: 0x9fdcff, transparent: true, opacity: 0.55 });

  const logo = new THREE.Group();
  scene.add(logo);

  // The disc
  const R = 1.6;
  const T = 0.18;
  const body = new THREE.Mesh(new THREE.CylinderGeometry(R, R, T, 160, 1, true), edge);
  body.rotation.x = Math.PI / 2;
  logo.add(body);
  const front = new THREE.Mesh(new THREE.CircleGeometry(R, 160), face);
  front.position.z = T / 2;
  logo.add(front);
  const back = front.clone();
  back.rotation.y = Math.PI;
  back.position.z = -T / 2;
  logo.add(back);
  logo.add(new THREE.Mesh(new THREE.TorusGeometry(R, 0.1, 40, 200), ring));
  for (const z of [T / 2 + 0.004, -T / 2 - 0.004]) {
    const inner = new THREE.Mesh(new THREE.RingGeometry(R - 0.2, R - 0.185, 160), ringThin);
    inner.position.z = z;
    if (z < 0) inner.rotation.y = Math.PI;
    logo.add(inner);
  }

  // The emblem: sword and scales, laid out from the 2D logo
  const emblem = new THREE.Group();
  emblem.position.x = -0.08;

  // Scales of justice
  const scales = new THREE.Group();
  scales.position.z = 0.24;
  const canopy = new THREE.Shape();
  canopy.moveTo(-0.45, 0.62);
  canopy.lineTo(1.27, 0.62);
  canopy.lineTo(1.27, 0.66);
  canopy.lineTo(0.41, 1.02);
  canopy.lineTo(-0.45, 0.66);
  canopy.closePath();
  scales.add(new THREE.Mesh(extrude(canopy, 0.05, 0.02), gold));

  const bowlPts = [];
  for (let i = 0; i <= 20; i++) {
    const a = (i / 20) * (Math.PI / 2);
    bowlPts.push(new THREE.Vector2(0.34 * Math.sin(a), -0.13 * Math.cos(a)));
  }
  const bowlGeo = new THREE.LatheGeometry(bowlPts, 64);
  const panRimGeo = new THREE.TorusGeometry(0.34, 0.018, 12, 64);
  const goldTwoSided = gold.clone();
  goldTwoSided.side = THREE.DoubleSide;
  for (const cx of [-0.37, 1.08]) {
    const pan = new THREE.Group();
    pan.position.set(cx, 0.02, 0);
    const bowl = new THREE.Mesh(bowlGeo, goldTwoSided);
    bowl.scale.z = 0.4;
    pan.add(bowl);
    const rimMesh = new THREE.Mesh(panRimGeo, gold);
    rimMesh.rotation.x = Math.PI / 2;
    rimMesh.scale.y = 0.4;
    pan.add(rimMesh);
    scales.add(pan);
    const top = new THREE.Vector3(cx, 0.62, 0);
    for (const dx of [-0.32, 0, 0.32]) {
      scales.add(rod(top, new THREE.Vector3(cx + dx, 0.02, 0), 0.011, gold));
    }
  }
  emblem.add(scales);

  // The sword, built pointing up with its origin at the guard, then tilted
  const sword = new THREE.Group();
  sword.position.set(-0.1, -0.64, 0.34);
  sword.rotation.z = -0.528;
  const blade = new THREE.Shape();
  const w = 0.09;
  blade.moveTo(-w, 0);
  blade.lineTo(-w, 2.04);
  blade.lineTo(0, 2.32);
  blade.lineTo(w, 2.04);
  blade.lineTo(w, 0);
  blade.closePath();
  sword.add(new THREE.Mesh(extrude(blade, 0.05, 0.022), steel));
  const fuller = new THREE.Mesh(new THREE.BoxGeometry(0.026, 1.8, 0.02), steelDark);
  fuller.position.set(0, 1.02, 0.045);
  sword.add(fuller);
  const grip = new THREE.Shape();
  grip.moveTo(-0.075, -0.81);
  grip.lineTo(-0.085, 0);
  grip.lineTo(0.085, 0);
  grip.lineTo(0.075, -0.81);
  grip.closePath();
  sword.add(new THREE.Mesh(extrude(grip, 0.06, 0.02), steel));

  const guard = new THREE.Shape();
  guard.moveTo(-0.44, -0.14);
  guard.quadraticCurveTo(-0.3, -0.05, -0.15, -0.055);
  guard.lineTo(0.15, -0.055);
  guard.quadraticCurveTo(0.3, -0.05, 0.44, -0.14);
  guard.quadraticCurveTo(0.49, 0, 0.44, 0.14);
  guard.quadraticCurveTo(0.3, 0.05, 0.15, 0.055);
  guard.lineTo(-0.15, 0.055);
  guard.quadraticCurveTo(-0.3, 0.05, -0.44, 0.14);
  guard.quadraticCurveTo(-0.49, 0, -0.44, -0.14);
  const guardMesh = new THREE.Mesh(extrude(guard, 0.09, 0.03), gold);
  guardMesh.position.z = 0.06;
  sword.add(guardMesh);
  emblem.add(sword);

  logo.add(emblem);
  const emblemBack = emblem.clone();
  emblemBack.rotation.y = Math.PI;
  emblemBack.position.x = -emblem.position.x;
  logo.add(emblemBack);

  // Motion: idle sway, pointer tilt, drag to spin with inertia
  const TAU = Math.PI * 2;
  let rotY = reduceMotion ? 0 : -2.6;
  let velY = 0;
  let dragging = false;
  let lastX = 0;
  let lastMoveT = 0;
  const tilt = { x: 0, y: 0 };
  const tiltTarget = { x: 0, y: 0 };
  let intro = reduceMotion ? 1 : 0;
  let scroll = 0;

  const canvas = renderer.domElement;
  canvas.addEventListener('pointerdown', (e) => {
    dragging = true;
    lastX = e.clientX;
    lastMoveT = performance.now();
    velY = 0;
    canvas.setPointerCapture(e.pointerId);
    mount.classList.add('is-dragging');
  });
  canvas.addEventListener('pointermove', (e) => {
    if (!dragging) return;
    const now = performance.now();
    const dx = e.clientX - lastX;
    const dt = Math.max((now - lastMoveT) / 1000, 1 / 240);
    rotY += dx * 0.011;
    velY = velY * 0.5 + ((dx * 0.011) / dt) * 0.5;
    lastX = e.clientX;
    lastMoveT = now;
  });
  const endDrag = () => {
    dragging = false;
    mount.classList.remove('is-dragging');
    if (performance.now() - lastMoveT > 80) velY = 0;
  };
  canvas.addEventListener('pointerup', endDrag);
  canvas.addEventListener('pointercancel', endDrag);
  window.addEventListener('pointermove', (e) => {
    tiltTarget.x = (e.clientY / window.innerHeight - 0.5) * 0.3;
    tiltTarget.y = (e.clientX / window.innerWidth - 0.5) * 0.45;
  });

  function resize() {
    const r = mount.getBoundingClientRect();
    if (!r.width || !r.height) return;
    renderer.setSize(r.width, r.height, false);
    camera.aspect = r.width / r.height;
    camera.updateProjectionMatrix();
  }
  new ResizeObserver(resize).observe(mount);
  resize();

  let visible = true;
  new IntersectionObserver((entries) => {
    visible = entries[0].isIntersecting;
  }).observe(mount);

  const facing = new THREE.Vector3();
  const toCam = new THREE.Vector3();
  const clock = new THREE.Clock();
  let t = 0;
  renderer.setAnimationLoop(() => {
    const dt = Math.min(clock.getDelta(), 0.05);
    if (!visible || document.hidden) return;
    t += dt;

    if (!dragging) {
      rotY += velY * dt;
      velY *= Math.exp(-2.2 * dt);
      if (Math.abs(velY) < 0.8) {
        const target = Math.round(rotY / TAU) * TAU;
        rotY += (target - rotY) * (1 - Math.exp(-2.6 * dt));
      }
    }
    const k = 1 - Math.exp(-4 * dt);
    tilt.x += (tiltTarget.x - tilt.x) * k;
    tilt.y += (tiltTarget.y - tilt.y) * k;
    intro = Math.min(1, intro + dt * 0.9);
    const ease = 1 - Math.pow(1 - intro, 3);

    // Scrolling through the pinned hero turns the logo one full revolution
    const sp = reduceMotion ? 0 : (window.anokosHeroProgress || 0);
    scroll += (sp - scroll) * (1 - Math.exp(-8 * dt));
    const turn = scroll * scroll * (3 - 2 * scroll);

    const sway = reduceMotion ? 0 : Math.sin(t * 0.55) * 0.26 * (1 - turn);
    logo.rotation.y = rotY + sway + tilt.y + turn * TAU;
    logo.rotation.x = tilt.x + (reduceMotion ? 0 : Math.sin(t * 0.8) * 0.04);
    logo.position.y = reduceMotion ? 0 : Math.sin(t * 1.1) * 0.06;
    logo.scale.setScalar((0.7 + 0.3 * ease) * (1 + 0.14 * Math.sin(turn * Math.PI)));

    // Show only the emblem on the side facing the camera, so the back
    // sword's tip never peeks past the rim.
    logo.updateMatrixWorld();
    facing.set(0, 0, 1).transformDirection(logo.matrixWorld);
    toCam.copy(camera.position).sub(logo.position).normalize();
    const frontSide = facing.dot(toCam) >= 0;
    emblem.visible = frontSide;
    emblemBack.visible = !frontSide;

    renderer.render(scene, camera);
  });
}

function extrude(shape, depth, bevel) {
  const g = new THREE.ExtrudeGeometry(shape, {
    depth, bevelEnabled: true, bevelThickness: bevel, bevelSize: bevel * 0.8,
    bevelSegments: 4, curveSegments: 24,
  });
  g.translate(0, 0, -depth / 2);
  return g;
}

function rod(a, b, radius, material) {
  const len = a.distanceTo(b);
  const m = new THREE.Mesh(new THREE.CylinderGeometry(radius, radius, len, 10), material);
  m.position.copy(a).add(b).multiplyScalar(0.5);
  m.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), b.clone().sub(a).normalize());
  return m;
}

function faceTexture() {
  const s = 1024;
  const c = document.createElement('canvas');
  c.width = c.height = s;
  const g = c.getContext('2d');
  const grd = g.createRadialGradient(s * 0.4, s * 0.32, s * 0.04, s * 0.5, s * 0.5, s * 0.56);
  grd.addColorStop(0, '#3f9cff');
  grd.addColorStop(0.5, '#1561d4');
  grd.addColorStop(1, '#08358c');
  g.fillStyle = grd;
  g.fillRect(0, 0, s, s);
  // The soft horizon glow from the flat logo
  const glow = g.createLinearGradient(0, s * 0.45, 0, s * 0.62);
  glow.addColorStop(0, 'rgba(120,190,255,0)');
  glow.addColorStop(0.5, 'rgba(120,190,255,0.10)');
  glow.addColorStop(1, 'rgba(120,190,255,0)');
  g.fillStyle = glow;
  g.fillRect(0, 0, s, s);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  t.anisotropy = 8;
  return t;
}
