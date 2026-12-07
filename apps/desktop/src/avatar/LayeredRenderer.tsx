import { useEffect, useRef } from 'react';
import {
  drawAvatarFallback,
  loadCachedImage,
  publishCanvasMask,
  type AvatarDefinition,
  type AvatarRendererProps,
} from './types';

class Spring {
  value = 0;
  velocity = 0;
  step(target: number, dt: number) {
    this.velocity += (140 * (target - this.value) - 15 * this.velocity) * dt;
    this.value += this.velocity * dt;
    return this.value;
  }
}

const LAYER_NAMES = [
  'back_hair',
  'body',
  'head_base',
  'blush',
  'eye_whites',
  'pupils',
  'eyelids_normal',
  'eyelids_happy',
  'eyelids_half',
  'eyelids_closed',
  'eyelids_chaotic',
  'blindfold',
  'eyebrows_neutral',
  'eyebrows_happy',
  'eyebrows_smug',
  'eyebrows_thinking',
  'eyebrows_chaotic',
  'eyebrows_deadpan',
  'mouth_closed_happy',
  'mouth_closed_smug',
  'mouth_closed_thinking',
  'mouth_closed_chaotic',
  'mouth_closed_deadpan',
  'mouth_half',
  'mouth_open',
  'front_hair',
  'accessories',
] as const;

const MOOD_MAP: Record<string, string> = {
  HAPPY: 'happy',
  SHY: 'happy',
  SAD: 'deadpan',
  ANGRY: 'deadpan',
  SURPRISED: 'chaotic',
  SMUG: 'smug',
  THINKING: 'thinking',
  CHAOTIC: 'chaotic',
  DEADPAN: 'deadpan',
};

