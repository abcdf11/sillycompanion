import { useEffect } from 'react';
import type { ThemeItem } from '../protocol';
import { useApp } from './store';

export const CUSTOM_CSS_STYLE_ID = 'sillytavern-custom-theme-css';

export const ST_COLOR_FIELDS = [
  { key: 'main_text_color', label: 'Main Text', cssVar: '--SmartThemeBodyColor', fallback: 'rgba(230, 231, 238, 1)' },
  { key: 'italics_text_color', label: 'Italics / *Action*', cssVar: '--SmartThemeEmColor', fallback: 'rgba(182, 169, 214, 1)' },
  { key: 'underline_text_color', label: 'Underline', cssVar: '--SmartThemeUnderlineColor', fallback: 'rgba(188, 231, 207, 1)' },
  { key: 'quote_text_color', label: 'Dialogue Quotes', cssVar: '--SmartThemeQuoteColor', fallback: 'rgba(238, 240, 250, 1)' },
  { key: 'blur_tint_color', label: 'Panel / Sidebar Tint', cssVar: '--SmartThemeBlurTintColor', fallback: 'rgba(21, 24, 35, 0.96)' },
  { key: 'chat_tint_color', label: 'Chat Background Tint', cssVar: '--SmartThemeChatTintColor', fallback: 'rgba(16, 18, 27, 1)' },
  { key: 'user_mes_blur_tint_color', label: 'User Message Tint', cssVar: '--SmartThemeUserMesBlurTintColor', fallback: 'rgba(36, 48, 66, 0.35)' },
  { key: 'bot_mes_blur_tint_color', label: 'Bot Message Tint', cssVar: '--SmartThemeBotMesBlurTintColor', fallback: 'rgba(49, 43, 67, 0.35)' },
  { key: 'shadow_color', label: 'Shadow Color', cssVar: '--SmartThemeShadowColor', fallback: 'rgba(0, 0, 0, 0.5)' },
  { key: 'border_color', label: 'Border Color', cssVar: '--SmartThemeBorderColor', fallback: 'rgba(48, 52, 68, 0.9)' },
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

export function parseColorToRgb(color: string): [number, number, number] | null {
  const trimmed = color.trim();
  const rgbMatch = trimmed.match(/^rgba?\(\s*([0-9.]+)\s*,\s*([0-9.]+)\s*,\s*([0-9.]+)/i);
  if (rgbMatch) {
    return [
      Math.max(0, Math.min(255, Math.round(Number(rgbMatch[1]) || 0))),
      Math.max(0, Math.min(255, Math.round(Number(rgbMatch[2]) || 0))),
      Math.max(0, Math.min(255, Math.round(Number(rgbMatch[3]) || 0))),
    ];
  }
  const hex = trimmed.replace(/^#/, '');
  if (/^[0-9a-fA-F]{3,4}$/.test(hex)) {
    return [
      parseInt(hex[0] + hex[0], 16),
      parseInt(hex[1] + hex[1], 16),
      parseInt(hex[2] + hex[2], 16),
    ];
  }
  if (/^[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?$/.test(hex)) {
    return [
      parseInt(hex.slice(0, 2), 16),
      parseInt(hex.slice(2, 4), 16),
      parseInt(hex.slice(4, 6), 16),
    ];
  }
  return null;
}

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
    .replace(/@(?:import|charset)\b[^;{}]*(?:;|$)/gim, '/* blocked @import */')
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

export function applySillyTavernTheme(theme: ThemeItem | null, customCssEnabled: boolean): void {
  if (typeof document === 'undefined') return;
  const root = document.documentElement;
  if (root.dataset.window !== 'studio') return;

  if (!theme || theme.id === 'builtin-default') {
    clearSillyTavernTheme();
    return;
  }

  const data = theme.data ?? {};
  root.dataset.stTheme = theme.id;

  for (const field of ST_COLOR_FIELDS) {
    const val = typeof data[field.key] === 'string' && data[field.key] ? String(data[field.key]) : field.fallback;
    root.style.setProperty(field.cssVar, val);
  }

  const mainText = typeof data.main_text_color === 'string' ? data.main_text_color : 'rgba(220, 220, 210, 1)';
  const mainRgb = parseColorToRgb(mainText) ?? [220, 220, 210];
  root.style.setProperty('--SmartThemeCheckboxBgColorR', String(mainRgb[0]));
  root.style.setProperty('--SmartThemeCheckboxBgColorG', String(mainRgb[1]));
  root.style.setProperty('--SmartThemeCheckboxBgColorB', String(mainRgb[2]));

  const blurStrength = Math.round(asNum(data.blur_strength, 0, 50, 10));
  const shadowWidth = Math.round(asNum(data.shadow_width, 0, 20, 1));
  const fontScale = asNum(data.font_scale, 0.5, 2.0, 1.0);
  const chatWidth = Math.round(asNum(data.chat_width, 25, 100, 62));
  const chatDisplay = Math.round(asNum(data.chat_display, 0, 2, 0));
  const avatarStyle = Math.round(asNum(data.avatar_style, 0, 3, 3));
  const fastUi = Boolean(data.fast_ui_mode);
  const noShadows = Boolean(data.noShadows);
  const waifuMode = Boolean(data.waifuMode);

  root.style.setProperty('--blurStrength', String(blurStrength));
  root.style.setProperty('--SmartThemeBlurStrength', `${fastUi ? 0 : blurStrength}px`);
  root.style.setProperty('--shadowWidth', String(noShadows ? 0 : shadowWidth));
  root.style.setProperty('--fontScale', String(fontScale));
  root.style.setProperty('--mainFontSize', `calc(${fontScale} * 14px)`);
  root.style.setProperty('--sheldWidth', `${chatWidth}vw`);

  root.dataset.chatDisplay = chatDisplay === 1 ? 'bubbles' : chatDisplay === 2 ? 'document' : 'default';
  root.dataset.avatarStyle =
    avatarStyle === 1 ? 'rectangular' : avatarStyle === 2 ? 'square' : avatarStyle === 3 ? 'rounded' : 'round';

  const body = document.body;
  if (body) {
    body.classList.toggle('bubblechat', chatDisplay === 1);
    body.classList.toggle('documentstyle', chatDisplay === 2);
    body.classList.toggle('big-avatars', avatarStyle === 1);
    body.classList.toggle('square-avatars', avatarStyle === 2);
    body.classList.toggle('rounded-avatars', avatarStyle === 3);
    body.classList.toggle('noShadows', noShadows);
    body.classList.toggle('no-blur', fastUi);
    body.classList.toggle('waifuMode', waifuMode);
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
