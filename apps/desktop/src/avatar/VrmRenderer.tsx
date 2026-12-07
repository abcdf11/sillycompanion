import { useEffect, useRef } from 'react';
import {
  drawAvatarFallback,
  publishCanvasMask,
  type AvatarDefinition,
  type AvatarRendererProps,
} from './types';

interface GltfChunkMesh {
  positions: Float32Array;
  normals: Float32Array;
  indices: Uint16Array | Uint32Array | null;
}

const VRM_EXPRESSION_MAP: Record<string, string> = {
  HAPPY: 'happy',
  SHY: 'relaxed',
  SMUG: 'relaxed',
  ANGRY: 'angry',
  SAD: 'sad',
  SURPRISED: 'surprised',
  CHAOTIC: 'surprised',
  DEADPAN: 'neutral',
  THINKING: 'neutral',
  NEUTRAL: 'neutral',
};

/** Parse binary GLB/VRM header + JSON + BIN chunks as a zero-dependency WebGL2 fallback. */
function parseGlbMeshes(buffer: ArrayBuffer): GltfChunkMesh[] {
  const view = new DataView(buffer);
  if (buffer.byteLength < 20 || view.getUint32(0, true) !== 0x46546c67) {
    throw new Error('Not a valid binary GLB/VRM file.');
  }
  let offset = 12;
  let gltf: Record<string, unknown> | null = null;
  let binOffset = 0;
  let binLength = 0;

  while (offset + 8 <= buffer.byteLength) {
    const chunkLen = view.getUint32(offset, true);
    const chunkType = view.getUint32(offset + 4, true);
    const dataStart = offset + 8;
    if (dataStart + chunkLen > buffer.byteLength) break;
    if (chunkType === 0x4e4f534a) {
      const jsonStr = new TextDecoder().decode(new Uint8Array(buffer, dataStart, chunkLen));
      gltf = JSON.parse(jsonStr) as Record<string, unknown>;
    } else if (chunkType === 0x004e4942) {
      binOffset = dataStart;
      binLength = chunkLen;
    }
    offset = dataStart + chunkLen;
  }

  if (!gltf || !binLength) return [];
  const accessors = (gltf.accessors ?? []) as Array<Record<string, unknown>>;
  const bufferViews = (gltf.bufferViews ?? []) as Array<Record<string, unknown>>;
  const meshes = (gltf.meshes ?? []) as Array<{ primitives?: Array<Record<string, unknown>> }>;

  function readAccessor(idx: number): Float32Array | Uint16Array | Uint32Array | null {
    const acc = accessors[idx];
    if (!acc) return null;
    const bv = bufferViews[Number(acc.bufferView ?? -1)];
    if (!bv) return null;
    const byteOffset = binOffset + Number(bv.byteOffset ?? 0) + Number(acc.byteOffset ?? 0);
    const count = Number(acc.count ?? 0);
    const comp = Number(acc.componentType ?? 5126);
    const typeName = String(acc.type ?? 'SCALAR');
    const comps = typeName === 'VEC3' ? 3 : typeName === 'VEC2' ? 2 : typeName === 'VEC4' ? 4 : 1;
    const len = count * comps;
    if (comp === 5126 && byteOffset + len * 4 <= buffer.byteLength) {
      return new Float32Array(buffer.slice(byteOffset, byteOffset + len * 4));
    }
    if (comp === 5123 && byteOffset + len * 2 <= buffer.byteLength) {
      return new Uint16Array(buffer.slice(byteOffset, byteOffset + len * 2));
    }
    if (comp === 5125 && byteOffset + len * 4 <= buffer.byteLength) {
      return new Uint32Array(buffer.slice(byteOffset, byteOffset + len * 4));
    }
    return null;
  }

  const out: GltfChunkMesh[] = [];
  for (const mesh of meshes.slice(0, 12)) {
    for (const prim of mesh.primitives ?? []) {
      const attrs = (prim.attributes ?? {}) as Record<string, number>;
      if (attrs.POSITION === undefined) continue;
      const pos = readAccessor(attrs.POSITION);
      if (!(pos instanceof Float32Array) || pos.length < 9) continue;
      const normRaw = attrs.NORMAL !== undefined ? readAccessor(attrs.NORMAL) : null;
      const normals =
        normRaw instanceof Float32Array && normRaw.length === pos.length
          ? normRaw
          : new Float32Array(pos.length).fill(0.5);
      const idxRaw = prim.indices !== undefined ? readAccessor(Number(prim.indices)) : null;
      const indices = idxRaw instanceof Uint16Array || idxRaw instanceof Uint32Array ? idxRaw : null;
      out.push({ positions: pos, normals, indices });
    }
  }
  return out;
}

