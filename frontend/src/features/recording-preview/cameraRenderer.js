import * as T from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { assetLifetime, readAsset } from './previewAssets.js';

const BASE = '/recording-preview/camera-assets/';

// A single fixed idle pose is projected afresh for every setting. No animation
// bank, game session, full map, or FOV-indexed screenshots are loaded here.
export function createCameraRenderer(canvas, onReady, onError) {
  const resources = assetLifetime();
  const controller = new AbortController();
  const renderer = new T.WebGLRenderer({ canvas, alpha: true, antialias: true, powerPreference: 'low-power' });
  renderer.setClearColor(0, 0);
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.5));
  renderer.toneMapping = T.ACESFilmicToneMapping;
  const scene = new T.Scene();
  const camera = new T.PerspectiveCamera(50, 16 / 9, .002, 5);
  camera.rotation.y = Math.PI;
  // Same measured reference offsets as the BOT room: x=2.5, y=2, z=-2.
  camera.position.set(2.5, 2, -2).multiplyScalar(.0254);
  scene.add(new T.HemisphereLight(0xe1ebff, 0xc1a385, 1.4));
  const sun = new T.DirectionalLight(0xffe3be, 2.5);
  sun.position.set(-1, 2, -1);
  scene.add(sun);
  let ready = false, closed = false, frame = 0, settings;

  function draw() {
    frame = 0;
    if (closed || !settings) return;
    renderer.clear();
    if (!ready || settings.thirdPerson) return;
    camera.fov = settings.verticalViewmodel;
    camera.aspect = settings.aspect;
    camera.updateProjectionMatrix();
    renderer.render(scene, camera);
    canvas.dataset.renderedFov = String(settings.projectedViewmodel);
  }
  function invalidate() {
    if (!closed && !frame) frame = requestAnimationFrame(draw);
  }
  async function model(name) {
    const bytes = await readAsset(name, controller.signal, BASE);
    controller.signal.throwIfAborted();
    const gltf = await new GLTFLoader().parseAsync(bytes, '');
    gltf.scene.traverse(node => {
      if (node.skeleton) resources.own(node.skeleton);
      if (!node.isMesh) return;
      node.frustumCulled = false;
      resources.own(node.geometry);
      for (const material of Array.isArray(node.material) ? node.material : [node.material]) {
        resources.own(material);
        for (const texture of Object.values(material).filter(value => value?.isTexture)) {
          resources.own(texture);
          if (texture.image?.close) resources.own(texture.image);
        }
      }
    });
    controller.signal.throwIfAborted();
    return gltf.scene;
  }
  Promise.all([model('arms.glb.gz'), model('rifle.glb.gz'),
    readAsset('idle.json', controller.signal, BASE),
    fetch(BASE + 'idle.bin', { signal: controller.signal }).then(response => {
      if (!response.ok) throw new Error('持枪姿态资源缺失');
      return response.arrayBuffer();
    }),
  ]).then(([arms, rifle, pose, buffer]) => {
    if (closed) return;
    const samples = new Float32Array(buffer);
    if (samples.length !== 7 * (pose.arms.length + pose.gun.length)) throw new Error('持枪姿态资源不完整');
    const position = new T.Vector3(), rotation = new T.Quaternion(), scale = new T.Vector3(1, 1, 1);
    let offset = 0;
    for (const [root, names] of [[arms, pose.arms], [rifle, pose.gun]]) {
      scene.add(root);
      const nodes = new Map();
      root.traverse(node => nodes.set(node.name.toLowerCase(), node));
      for (const name of names) {
        const node = nodes.get(name.toLowerCase());
        if (node) {
          node.matrixWorldAutoUpdate = false;
          node.matrixWorld.compose(position.fromArray(samples, offset), rotation.fromArray(samples, offset + 3), scale);
          node.matrixWorldNeedsUpdate = true;
        }
        offset += 7;
      }
    }
    ready = true;
    onReady();
    invalidate();
  }).catch(error => { if (!closed) onError(error); });
  return {
    update(next) { settings = next; invalidate(); },
    resize() {
      const bounds = canvas.getBoundingClientRect();
      if (!bounds.width || !bounds.height || closed) return;
      renderer.setSize(Math.round(bounds.width), Math.round(bounds.height), false);
      camera.aspect = settings?.aspect || 16 / 9;
      camera.updateProjectionMatrix();
      invalidate();
    },
    dispose() {
      closed = true;
      controller.abort();
      cancelAnimationFrame(frame);
      resources.dispose();
      renderer.dispose();
    },
  };
}
