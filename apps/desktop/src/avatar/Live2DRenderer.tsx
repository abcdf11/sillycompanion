import { useEffect, useRef } from 'react';
import {
  drawAvatarFallback,
  loadCachedImage,
  publishCanvasMask,
  type AvatarDefinition,
  type AvatarRendererProps,
} from './types';

interface Model3Json {
  Version?: number;
  FileReferences?: {
    Moc?: string;
    Textures?: string[];
    Expressions?: Array<{ Name?: string; File?: string }>;
    Motions?: Record<string, Array<{ File?: string }>>;
  };
}

declare global {
  interface Window {
    Live2DCubismCore?: {
      Version?: { csmGetVersion?: () => number };
      Moc?: { fromArrayBuffer?: (buf: ArrayBuffer) => unknown };
    };
  }
}

/** Lazy-loaded Live2D Cubism (.model3.json) renderer with safe texture/silhouette fallback. */
export default function Live2DRenderer({
  definition,
  emotion,
  action,
  idleMotion = true,
  reducedMotion = false,
  speaking = false,
  motion,
  onMask,
}: AvatarRendererProps & { definition: Extract<AvatarDefinition, { kind: 'live2d' }> }) {
  const ref = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = ref.current!;
    const ctx = canvas.getContext('2d')!;
    let disposed = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const maskCanvas = document.createElement('canvas');
    maskCanvas.width = maskCanvas.height = 64;
    const maskCtx = maskCanvas.getContext('2d', { willReadFrequently: true })!;
    const animateIdle = idleMotion && !reducedMotion && !matchMedia('(prefers-reduced-motion: reduce)').matches;

    async function run() {
      const resp = await fetch(definition.modelUrl);
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const modelJson = (await resp.json()) as Model3Json;
      if (disposed) return;

      const base = definition.modelUrl.slice(0, definition.modelUrl.lastIndexOf('/') + 1);
      const texRel = modelJson.FileReferences?.Textures?.[0];
      let textureImg: HTMLImageElement | null = null;
      if (texRel) {
        try {
          const cleanTex = texRel.replace(/^\/+/, '');
          textureImg = await loadCachedImage(base + cleanTex);
        } catch {
          textureImg = null;
        }
      }
      if (disposed) return;

      const hasCore = Boolean(window.Live2DCubismCore?.Moc);
      const start = performance.now();
      let tick = 0;

      function frame() {
        if (disposed) return;
        const t = (performance.now() - start) / 1000;
        const input = motion?.current ?? { x: 0, y: 0, walking: false, amplitude: 0, perched: false };
        const amp = speaking ? input.amplitude : 0;
        const bob = animateIdle ? Math.sin(t * 2.1) * 4 : 0;
        const tilt = animateIdle ? input.x * 0.05 : 0;

        ctx.clearRect(0, 0, 480, 480);
        ctx.save();
        ctx.translate(240 + input.x * 6, 260 + bob + (definition.offsetY ?? 0));
        ctx.rotate(tilt);
        const s = (definition.scale ?? 1) * (1 + amp * 0.02);
        ctx.scale(s, s);

        if (textureImg) {
          const ratio = Math.min(360 / textureImg.width, 360 / textureImg.height);
          const w = textureImg.width * ratio;
          const h = textureImg.height * ratio;
          ctx.beginPath();
          ctx.roundRect(-w / 2, -h / 2, w, h, 24);
          ctx.clip();
          ctx.drawImage(textureImg, -w / 2, -h / 2, w, h);
        } else {
          const grad = ctx.createLinearGradient(0, -140, 0, 140);
          grad.addColorStop(0, '#c8b6f6');
          grad.addColorStop(1, '#7863a8');
          ctx.fillStyle = grad;
          ctx.beginPath();
          ctx.roundRect(-120, -140, 240, 280, 42);
          ctx.fill();
          ctx.fillStyle = '#141320';
          ctx.font = '700 22px sans-serif';
          ctx.textAlign = 'center';
          ctx.fillText('Live2D', 0, -18);
          ctx.font = '500 13px sans-serif';
          ctx.fillText(hasCore ? 'Cubism Core ready' : 'Cubism model parsed', 0, 10);
          ctx.fillText(`${emotion.toLowerCase()} · ${action.toLowerCase()}`, 0, 34);
          // Mouth indicator driven by viseme amplitude
          ctx.fillStyle = '#1b1628';
          ctx.beginPath();
          ctx.ellipse(0, 74, 18, 4 + amp * 16, 0, 0, Math.PI * 2);
          ctx.fill();
        }
        ctx.restore();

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
      if (!disposed) drawAvatarFallback(ctx, 'L2D', maskCanvas, maskCtx, onMask);
    });
    return () => {
      disposed = true;
      if (timer) clearTimeout(timer);
    };
  }, [definition, emotion, action, idleMotion, reducedMotion, speaking, motion, onMask]);

  return <canvas ref={ref} width={480} height={480} className="avatar-canvas" aria-label={`Live2D avatar, feeling ${emotion.toLowerCase()}`} role="img"/>;
}
