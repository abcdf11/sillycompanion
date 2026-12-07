import { useEffect, useRef, useState } from 'react';
import { sidecar } from '../lib/sidecar';
import {
  drawAvatarFallback,
  publishCanvasMask,
  type AvatarDefinition,
  type AvatarRendererProps,
} from './types';

declare global {
  interface Window {
    Live2DCubismCore?: {
      Version?: { csmGetVersion?: () => number };
      Moc?: { fromArrayBuffer?: (buf: ArrayBuffer) => unknown };
    };
  }
}

function loadScriptOnce(url: string): Promise<boolean> {
  return new Promise(resolve => {
    const script = document.createElement('script');
    script.src = url;
    script.async = true;
    script.dataset.cubismCore = '1';
    script.onload = () => {
      const ok = Boolean(window.Live2DCubismCore?.Moc);
      if (!ok) script.remove();
      resolve(ok);
    };
    script.onerror = () => {
      script.remove();
      resolve(false);
    };
    document.head.appendChild(script);
  });
}

async function ensureCubismCoreScript(): Promise<boolean> {
  if (window.Live2DCubismCore?.Moc) return true;
  if (typeof document === 'undefined') return false;
  document.querySelectorAll<HTMLScriptElement>('script[data-cubism-core]').forEach(el => el.remove());

  const candidates = [sidecar.cubismCoreUrl(), '/cubism/live2dcubismcore.min.js'].filter(Boolean);
  for (const url of candidates) {
    if (await loadScriptOnce(url)) return true;
  }
  return Boolean(window.Live2DCubismCore?.Moc);
}

