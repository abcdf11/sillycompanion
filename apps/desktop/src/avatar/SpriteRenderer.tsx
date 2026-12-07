import { useEffect, useRef } from 'react';
import {
  drawAvatarFallback,
  loadCachedImage,
  publishCanvasMask,
  type AvatarDefinition,
  type AvatarRendererProps,
} from './types';

export function SpriteRenderer({
  definition,
  emotion,
  action,
  actionSequence = 0,
  reducedMotion = false,
  motion,
  onMask,
}: AvatarRendererProps & { definition: Extract<AvatarDefinition, { kind: 'sprite' }> }) {
  const ref = useRef<HTMLCanvasElement>(null);

  const animationsSig = JSON.stringify(definition.animations ?? {});

  useEffect(() => {
    const canvas = ref.current!;
    const ctx = canvas.getContext('2d')!;
    ctx.clearRect(0, 0, 480, 480);
    let disposed = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const maskCanvas = document.createElement('canvas');
    maskCanvas.width = maskCanvas.height = 64;
    const maskCtx = maskCanvas.getContext('2d', { willReadFrequently: true })!;
    const isPerched = Boolean(motion?.current?.perched);
    const isWalking = Boolean(motion?.current?.walking);
    const packScale = definition.scale ?? 1;
    const packOffsetY = definition.offsetY ?? 0;

    async function run() {
      const img = await loadCachedImage(definition.source);
      if (disposed) return;
      const anims = definition.animations ?? {};
      const clip =
        anims[action] ??
        (isWalking ? anims.WALK : undefined) ??
        (isPerched ? anims.SIT : undefined) ??
        anims[emotion] ??
        anims.IDLE ?? { frames: [0], fps: 1, loop: false };

      let cursor = 0;
      const frames = reducedMotion ? [clip.frames[0] ?? 0] : clip.frames;

      function frame() {
        if (disposed) return;
        const index = frames[cursor] ?? 0;
        const fw = img.width / Math.max(1, definition.columns);
        const fh = img.height / Math.max(1, definition.rows);
        const ratio = Math.min(480 / fw, 480 / fh) * packScale;
        const w = fw * ratio;
        const h = fh * ratio;
        ctx.clearRect(0, 0, 480, 480);
        ctx.drawImage(
          img,
          (index % definition.columns) * fw,
          Math.floor(index / definition.columns) * fh,
          fw,
          fh,
          (480 - w) / 2,
          480 - h + packOffsetY,
          w,
          h,
        );
        publishCanvasMask(canvas, maskCanvas, maskCtx, onMask);
        cursor++;
        if (cursor >= frames.length) {
          if (!clip.loop) return;
          cursor = 0;
        }
        if (frames.length > 1) {
          timer = setTimeout(frame, 1000 / Math.max(1, Math.min(24, clip.fps)));
        }
      }
      frame();
    }

    void run().catch(() => {
      if (!disposed) drawAvatarFallback(ctx, '?', maskCanvas, maskCtx, onMask);
    });
    return () => {
      disposed = true;
      if (timer) clearTimeout(timer);
    };
  }, [definition.source, definition.columns, definition.rows, definition.scale, definition.offsetY, animationsSig, emotion, action, actionSequence, reducedMotion, motion, onMask]);

  return <canvas key={definition.source} ref={ref} width={480} height={480} className="avatar-canvas" aria-label={`Sprite avatar, feeling ${emotion.toLowerCase()}`} role="img"/>;
}