const VERT_SRC = `#version 300 es
in vec3 aPos;
in vec3 aNorm;
uniform float uYaw;
uniform float uPitch;
uniform float uScale;
uniform float uBob;
uniform vec3 uCenter;
out vec3 vNorm;
void main() {
  vec3 p = (aPos - uCenter) * uScale;
  float cy = cos(uYaw), sy = sin(uYaw);
  float cp = cos(uPitch), sp = sin(uPitch);
  vec3 r1 = vec3(cy * p.x + sy * p.z, p.y, -sy * p.x + cy * p.z);
  vec3 r2 = vec3(r1.x, cp * r1.y - sp * r1.z + uBob, sp * r1.y + cp * r1.z);
  vec3 n1 = vec3(cy * aNorm.x + sy * aNorm.z, aNorm.y, -sy * aNorm.x + cy * aNorm.z);
  vNorm = normalize(vec3(n1.x, cp * n1.y - sp * n1.z, sp * n1.y + cp * n1.z));
  float z = r2.z + 2.4;
  gl_Position = vec4(r2.x * 1.4, r2.y * 1.4, r2.z * 0.2, max(0.3, z));
}`;

const FRAG_SRC = `#version 300 es
precision mediump float;
in vec3 vNorm;
uniform vec3 uTint;
out vec4 outColor;
void main() {
  vec3 lightDir = normalize(vec3(0.4, 0.7, 0.8));
  float diff = clamp(dot(normalize(vNorm), lightDir), 0.15, 1.0);
  vec3 col = uTint * (0.38 + 0.62 * diff);
  outColor = vec4(col, 1.0);
}`;

