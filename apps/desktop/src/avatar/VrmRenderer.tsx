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

/** Parse binary GLB/VRM header + JSON + BIN chunks into renderable triangle meshes. */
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

/** Lazy-loaded WebGL2 3D VRM/GLB renderer with zero external 3D library dependency. */
export default function VrmRenderer({
  definition,
  emotion,
  idleMotion = true,
  reducedMotion = false,
  speaking = false,
  motion,
  onMask,
}: AvatarRendererProps & { definition: Extract<AvatarDefinition, { kind: 'vrm' }> }) {
  const ref = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = ref.current!;
    let disposed = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const maskCanvas = document.createElement('canvas');
    maskCanvas.width = maskCanvas.height = 64;
    const maskCtx = maskCanvas.getContext('2d', { willReadFrequently: true })!;
    const animateIdle = idleMotion && !reducedMotion && !matchMedia('(prefers-reduced-motion: reduce)').matches;

    function fallback(label: string) {
      const ctx2d = canvas.getContext('2d');
      if (ctx2d) drawAvatarFallback(ctx2d, label, maskCanvas, maskCtx, onMask);
    }

    async function run() {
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

      // Compute normalized bounds across all meshes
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
        const amp = speaking ? input.amplitude : 0;
        const yaw = input.x * 0.45 + (animateIdle ? Math.sin(t * 0.9) * 0.08 : 0);
        const pitch = -input.y * 0.25;
        const bob = (animateIdle ? Math.sin(t * 2.2) * 0.03 : 0) + amp * 0.04;
        const tint = emotionTint[emotion] ?? [0.85, 0.78, 0.96];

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

        if (tick++ % 3 === 0) {
          publishCanvasMask(canvas, maskCanvas, maskCtx, onMask);
        }
        if (animateIdle || speaking) {
          timer = setTimeout(frame, speaking ? 50 : 83);
        }
      }
      frame();
    }

    void run().catch(() => {
      if (!disposed) fallback('VRM');
    });
    return () => {
      disposed = true;
      if (timer) clearTimeout(timer);
    };
  }, [definition, emotion, idleMotion, reducedMotion, speaking, motion, onMask]);

  return <canvas ref={ref} width={480} height={480} className="avatar-canvas" aria-label={`3D VRM avatar, feeling ${emotion.toLowerCase()}`} role="img"/>;
}
