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

async function ensureCubismCoreScript(): Promise<boolean> {
  if (window.Live2DCubismCore?.Moc) return true;
  if (typeof document === 'undefined') return false;
  return new Promise(resolve => {
    const existing = document.querySelector<HTMLScriptElement>('script[data-cubism-core]');
    if (existing) {
      resolve(Boolean(window.Live2DCubismCore?.Moc));
      return;
    }
    const script = document.createElement('script');
    script.src = '/cubism/live2dcubismcore.min.js';
    script.dataset.cubismCore = '1';
    script.onload = () => resolve(Boolean(window.Live2DCubismCore?.Moc));
    script.onerror = () => resolve(false);
    document.head.appendChild(script);
  });
}

/** Lazy-loaded Live2D Cubism (.model3.json) renderer with Pixi + Cubism Core & safe fallback. */
export default function Live2DRenderer({
  definition,
  emotion,
  action,
  actionSequence = 0,
  idleMotion = true,
  reducedMotion = false,
  speaking = false,
  motion,
  onMask,
}: AvatarRendererProps & { definition: Extract<AvatarDefinition, { kind: 'live2d' }> }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const emotionRef = useRef(emotion);
  const actionRef = useRef({ action, seq: actionSequence });
  const modelHandleRef = useRef<{
    expression?: (name: string) => void;
    motion?: (group: string) => void;
  } | null>(null);

  useEffect(() => {
    emotionRef.current = emotion;
    const mapped = definition.expressions?.[emotion] ?? emotion.toLowerCase();
    try {
      modelHandleRef.current?.expression?.(mapped);
    } catch {
      /* expression optional */
    }
  }, [emotion, definition.expressions]);

  useEffect(() => {
    actionRef.current = { action, seq: actionSequence };
    const mapped = definition.motions?.[action];
    if (mapped) {
      try {
        modelHandleRef.current?.motion?.(mapped);
      } catch {
        /* motion optional */
      }
    }
  }, [action, actionSequence, definition.motions]);

  useEffect(() => {
    const canvas = ref.current!;
    let disposed = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let rafId: number | undefined;
    let cleanupPixi: (() => void) | undefined;
    const maskCanvas = document.createElement('canvas');
    maskCanvas.width = maskCanvas.height = 64;
    const maskCtx = maskCanvas.getContext('2d', { willReadFrequently: true })!;
    const animateIdle = idleMotion && !reducedMotion && !matchMedia('(prefers-reduced-motion: reduce)').matches;

    async function runPixiLive2D(): Promise<boolean> {
      const hasCore = await ensureCubismCoreScript();
      if (!hasCore || disposed) return false;

      const [PIXI, live2dModule] = await Promise.all([
        import('pixi.js'),
        import('pixi-live2d-display/cubism4'),
      ]);
      if (disposed) return true;

      const pixiAny = PIXI as unknown as {
        Application: new (opts: Record<string, unknown>) => {
          stage: { addChild: (c: unknown) => void };
          render: () => void;
          destroy: (removeView?: boolean) => void;
        };
        Ticker: unknown;
      };
      const Live2DModel = (live2dModule as unknown as {
        Live2DModel: {
          registerTicker?: (t: unknown) => void;
          from: (url: string, opts?: Record<string, unknown>) => Promise<{
            width: number;
            height: number;
            scale: { set: (v: number) => void };
            anchor: { set: (x: number, y: number) => void };
            position: { set: (x: number, y: number) => void };
            focus?: (x: number, y: number) => void;
            expression?: (id: string) => void;
            motion?: (group: string) => void;
            internalModel?: {
              coreModel?: {
                setParameterValueById?: (id: string, val: number) => void;
              };
            };
          }>;
        };
      }).Live2DModel;

      Live2DModel.registerTicker?.(pixiAny.Ticker);
      const app = new pixiAny.Application({
        view: canvas,
        width: 480,
        height: 480,
        backgroundAlpha: 0,
        preserveDrawingBuffer: true,
        autoStart: false,
      });
      cleanupPixi = () => {
        modelHandleRef.current = null;
        app.destroy(false);
      };

      const model = await Live2DModel.from(definition.modelUrl, { autoInteract: false });
      if (disposed) return true;

      const baseScale = Math.min(420 / Math.max(1, model.width), 420 / Math.max(1, model.height));
      model.scale.set(baseScale * (definition.scale ?? 1));
      model.anchor.set(0.5, 0.5);
      model.position.set(240, 250 + (definition.offsetY ?? 0));
      app.stage.addChild(model);
      modelHandleRef.current = {
        expression: name => model.expression?.(name),
        motion: group => model.motion?.(group),
      };

      const mouthId = definition.mouthParam || 'ParamMouthOpenY';
      const blinkId = definition.blinkParam || 'ParamEyeLOpen';
      let tick = 0;
      let nextBlink = 2.5 + Math.random() * 2.5;
      let blinkEnd = 0;
      const start = performance.now();

      function tickModel() {
        if (disposed) return;
        const t = (performance.now() - start) / 1000;
        const input = motion?.current ?? { x: 0, y: 0, walking: false, amplitude: 0 };
        const amp = speaking ? input.amplitude : 0;
        const viseme = speaking ? input.viseme ?? (amp > 0.35 ? 'aa' : amp > 0.08 ? 'ih' : 'sil') : 'sil';

        if (animateIdle) {
          model.focus?.(240 + input.x * 160, 240 + input.y * 120);
        }

        const core = model.internalModel?.coreModel;
        if (core?.setParameterValueById) {
          const openY = viseme === 'sil' ? 0 : viseme === 'ih' || viseme === 'ee' ? Math.max(0.25, amp * 0.65) : Math.min(1, amp * 1.15);
          core.setParameterValueById(mouthId, openY);
          const form = viseme === 'ou' || viseme === 'oh' ? -0.6 : viseme === 'ee' ? 0.6 : 0.0;
          core.setParameterValueById('ParamMouthForm', form);

          if (t >= nextBlink) {
            blinkEnd = t + 0.16;
            nextBlink = t + 2.8 + Math.random() * 2.4;
          }
          const eyeOpen = animateIdle && t < blinkEnd ? 0 : 1;
          core.setParameterValueById(blinkId, eyeOpen);
          core.setParameterValueById('ParamEyeROpen', eyeOpen);
        }

        app.render();
        if (tick++ % 4 === 0) {
          publishCanvasMask(canvas, maskCanvas, maskCtx, onMask);
        }
        if (animateIdle || speaking) {
          rafId = requestAnimationFrame(tickModel);
        }
      }

      tickModel();
      return true;
    }

    async function runFallback() {
      const ctx = canvas.getContext('2d');
      if (!ctx) return;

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

      const start = performance.now();
      let tick = 0;

      function frame() {
        if (disposed || !ctx) return;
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
          ctx.fillText('Add live2dcubismcore.min.js', 0, 10);
          ctx.fillText(`${emotionRef.current.toLowerCase()} · ${actionRef.current.action.toLowerCase()}`, 0, 34);
          ctx.fillStyle = '#1b1628';
          ctx.beginPath();
          ctx.ellipse(0, 74, 18, 4 + amp * 16, 0, 0, Math.PI * 2);
          ctx.fill();
        }
        ctx.restore();

        if (tick++ % 3 === 0) publishCanvasMask(canvas, maskCanvas, maskCtx, onMask);
        if (animateIdle || speaking) timer = setTimeout(frame, speaking ? 50 : 83);
      }
      frame();
    }

    async function run() {
      try {
        if (await runPixiLive2D()) return;
      } catch {
        /* Fallback when pixi-live2d-display or Cubism Core SDK isn't present */
      }
      await runFallback();
    }

    void run().catch(() => {
      const ctx = canvas.getContext('2d');
      if (!disposed && ctx) drawAvatarFallback(ctx, 'L2D', maskCanvas, maskCtx, onMask);
    });
    return () => {
      disposed = true;
      if (timer) clearTimeout(timer);
      if (rafId !== undefined) cancelAnimationFrame(rafId);
      cleanupPixi?.();
    };
  }, [definition, idleMotion, reducedMotion, speaking, motion, onMask]);

  return <canvas ref={ref} width={480} height={480} className="avatar-canvas" aria-label={`Live2D avatar, feeling ${emotion.toLowerCase()}`} role="img"/>;
}
