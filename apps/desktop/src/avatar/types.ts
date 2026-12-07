import type { RefObject } from 'react';
import { z } from 'zod';

export interface AlphaMask {
  cols: number;
  rows: number;
  data: number[];
}

export interface SpriteAnimationClip {
  frames: number[];
  fps: number;
  loop: boolean;
}

export const spriteClipSchema = z.object({
  frames: z.array(z.number().int().min(0)).min(1),
  fps: z.number().int().min(1).max(60).default(6),
  loop: z.boolean().default(true),
});

export const avatarPackSchema = z.object({
  id: z.string(),
  name: z.string(),
  kind: z.enum(['layered', 'sprite', 'live2d', 'vrm']),
  author: z.string().default(''),
  scale: z.number().default(1),
  offset_y: z.number().default(0),
  builtin: z.boolean().default(false),
  source: z.string().default(''),
  columns: z.number().int().min(1).max(64).default(1),
  rows: z.number().int().min(1).max(64).default(1),
  animations: z.record(z.string(), spriteClipSchema).default({}),
  model_url: z.string().default(''),
  expressions: z.record(z.string(), z.string()).default({}),
  motions: z.record(z.string(), z.string()).default({}),
  mouth_param: z.string().default('ParamMouthOpenY'),
  blink_param: z.string().default('ParamEyeLOpen'),
  camera_distance: z.number().default(1.65),
  camera_y: z.number().default(1.15),
});
export type AvatarPack = z.infer<typeof avatarPackSchema>;

export type AvatarDefinition =
  | { kind: 'layered'; baseUrl: string; scale?: number; offsetY?: number }
  | {
      kind: 'sprite';
      source: string;
      columns: number;
      rows: number;
      animations: Record<string, SpriteAnimationClip>;
      scale?: number;
      offsetY?: number;
    }
  | {
      kind: 'live2d';
      modelUrl: string;
      expressions?: Record<string, string>;
      motions?: Record<string, string>;
      mouthParam?: string;
      blinkParam?: string;
      scale?: number;
      offsetY?: number;
    }
  | {
      kind: 'vrm';
      modelUrl: string;
      expressions?: Record<string, string>;
      cameraDistance?: number;
      cameraY?: number;
      scale?: number;
      offsetY?: number;
    };

export type VisemeShape = 'sil' | 'aa' | 'ih' | 'ou' | 'ee' | 'oh';

export interface AvatarMotion {
  x: number;
  y: number;
  walking: boolean;
  amplitude: number;
  viseme?: VisemeShape;
  perched?: boolean;
  surface?: string;
}

export interface AvatarRendererProps {
  definition: AvatarDefinition;
  emotion: string;
  action: string;
  actionSequence?: number;
  blindfold?: boolean;
  idleMotion?: boolean;
  reducedMotion?: boolean;
  speaking?: boolean;
  motion?: RefObject<AvatarMotion>;
  onMask: (mask: AlphaMask) => void;
}

const imageCache = new Map<string, Promise<HTMLImageElement>>();

export function loadCachedImage(url: string): Promise<HTMLImageElement> {
  let pending = imageCache.get(url);
  if (!pending) {
    pending = new Promise<HTMLImageElement>((resolve, reject) => {
      const img = new Image();
      img.crossOrigin = 'anonymous';
      img.onload = () => resolve(img);
      img.onerror = () => {
        imageCache.delete(url);
        reject(new Error('Avatar asset unavailable'));
      };
      img.src = url;
    });
    imageCache.set(url, pending);
    if (imageCache.size > 96) {
      const firstKey = imageCache.keys().next().value;
      if (firstKey) imageCache.delete(firstKey);
    }
  }
  return pending;
}

export function publishCanvasMask(
  sourceCanvas: HTMLCanvasElement,
  maskCanvas: HTMLCanvasElement,
  maskCtx: CanvasRenderingContext2D,
  onMask: (mask: AlphaMask) => void,
) {
  maskCtx.clearRect(0, 0, maskCanvas.width, maskCanvas.height);
  maskCtx.drawImage(sourceCanvas, 0, 0, maskCanvas.width, maskCanvas.height);
  const rgba = maskCtx.getImageData(0, 0, 64, 64).data;
  onMask({ cols: 64, rows: 64, data: Array.from({ length: 4096 }, (_, i) => rgba[i * 4 + 3]) });
}

export function drawAvatarFallback(
  ctx: CanvasRenderingContext2D,
  label: string,
  maskCanvas: HTMLCanvasElement,
  maskCtx: CanvasRenderingContext2D,
  onMask: (mask: AlphaMask) => void,
) {
  ctx.clearRect(0, 0, 480, 480);
  ctx.fillStyle = '#beb1f9';
  ctx.beginPath();
  ctx.arc(240, 260, 100, 0, 2 * Math.PI);
  ctx.fill();
  ctx.fillStyle = '#151320';
  ctx.font = '600 48px sans-serif';
  ctx.textAlign = 'center';
  ctx.fillText(label, 240, 276);
  publishCanvasMask(ctx.canvas, maskCanvas, maskCtx, onMask);
}