/** Lazy-loaded Live2D Cubism (.model3.json) renderer with Pixi v6 + Cubism Core & safe 2D fallback. */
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
  const speakingRef = useRef(speaking);
  const actionRef = useRef({ action, seq: actionSequence });
  const [canvasGeneration, setCanvasGeneration] = useState(0);
  const kickLoopRef = useRef<(() => void) | null>(null);
  const modelHandleRef = useRef<{
    expression?: (name: string) => void;
    motion?: (group: string) => void;
  } | null>(null);

  speakingRef.current = speaking;

  useEffect(() => {
    if (speaking) kickLoopRef.current?.();
  }, [speaking]);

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
    const canvas = ref.current;
    if (!canvas) return;
    let disposed = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let rafId: number | undefined;
    let cleanupPixi: (() => void) | undefined;
    const maskCanvas = document.createElement('canvas');
    maskCanvas.width = maskCanvas.height = 64;
    const maskCtx = maskCanvas.getContext('2d', { willReadFrequently: true })!;
    const animateIdle = idleMotion && !reducedMotion && !matchMedia('(prefers-reduced-motion: reduce)').matches;

    const runPixiLive2D = async (): Promise<void> => {
      const hasCore = await ensureCubismCoreScript();
      if (disposed) return;
      if (!hasCore) {
        throw new Error('Cubism Core missing: upload live2dcubismcore.min.js in Avatars');
      }

      const [{ Renderer }, { Container }, live2dModule] = await Promise.all([
        import('@pixi/core'),
        import('@pixi/display'),
        import('pixi-live2d-display/cubism4'),
      ]);
      if (disposed) return;

      const Live2DModel = (live2dModule as unknown as {
        Live2DModel: {
          from: (url: string, opts?: Record<string, unknown>) => Promise<{
            width: number;
            height: number;
            scale: { set: (v: number) => void };
            anchor: { set: (x: number, y: number) => void };
            position: { set: (x: number, y: number) => void };
            focus?: (x: number, y: number) => void;
            expression?: (id: string) => void;
            motion?: (group: string) => void;
            update: (dt: number) => void;
            destroy: (opts?: Record<string, unknown>) => void;
            internalModel?: {
              on?: (ev: string, fn: () => void) => void;
              off?: (ev: string, fn: () => void) => void;
              coreModel?: {
                setParameterValueById?: (id: string, val: number) => void;
              };
            };
          }>;
        };
      }).Live2DModel;

      // Load and validate model assets BEFORE claiming a WebGL context on the canvas so 2D fallback remains possible.
      const model = await Live2DModel.from(definition.modelUrl, {
        autoInteract: false,
        autoUpdate: false,
      });
      if (disposed) {
        model.destroy({ texture: true, baseTexture: true });
        return;
      }

      const renderer = new Renderer({
        view: canvas,
        width: 480,
        height: 480,
        backgroundAlpha: 0,
        preserveDrawingBuffer: true,
      });
      const stage = new Container();
      const baseScale = Math.min(420 / Math.max(1, model.width), 420 / Math.max(1, model.height));
      model.scale.set(baseScale * (definition.scale ?? 1));
      model.anchor.set(0.5, 0.5);
      model.position.set(240, 250 + (definition.offsetY ?? 0));
      stage.addChild(model as unknown as Parameters<typeof stage.addChild>[0]);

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
      let lastFrame = start;

      const applyParameters = () => {
        const core = model.internalModel?.coreModel;
        if (!core?.setParameterValueById) return;
        const t = (performance.now() - start) / 1000;
        const input = motion?.current ?? { x: 0, y: 0, walking: false, amplitude: 0 };
        const isSpeaking = speakingRef.current;
        const amp = isSpeaking ? input.amplitude : 0;
        const viseme = isSpeaking ? input.viseme ?? (amp > 0.35 ? 'aa' : amp > 0.08 ? 'ih' : 'sil') : 'sil';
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
      };

      model.internalModel?.on?.('beforeModelUpdate', applyParameters);
      cleanupPixi = () => {
        model.internalModel?.off?.('beforeModelUpdate', applyParameters);
        modelHandleRef.current = null;
        try {
          model.destroy({ texture: true, baseTexture: true });
        } catch {
          /* ignore destroy errors */
        }
        try {
          renderer.destroy(false);
        } catch {
          /* ignore destroy errors */
        }
      };

      function tickModel() {
        if (disposed) return;
        const now = performance.now();
        const dtMs = Math.min(100, Math.max(1, now - lastFrame));
        lastFrame = now;
        const input = motion?.current ?? { x: 0, y: 0, walking: false, amplitude: 0 };
        if (animateIdle) {
          model.focus?.(240 + input.x * 160, 240 + input.y * 120);
        }
        model.update(dtMs);
        renderer.render(stage);
        if (tick++ % 4 === 0) {
          publishCanvasMask(canvas!, maskCanvas, maskCtx, onMask);
        }
        if (animateIdle || speakingRef.current) {
          rafId = requestAnimationFrame(tickModel);
        } else {
          rafId = undefined;
        }
      }

      kickLoopRef.current = () => {
        if (!disposed && rafId === undefined) tickModel();
      };
      tickModel();
    };

    async function runFallback(reason: string) {
      const ctx = canvas!.getContext('2d');
      if (!ctx) {
        // Canvas had a WebGL context locked before failure; force a fresh canvas element for 2D fallback.
        if (!disposed) setCanvasGeneration(g => g + 1);
        return;
      }

      // Never draw the model's texture atlas here: an atlas is the parts sheet, not the
      // character, and looks broken. Show what is missing instead.
      const lines = reason.includes('Cubism') || reason.includes('cubism')
        ? ['Needs Cubism Core', 'Avatars tab: add', 'live2dcubismcore.min.js']
        : ['Could not load model', reason.slice(0, 30), reason.slice(30, 60)];
      const start = performance.now();
      let tick = 0;

      function frame() {
        if (disposed || !ctx) return;
        const t = (performance.now() - start) / 1000;
        const input = motion?.current ?? { x: 0, y: 0, walking: false, amplitude: 0, perched: false };
        const amp = speakingRef.current ? input.amplitude : 0;
        const bob = animateIdle ? Math.sin(t * 2.1) * 4 : 0;
        const tilt = animateIdle ? input.x * 0.05 : 0;

        ctx.clearRect(0, 0, 480, 480);
        ctx.save();
        ctx.translate(240 + input.x * 6, 260 + bob + (definition.offsetY ?? 0));
        ctx.rotate(tilt);
        const s = (definition.scale ?? 1) * (1 + amp * 0.02);
        ctx.scale(s, s);

        {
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
          ctx.fillText('Live2D', 0, -24);
          ctx.font = '500 12px sans-serif';
          lines.filter(Boolean).forEach((line, i) => ctx.fillText(line, 0, 4 + i * 18));
          ctx.fillStyle = '#1b1628';
          ctx.beginPath();
          ctx.ellipse(0, 74, 18, 4 + amp * 16, 0, 0, Math.PI * 2);
          ctx.fill();
        }
        ctx.restore();

        if (tick++ % 3 === 0) publishCanvasMask(canvas!, maskCanvas, maskCtx, onMask);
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
        await runPixiLive2D();
      } catch (err) {
        console.error('[Live2DRenderer]', err);
        const msg = err instanceof Error ? err.message : 'Live2D preview fallback';
        await runFallback(msg);
      }
    }

    void run().catch(() => {
      const ctx = canvas.getContext('2d');
      if (!disposed && ctx) drawAvatarFallback(ctx, 'L2D', maskCanvas, maskCtx, onMask);
    });
    return () => {
      disposed = true;
      kickLoopRef.current = null;
      if (timer) clearTimeout(timer);
      if (rafId !== undefined) cancelAnimationFrame(rafId);
      cleanupPixi?.();
    };
  }, [
    definition.modelUrl,
    definition.scale,
    definition.offsetY,
    definition.mouthParam,
    definition.blinkParam,
    idleMotion,
    reducedMotion,
    motion,
    onMask,
    canvasGeneration,
  ]);

  return (
    <canvas
      key={`${definition.modelUrl}:${canvasGeneration}`}
      ref={ref}
      width={480}
      height={480}
      className="avatar-canvas"
      aria-label={`Live2D avatar, feeling ${emotion.toLowerCase()}`}
      role="img"
    />
  );
}