/** Lazy-loaded real Three.js + @pixiv/three-vrm renderer with WebGL2 silhouette fallback. */
export default function VrmRenderer({
  definition,
  emotion,
  action,
  actionSequence = 0,
  idleMotion = true,
  reducedMotion = false,
  speaking = false,
  motion,
  onMask,
}: AvatarRendererProps & { definition: Extract<AvatarDefinition, { kind: 'vrm' }> }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const emotionRef = useRef(emotion);
  const speakingRef = useRef(speaking);
  const expressionsRef = useRef(definition.expressions);
  const actionRef = useRef({ action, seq: actionSequence, startedAt: performance.now() });
  const kickLoopRef = useRef<(() => void) | null>(null);

  speakingRef.current = speaking;
  expressionsRef.current = definition.expressions;

  useEffect(() => {
    if (speaking) kickLoopRef.current?.();
  }, [speaking]);

  useEffect(() => {
    emotionRef.current = emotion;
  }, [emotion]);

  useEffect(() => {
    actionRef.current = { action, seq: actionSequence, startedAt: performance.now() };
  }, [action, actionSequence]);

  useEffect(() => {
    const canvas = ref.current!;
    let disposed = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let rafId: number | undefined;
    let rendererDispose: (() => void) | undefined;
    const maskCanvas = document.createElement('canvas');
    maskCanvas.width = maskCanvas.height = 64;
    const maskCtx = maskCanvas.getContext('2d', { willReadFrequently: true })!;
    const animateIdle = idleMotion && !reducedMotion && !matchMedia('(prefers-reduced-motion: reduce)').matches;

    function fallback(label: string) {
      const ctx2d = canvas.getContext('2d');
      if (ctx2d) drawAvatarFallback(ctx2d, label, maskCanvas, maskCtx, onMask);
    }

    async function runThreeVrm(): Promise<boolean> {
      const [THREE, { GLTFLoader }, threeVrm] = await Promise.all([
        import('three'),
        import('three/examples/jsm/loaders/GLTFLoader.js'),
        import('@pixiv/three-vrm'),
      ]);
      if (disposed) return true;

      const renderer = new THREE.WebGLRenderer({
        canvas,
        alpha: true,
        antialias: true,
        preserveDrawingBuffer: true,
      });
      renderer.setSize(480, 480, false);
      renderer.setPixelRatio(1);
      renderer.setClearColor(0x000000, 0);
      rendererDispose = () => renderer.dispose();

      const scene = new THREE.Scene();
      const camera = new THREE.PerspectiveCamera(28, 1, 0.1, 20);
      camera.position.set(0, definition.cameraY ?? 1.25, definition.cameraDistance ?? 1.65);

      const hemi = new THREE.HemisphereLight(0xf6f3ff, 0x3b3556, 1.15);
      const dir = new THREE.DirectionalLight(0xffffff, 1.35);
      dir.position.set(1.2, 2.1, 2.4);
      scene.add(hemi, dir);

      const loader = new GLTFLoader();
      loader.register(parser => new threeVrm.VRMLoaderPlugin(parser));
      const gltf = await loader.loadAsync(definition.modelUrl);
      if (disposed) return true;

      const vrm = gltf.userData.vrm as {
        scene: InstanceType<typeof THREE.Group>;
        expressionManager?: { setValue: (name: string, val: number) => void; resetValues?: () => void };
        lookAt?: { target?: InstanceType<typeof THREE.Object3D> };
        humanoid?: { getNormalizedBoneNode: (name: string) => InstanceType<typeof THREE.Object3D> | null };
        update: (dt: number) => void;
      } | undefined;

      if (!vrm) {
        return false;
      }

      threeVrm.VRMUtils?.removeUnnecessaryVertices?.(gltf.scene);
      threeVrm.VRMUtils?.removeUnnecessaryJoints?.(gltf.scene);
      vrm.scene.rotation.y = Math.PI;
      const scale = definition.scale ?? 1;
      vrm.scene.scale.setScalar(scale);
      vrm.scene.position.y = (definition.offsetY ?? 0) * 0.005;
      scene.add(vrm.scene);

      const lookTarget = new THREE.Object3D();
      lookTarget.position.set(0, definition.cameraY ?? 1.25, 2.0);
      scene.add(lookTarget);
      if (vrm.lookAt) vrm.lookAt.target = lookTarget;

      let previous = performance.now();
      let nextBlink = 2.5 + Math.random() * 2.5;
      let blinkEnd = 0;
      let tick = 0;
      const start = previous;

      function tickVrm() {
        if (disposed || !vrm) return;
        const now = performance.now();
        const dt = Math.min(0.05, (now - previous) / 1000);
        const t = (now - start) / 1000;
        previous = now;

        const input = motion?.current ?? { x: 0, y: 0, walking: false, amplitude: 0 };
        const amp = speakingRef.current ? input.amplitude : 0;
        const viseme = speakingRef.current ? input.viseme ?? (amp > 0.35 ? 'aa' : amp > 0.08 ? 'ih' : 'sil') : 'sil';

        lookTarget.position.set(input.x * 1.1, (definition.cameraY ?? 1.25) - input.y * 0.55, 2.0);
        if (animateIdle) {
          vrm.scene.position.y = (definition.offsetY ?? 0) * 0.005 + Math.sin(t * 2.0) * 0.012;
          const actAge = (now - actionRef.current.startedAt) / 1000;
          if (!reducedMotion && actAge < 0.7) {
            const p = (actAge / 0.7) * Math.PI;
            if (actionRef.current.action === 'JUMP') vrm.scene.position.y += Math.sin(p) * 0.14;
            if (actionRef.current.action === 'NOD') vrm.scene.rotation.x = Math.sin(p * 2) * 0.08;
            if (actionRef.current.action === 'WAVE') vrm.scene.rotation.z = Math.sin(p * 2) * 0.06;
          } else {
            vrm.scene.rotation.x = 0;
            vrm.scene.rotation.z = 0;
          }
        }

        if (vrm.expressionManager) {
          for (const key of ['happy', 'angry', 'sad', 'relaxed', 'surprised', 'aa', 'ih', 'ou', 'ee', 'oh', 'blink']) {
            try {
              vrm.expressionManager.setValue(key, 0);
            } catch {
              /* expression not present on model */
            }
          }
          const customExpr = expressionsRef.current?.[emotionRef.current];
          const exprName = customExpr || VRM_EXPRESSION_MAP[emotionRef.current] || 'neutral';
          if (exprName && exprName !== 'neutral') {
            try {
              vrm.expressionManager.setValue(exprName, 0.85);
            } catch {
              /* ignore missing preset */
            }
          }
          if (t >= nextBlink) {
            blinkEnd = t + 0.16;
            nextBlink = t + 2.8 + Math.random() * 2.4;
          }
          if (animateIdle && t < blinkEnd) {
            try {
              vrm.expressionManager.setValue('blink', 1);
            } catch {
              /* ignore */
            }
          }
          if (viseme !== 'sil' && amp > 0.04) {
            try {
              vrm.expressionManager.setValue(viseme, Math.min(1, Math.max(0.25, amp * 1.15)));
            } catch {
              try {
                vrm.expressionManager.setValue('aa', Math.min(1, amp));
              } catch {
                /* ignore */
              }
            }
          }
        }

        vrm.update(dt);
        renderer.render(scene, camera);
        if (tick++ % 4 === 0) {
          publishCanvasMask(canvas, maskCanvas, maskCtx, onMask);
        }
        if (animateIdle || speakingRef.current) {
          rafId = requestAnimationFrame(tickVrm);
        } else {
          rafId = undefined;
        }
      }

      kickLoopRef.current = () => {
        if (!disposed && rafId === undefined) tickVrm();
      };
      tickVrm();
      return true;
    }

    async function runGlbFallback() {
      const resp = await fetch(definition.modelUrl);
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const buf = await resp.arrayBuffer();
      if (disposed) return;

      const meshes = parseGlbMeshes(buf);
      const glCtx = canvas.getContext('webgl2', { alpha: true, premultipliedAlpha: false, preserveDrawingBuffer: true });
      if (!glCtx || meshes.length === 0) {
        fallback('VRM');
        return;
      }
      const gl = glCtx;

      const compile = (type: number, src: string) => {
        const sh = gl.createShader(type)!;
        gl.shaderSource(sh, src);
        gl.compileShader(sh);
        if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) throw new Error('Shader compile failed');
        return sh;
      };
      const prog = gl.createProgram()!;
      gl.attachShader(prog, compile(gl.VERTEX_SHADER, VERT_SRC));
      gl.attachShader(prog, compile(gl.FRAGMENT_SHADER, FRAG_SRC));
      gl.linkProgram(prog);
      gl.useProgram(prog);

      let minX = Infinity, minY = Infinity, minZ = Infinity;
      let maxX = -Infinity, maxY = -Infinity, maxZ = -Infinity;
      for (const m of meshes) {
        for (let i = 0; i < m.positions.length; i += 3) {
          minX = Math.min(minX, m.positions[i]);
          minY = Math.min(minY, m.positions[i + 1]);
          minZ = Math.min(minZ, m.positions[i + 2]);
          maxX = Math.max(maxX, m.positions[i]);
          maxY = Math.max(maxY, m.positions[i + 1]);
          maxZ = Math.max(maxZ, m.positions[i + 2]);
        }
      }
      const center = [(minX + maxX) / 2, (minY + maxY) / 2, (minZ + maxZ) / 2];
      const span = Math.max(0.01, maxX - minX, maxY - minY, maxZ - minZ);
      const normScale = (1.6 / span) * (definition.scale ?? 1);

      const gpuMeshes = meshes.map(m => {
        const vao = gl.createVertexArray()!;
        gl.bindVertexArray(vao);
        const pb = gl.createBuffer()!;
        gl.bindBuffer(gl.ARRAY_BUFFER, pb);
        gl.bufferData(gl.ARRAY_BUFFER, m.positions, gl.STATIC_DRAW);
        const aPos = gl.getAttribLocation(prog, 'aPos');
        gl.enableVertexAttribArray(aPos);
        gl.vertexAttribPointer(aPos, 3, gl.FLOAT, false, 0, 0);

        const nb = gl.createBuffer()!;
        gl.bindBuffer(gl.ARRAY_BUFFER, nb);
        gl.bufferData(gl.ARRAY_BUFFER, m.normals, gl.STATIC_DRAW);
        const aNorm = gl.getAttribLocation(prog, 'aNorm');
        if (aNorm >= 0) {
          gl.enableVertexAttribArray(aNorm);
          gl.vertexAttribPointer(aNorm, 3, gl.FLOAT, false, 0, 0);
        }

        let ib: WebGLBuffer | null = null;
        let idxType: number = gl.UNSIGNED_SHORT;
        if (m.indices) {
          ib = gl.createBuffer();
          gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, ib);
          gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, m.indices, gl.STATIC_DRAW);
          idxType = m.indices instanceof Uint32Array ? gl.UNSIGNED_INT : gl.UNSIGNED_SHORT;
        }
        return { vao, count: m.indices ? m.indices.length : m.positions.length / 3, indexed: Boolean(m.indices), idxType };
      });

      const uYaw = gl.getUniformLocation(prog, 'uYaw');
      const uPitch = gl.getUniformLocation(prog, 'uPitch');
      const uScale = gl.getUniformLocation(prog, 'uScale');
      const uBob = gl.getUniformLocation(prog, 'uBob');
      const uCenter = gl.getUniformLocation(prog, 'uCenter');
      const uTint = gl.getUniformLocation(prog, 'uTint');

      const emotionTint: Record<string, [number, number, number]> = {
        HAPPY: [0.92, 0.78, 0.98],
        SMUG: [0.82, 0.72, 0.96],
        CHAOTIC: [0.98, 0.65, 0.85],
        DEADPAN: [0.68, 0.74, 0.86],
        THINKING: [0.74, 0.82, 0.96],
      };

      const start = performance.now();
      let tick = 0;

      function frame() {
        if (disposed) return;
        const t = (performance.now() - start) / 1000;
        const input = motion?.current ?? { x: 0, y: 0, walking: false, amplitude: 0 };
        const amp = speakingRef.current ? input.amplitude : 0;
        const yaw = input.x * 0.45 + (animateIdle ? Math.sin(t * 0.9) * 0.08 : 0);
        const pitch = -input.y * 0.25;
        const bob = (animateIdle ? Math.sin(t * 2.2) * 0.03 : 0) + amp * 0.04;
        const tint = emotionTint[emotionRef.current] ?? [0.85, 0.78, 0.96];

        gl.viewport(0, 0, 480, 480);
        gl.enable(gl.DEPTH_TEST);
        gl.clearColor(0, 0, 0, 0);
        gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
        gl.useProgram(prog);
        gl.uniform1f(uYaw, yaw);
        gl.uniform1f(uPitch, pitch);
        gl.uniform1f(uScale, normScale);
        gl.uniform1f(uBob, bob);
        gl.uniform3f(uCenter, center[0], center[1], center[2]);
        gl.uniform3f(uTint, tint[0], tint[1], tint[2]);

        for (const gm of gpuMeshes) {
          gl.bindVertexArray(gm.vao);
          if (gm.indexed) gl.drawElements(gl.TRIANGLES, gm.count, gm.idxType, 0);
          else gl.drawArrays(gl.TRIANGLES, 0, gm.count);
        }

        if (tick++ % 3 === 0) publishCanvasMask(canvas, maskCanvas, maskCtx, onMask);
        if (animateIdle || speakingRef.current) timer = setTimeout(frame, speakingRef.current ? 50 : 83);
        else timer = undefined;
      }
      kickLoopRef.current = () => {
        if (!disposed && timer === undefined) frame();
      };
      frame();
    }

    async function run() {
      try {
        const rendered = await runThreeVrm();
        if (rendered || disposed) return;
      } catch {
        /* Fall back cleanly to built-in WebGL2 GLB loader if three/three-vrm isn't installed */
      }
      await runGlbFallback();
    }

    void run().catch(() => {
      if (!disposed) fallback('VRM');
    });
    return () => {
      disposed = true;
      kickLoopRef.current = null;
      if (timer) clearTimeout(timer);
      if (rafId !== undefined) cancelAnimationFrame(rafId);
      rendererDispose?.();
    };
  }, [
    definition.modelUrl,
    definition.scale,
    definition.offsetY,
    definition.cameraDistance,
    definition.cameraY,
    idleMotion,
    reducedMotion,
    motion,
    onMask,
  ]);

  return <canvas key={definition.modelUrl} ref={ref} width={480} height={480} className="avatar-canvas" aria-label={`3D VRM avatar, feeling ${emotion.toLowerCase()}`} role="img"/>;
}
