import { useEffect, type CSSProperties } from 'react';
import type { ThemeItem } from '../protocol';
import { useApp } from './store';

export const CUSTOM_CSS_STYLE_ID = 'sillytavern-custom-theme-css';

export const ST_COLOR_FIELDS = [
  { key: 'main_text_color', label: 'Main text', cssVar: '--SmartThemeBodyColor', fallback: 'rgba(236, 236, 241, 1)' },
  { key: 'italics_text_color', label: 'Italic text', cssVar: '--SmartThemeEmColor', fallback: 'rgba(196, 181, 253, 1)' },
  { key: 'underline_text_color', label: 'Underlined text', cssVar: '--SmartThemeUnderlineColor', fallback: 'rgba(165, 243, 252, 1)' },
  { key: 'quote_text_color', label: 'Quote text and accent', cssVar: '--SmartThemeQuoteColor', fallback: 'rgba(167, 139, 250, 1)' },
  { key: 'blur_tint_color', label: 'Panel tint', cssVar: '--SmartThemeBlurTintColor', fallback: 'rgba(19, 19, 22, 1)' },
  { key: 'chat_tint_color', label: 'Chat background tint', cssVar: '--SmartThemeChatTintColor', fallback: 'rgba(11, 11, 14, 1)' },
  { key: 'user_mes_blur_tint_color', label: 'User message tint', cssVar: '--SmartThemeUserMesBlurTintColor', fallback: 'rgba(124, 58, 237, 1)' },
  { key: 'bot_mes_blur_tint_color', label: 'Companion message tint', cssVar: '--SmartThemeBotMesBlurTintColor', fallback: 'rgba(28, 28, 33, 1)' },
  { key: 'shadow_color', label: 'Text shadow color', cssVar: '--SmartThemeShadowColor', fallback: 'rgba(0, 0, 0, 0.45)' },
  { key: 'border_color', label: 'UI border color', cssVar: '--SmartThemeBorderColor', fallback: 'rgba(39, 39, 42, 1)' },
] as const;

const ST_CSS_VARS = [
  ...ST_COLOR_FIELDS.map(f => f.cssVar),
  '--SmartThemeCheckboxBgColorR',
  '--SmartThemeCheckboxBgColorG',
  '--SmartThemeCheckboxBgColorB',
  '--SmartThemeBlurStrength',
  '--blurStrength',
  '--shadowWidth',
  '--fontScale',
  '--mainFontSize',
  '--sheldWidth',
  '--st-base',
  '--st-accent-fg',
  '--st-user-fg',
  '--st-scheme',
];

const ST_BODY_CLASSES = [
  'bubblechat',
  'documentstyle',
  'big-avatars',
  'square-avatars',
  'rounded-avatars',
  'noShadows',
  'no-blur',
  'waifuMode',
] as const;

type Rgb = [number, number, number];
type Rgba = [...Rgb, number];
let colorParser: CanvasRenderingContext2D | null = null;