export function LayeredRenderer({
  definition,
  emotion,
  action,
  actionSequence = 0,
  blindfold = false,
  idleMotion = true,
  reducedMotion = false,
  speaking = false,
  motion,
  onMask,
}: AvatarRendererProps & { definition: Extract<AvatarDefinition, { kind: 'layered' }> }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const emotionRef = useRef(emotion);
  const actionRef = useRef(action);
  const blindfoldRef = useRef(blindfold);
  const speakingRef = useRef(speaking);
  const actionStartRef = useRef(0);
  const prevSeqRef = useRef(actionSequence);
  const kickLoopRef = useRef<(() => void) | null>(null);

  emotionRef.current = emotion;
  actionRef.current = action;
  blindfoldRef.current = blindfold;
  speakingRef.current = speaking;
  if (prevSeqRef.current !== actionSequence) {
    prevSeqRef.current = actionSequence;
    actionStartRef.current = performance.now();
  }

  useEffect(() => {
    kickLoopRef.current?.();
  }, [emotion, action, actionSequence, blindfold, speaking]);

  useEffect(() => {
    const canvas = ref.current!;
    const ctx = canvas.getContext('2d')!;
    let disposed = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const maskCanvas = document.createElement('canvas');
    maskCanvas.width = maskCanvas.height = 64;
    const maskCtx = maskCanvas.getContext('2d', { willReadFrequently: true })!;
    const animateIdle = idleMotion && !reducedMotion && !matchMedia('(prefers-reduced-motion: reduce)').matches;
    const packScale = definition.scale ?? 1;
    const packOffsetY = definition.offsetY ?? 0;

    async function run() {
      const loaded = await Promise.all(LAYER_NAMES.map(name => loadCachedImage(`${definition.baseUrl}/${name}.png`)));
      if (disposed) return;
      const layers = Object.fromEntries(LAYER_NAMES.map((name, i) => [name, loaded[i]]));
      const hx = new Spring();
      const hy = new Spring();
      const rotation = new Spring();
      const hair = new Spring();
      const start = performance.now();
      let previous = start;
      let tick = 0;
      let nextBlink = 2 + Math.random() * 3;
      let blinkEnd = 0;

      function layer(name: string, dx = 0, dy = 0, angle = 0, sx = 1, sy = 1, pivotX = 240, pivotY = 287.5, alpha = 1) {
        ctx.save();
        ctx.globalAlpha = alpha;
        ctx.translate(pivotX + dx, pivotY + dy);
        ctx.rotate((angle * Math.PI) / 180);
        ctx.scale(sx, sy);
        ctx.drawImage(layers[name], -pivotX, -pivotY, 480, 480);
        ctx.restore();
      }

      function frame() {
        if (disposed) return;
        const now = performance.now();
        const t = (now - start) / 1000;
        const dt = Math.min(0.035, (now - previous) / 1000);
        previous = now;
        const curEmotion = emotionRef.current;
        const curAction = actionRef.current;
        const curSpeaking = speakingRef.current;
        const curBlindfold = blindfoldRef.current;
        const mood = MOOD_MAP[curEmotion] ?? 'smug';
        const actionDuration = !reducedMotion && ['JUMP', 'NOD', 'WAVE'].includes(curAction) ? 0.7 : 0;
        const actionElapsed = actionStartRef.current ? (now - actionStartRef.current) / 1000 : t;
        const inAction = actionElapsed < actionDuration;
        const input = motion?.current ?? { x: 0, y: 0, walking: false, amplitude: 0, perched: false };
        const amp = curSpeaking ? input.amplitude : 0;
        const breath = animateIdle ? Math.sin(t * 2.3) : 0;
        const perched = Boolean(input.perched);
        const perchBob = perched && animateIdle ? Math.sin(t * 1.4) * 1.5 : 0;
        const headX = hx.step(input.x * 3.5, dt);
        const headY = hy.step(input.y * 2.5, dt) + breath * 0.7 - amp + perchBob;
        const rot = rotation.step(input.x * 3 + (mood === 'smug' ? -2 : mood === 'thinking' ? 3 : 0), dt);
        const sway = hair.step(input.x * 1.6, dt) + (animateIdle ? Math.sin(t * 1.8) * 0.7 : 0);
        if (t >= nextBlink) {
          blinkEnd = t + 0.17;
          nextBlink = t + 3 + Math.random() * 2;
        }
        const blinking = animateIdle && t < blinkEnd;
        ctx.clearRect(0, 0, 480, 480);
        ctx.save();
        if (packScale !== 1 || packOffsetY !== 0) {
          ctx.translate(240, 480 + packOffsetY);
          ctx.scale(packScale, packScale);
          ctx.translate(-240, -480);
        }
        if (perched) {
          // Slight cozy perch settle toward bottom of frame
          ctx.translate(0, 8);
        }
        if (inAction) {
          const phase = (actionElapsed / actionDuration) * Math.PI;
          if (curAction === 'JUMP') ctx.translate(0, -35 * Math.sin(phase));
          if (curAction === 'WAVE') {
            ctx.translate(240, 440);
            ctx.rotate(0.05 * Math.sin(phase * 2));
            ctx.translate(-240, -440);
          }
          if (curAction === 'NOD') ctx.translate(0, 5 * Math.sin(phase * 2));
        }
        const head = (name: string, alpha = 1) => layer(name, headX, headY, rot, 1 + amp * 0.008, 1 - amp * 0.008, 240, 287.5, alpha);
        layer('back_hair', headX * 0.7, headY * 0.7, rot * 0.7 + sway);
        layer('body', headX * 0.15, breath * 0.35 + perchBob * 0.4, rot * 0.08, 1 - breath * 0.004, 1 + breath * 0.006, 240, 452.5);
        head('head_base');
        head('blush', mood === 'happy' ? 0.85 : 0.5);
        head('eye_whites');
        layer('pupils', headX + input.x * 2.8, headY + input.y * 2.4, rot);
        head(
          blinking
            ? 'eyelids_closed'
            : mood === 'happy'
              ? 'eyelids_happy'
              : mood === 'chaotic'
                ? 'eyelids_chaotic'
                : mood === 'deadpan' || mood === 'smug'
                  ? 'eyelids_half'
                  : 'eyelids_normal',
        );
        if (curBlindfold) head('blindfold');
        head(`eyebrows_${mood}`);
        const viseme = curSpeaking ? (input.viseme ?? (amp > 0.36 ? 'aa' : amp > 0.08 ? 'ih' : 'sil')) : 'sil';
        const mouthLayer =
          viseme === 'aa' || viseme === 'oh' || amp > 0.42
            ? 'mouth_open'
            : viseme === 'ih' || viseme === 'ee' || viseme === 'ou' || amp > 0.08
              ? 'mouth_half'
              : `mouth_closed_${mood}`;
        head(mouthLayer);
        layer('front_hair', headX, headY, rot + sway * 0.35);
        layer('accessories', headX + sway * 0.15, headY, rot + sway * 0.6);
        ctx.restore();
        if (tick++ % 3 === 0 || (!inAction && actionElapsed - dt < actionDuration)) {
          publishCanvasMask(canvas, maskCanvas, maskCtx, onMask);
        }
        if (animateIdle || curSpeaking || inAction) {
          timer = setTimeout(frame, curSpeaking || inAction ? 50 : 83);
        } else {
          timer = undefined;
        }
      }
      kickLoopRef.current = () => {
        if (!disposed && timer === undefined) frame();
      };
      frame();
    }

    void run().catch(() => {
      if (!disposed) drawAvatarFallback(ctx, '?', maskCanvas, maskCtx, onMask);
    });
    return () => {
      disposed = true;
      kickLoopRef.current = null;
      if (timer) clearTimeout(timer);
    };
  }, [definition.baseUrl, definition.scale, definition.offsetY, idleMotion, reducedMotion, motion, onMask]);

  return <canvas ref={ref} width={480} height={480} className="avatar-canvas" aria-label={`Companion, feeling ${emotion.toLowerCase()}`} role="img"/>;
}