function parseSrgb(color: string): Rgba | null {
  const hex = color.match(/^#([\da-f]{3,4}|[\da-f]{6}|[\da-f]{8})$/i)?.[1];
  if (hex) {
    const digits = hex.length <= 4 ? Array.from(hex, digit => digit + digit).join('') : hex;
    const channel = (offset: number) => parseInt(digits.slice(offset, offset + 2), 16);
    return [channel(0), channel(2), channel(4), digits.length === 8 ? channel(6) / 255 : 1];
  }
  const match = color.match(/^rgba?\(\s*([+-]?(?:\d+\.?\d*|\.\d+)%?)(?:\s*,\s*|\s+)([+-]?(?:\d+\.?\d*|\.\d+)%?)(?:\s*,\s*|\s+)([+-]?(?:\d+\.?\d*|\.\d+)%?)(?:\s*[,/]\s*([+-]?(?:\d+\.?\d*|\.\d+)%?))?\s*\)$/i);
  if (!match) return null;
  const rgbChannel = (value: string) => Math.round(Math.max(0, Math.min(255, value.endsWith('%') ? parseFloat(value) * 255 / 100 : Number(value))));
  const alpha = match[4] ?? '1';
  return [
    rgbChannel(match[1]), rgbChannel(match[2]), rgbChannel(match[3]),
    Math.max(0, Math.min(1, alpha.endsWith('%') ? parseFloat(alpha) / 100 : Number(alpha))),
  ];
}

/** Parse the color formats accepted by the theme JSON, including translucent tints. */
export function parseColorToRgba(color: string): Rgba | null {
  const value = color.trim();
  // Accept absolute colors from the theme format. The browser resolves HSL and names.
  if (!/^(?:#[\da-f]+|(?:rgba?|hsla?)\([\d.%\s,/deg+-]+\)|[a-z]+)$/i.test(value)
      || /^(?:inherit|initial|unset|revert|currentcolor)$/i.test(value)) return null;
  if (typeof document === 'undefined') return parseSrgb(value);
  if (!CSS.supports('color', value)) return null;
  const srgb = parseSrgb(value);
  if (srgb) return srgb;
  colorParser ??= document.createElement('canvas').getContext('2d');
  if (!colorParser) return null;
  colorParser.fillStyle = value;
  return parseSrgb(colorParser.fillStyle);
}

export function parseColorToRgb(color: string): Rgb | null {
  const rgba = parseColorToRgba(color);
  return rgba ? [rgba[0], rgba[1], rgba[2]] : null;
}

/** Composite a possibly translucent colour over an opaque base. */
export function compositeOver(color: string, base: [number, number, number]): [number, number, number] {
  const c = parseColorToRgba(color);
  if (!c) return base;
  const a = c[3];
  return [0, 1, 2].map(i => Math.round(c[i] * a + base[i] * (1 - a))) as [number, number, number];
}

/** WCAG relative luminance of an sRGB colour (0..1). */
export function relativeLuminance([r, g, b]: [number, number, number]): number {
  const lin = (v: number) => {
    const c = v / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
}

/** Black or white, whichever reads better on the given opaque background. */
export function readableOn(bg: [number, number, number]): string {
  const l = relativeLuminance(bg);
  return 1.05 / (l + 0.05) >= (l + 0.05) / 0.05 ? '#ffffff' : '#000000';
}

const DARK_BASE: [number, number, number] = [11, 11, 14];
const LIGHT_BASE: [number, number, number] = [250, 250, 250];

export function colorToHex(color: string, fallback = '#ffffff'): string {
  const rgb = parseColorToRgb(color);
  if (!rgb) return fallback;
  return '#' + rgb.map(v => v.toString(16).padStart(2, '0')).join('');
}

export function sanitizeClientCustomCss(css: string): string {
  if (!css) return '';
  return css
    .replace(/\0/g, '')
    .replace(/<\s*\/\s*style/gi, '')
    .replace(/@(?:import|charset)\b[^;{}]*(?:;|$)/gim, '/* blocked external import */')
    .replace(/(?:expression\s*\([^)]*\)|javascript\s*:[^;"')]*|vbscript\s*:[^;"')]*|-moz-binding\s*:[^;{}]*|behavior\s*:[^;{}]*)/gi, '/* blocked unsafe rule */')
    .replace(/url\(\s*(['"]?)(.*?)\1\s*\)/gis, (full, _q, rawUrl: string) => {
      const target = rawUrl.trim();
      if (!target || target.startsWith('#')) return full;
      if (/^https?:\/\/(?:127\.0\.0\.1|localhost)(?::\d+)?(?:\/[^\s'"()]*)?$/i.test(target)) return full;
      if (/^data:image\/(?:png|jpeg|jpg|webp|gif);base64,[A-Za-z0-9+/=\s]+$/i.test(target)) return full;
      return 'none';
    })
    .slice(0, 200_000)
    .trim();
}

export function clearSillyTavernTheme(): void {
  if (typeof document === 'undefined') return;
  const root = document.documentElement;
  if (root.dataset.window !== 'studio') return;
  for (const name of ST_CSS_VARS) root.style.removeProperty(name);
  root.style.removeProperty('color-scheme');
  delete root.dataset.stTheme;
  delete root.dataset.chatDisplay;
  delete root.dataset.avatarStyle;
  document.body?.classList.remove(...ST_BODY_CLASSES);
  document.getElementById(CUSTOM_CSS_STYLE_ID)?.remove();
}

function asNum(v: unknown, low: number, high: number, def: number): number {
  const n = typeof v === 'number' ? v : Number(v);
  if (!Number.isFinite(n)) return def;
  return Math.max(low, Math.min(high, n));
}

export function resolveThemeAppearance(data: ThemeItem['data']) {
  const variables: Record<string, string> = {};
  for (const field of ST_COLOR_FIELDS) {
    const value = data[field.key];
    variables[field.cssVar] = typeof value === 'string' && parseColorToRgba(value) ? value : field.fallback;
  }

  const mainRgb = parseColorToRgb(variables['--SmartThemeBodyColor']) ?? [236, 236, 241];
  // SillyTavern paints its tints over a wallpaper; give translucent tints an opaque backstop
  // on the side that keeps the theme's text readable (light text -> dark base and vice versa).
  const lightText = relativeLuminance(mainRgb) > 0.4;
  const base = lightText ? DARK_BASE : LIGHT_BASE;
  const colorScheme = lightText ? 'dark' : 'light';
  const chatBg = compositeOver(variables['--SmartThemeChatTintColor'], base);
  const accent = compositeOver(variables['--SmartThemeQuoteColor'], chatBg);
  const userBg = compositeOver(variables['--SmartThemeUserMesBlurTintColor'], chatBg);

  const blurStrength = Math.round(asNum(data.blur_strength, 0, 50, 10));
  const shadowWidth = Math.round(asNum(data.shadow_width, 0, 20, 1));
  const fontScale = asNum(data.font_scale, 0.5, 2.0, 1.0);
  const chatWidth = Math.round(asNum(data.chat_width, 25, 100, 62));
  const chatDisplay = Math.round(asNum(data.chat_display, 0, 2, 0));
  const avatarStyle = Math.round(asNum(data.avatar_style, 0, 3, 3));
  const fastUi = Boolean(data.fast_ui_mode);
  const noShadows = Boolean(data.noShadows);
  const waifuMode = Boolean(data.waifuMode);

  Object.assign(variables, {
    '--st-base': `rgb(${base.join(', ')})`,
    '--st-scheme': colorScheme,
    '--st-accent-fg': readableOn(accent),
    '--st-user-fg': readableOn(userBg),
    '--SmartThemeCheckboxBgColorR': String(mainRgb[0]),
    '--SmartThemeCheckboxBgColorG': String(mainRgb[1]),
    '--SmartThemeCheckboxBgColorB': String(mainRgb[2]),
    '--blurStrength': String(blurStrength),
    '--SmartThemeBlurStrength': `${fastUi ? 0 : blurStrength}px`,
    '--shadowWidth': String(noShadows ? 0 : shadowWidth),
    '--fontScale': String(fontScale),
    '--mainFontSize': `${fontScale * 14}px`,
    '--sheldWidth': `${chatWidth}vw`,
  });
  return {
    variables, colorScheme, chatWidth, fastUi, noShadows, waifuMode,
    chatDisplay: ['default', 'bubbles', 'document'][chatDisplay],
    avatarStyle: ['round', 'rectangular', 'square', 'rounded'][avatarStyle],
  };
}

export function themePreviewStyle(appearance: ReturnType<typeof resolveThemeAppearance>): CSSProperties {
  return {
    ...appearance.variables,
    '--preview-chat-width': `${appearance.chatWidth}%`,
    colorScheme: appearance.colorScheme,
  } as CSSProperties;
}

export function applySillyTavernTheme(theme: ThemeItem | null, customCssEnabled: boolean): void {
  if (typeof document === 'undefined') return;
  const root = document.documentElement;
  if (root.dataset.window !== 'studio') return;
  if (!theme || theme.id === 'builtin-default') {
    clearSillyTavernTheme();
    return;
  }

  const data = theme.data ?? {};
  const appearance = resolveThemeAppearance(data);
  root.dataset.stTheme = theme.id;
  root.dataset.chatDisplay = appearance.chatDisplay;
  root.dataset.avatarStyle = appearance.avatarStyle;
  root.style.colorScheme = appearance.colorScheme;
  for (const [name, value] of Object.entries(appearance.variables)) root.style.setProperty(name, value);

  const body = document.body;
  if (body) {
    body.classList.toggle('bubblechat', appearance.chatDisplay === 'bubbles');
    body.classList.toggle('documentstyle', appearance.chatDisplay === 'document');
    body.classList.toggle('big-avatars', appearance.avatarStyle === 'rectangular');
    body.classList.toggle('square-avatars', appearance.avatarStyle === 'square');
    body.classList.toggle('rounded-avatars', appearance.avatarStyle === 'rounded');
    body.classList.toggle('noShadows', appearance.noShadows);
    body.classList.toggle('no-blur', appearance.fastUi);
    body.classList.toggle('waifuMode', appearance.waifuMode);
  }

  const customCss = typeof data.custom_css === 'string' ? sanitizeClientCustomCss(data.custom_css) : '';
  const existingStyle = document.getElementById(CUSTOM_CSS_STYLE_ID);
  if (customCssEnabled && customCss) {
    const el = existingStyle instanceof HTMLStyleElement ? existingStyle : document.createElement('style');
    el.id = CUSTOM_CSS_STYLE_ID;
    el.textContent = customCss;
    if (!el.parentNode) document.head.appendChild(el);
  } else {
    existingStyle?.remove();
  }
}

export function useSillyTavernTheme(): void {
  const activeId = useApp(s => s.snapshot?.settings.active_theme_id ?? 'builtin-default');
  const customCssEnabled = useApp(s => s.snapshot?.settings.theme_custom_css_enabled ?? true);
  const themes = useApp(s => s.snapshot?.workbench?.themes);
  const activeTheme = themes?.find(t => t.id === activeId) ?? null;

  useEffect(() => {
    applySillyTavernTheme(activeTheme, customCssEnabled);
  }, [activeTheme, customCssEnabled]);
}
