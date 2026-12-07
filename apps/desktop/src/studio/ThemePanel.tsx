import { useRef, useState } from 'react';
import { sidecar } from '../lib/sidecar';
import { useApp } from '../lib/store';
import { ST_COLOR_FIELDS, colorToHex } from '../lib/themeRuntime';
import type { Settings, ThemeItem } from '../protocol';

function asNumber(val: unknown, fallback: number): number {
  const n = typeof val === 'number' ? val : Number(val);
  return Number.isFinite(n) ? n : fallback;
}

export function ThemePanel({ settings, ready }: { settings: Settings; ready: boolean }) {
  const themes = useApp(s => s.snapshot?.workbench?.themes) ?? [];
  const setError = useApp(s => s.setError);
  const fileRef = useRef<HTMLInputElement>(null);

  const [editingId, setEditingId] = useState<string | null>(null);
  const [draftName, setDraftName] = useState('');
  const [draftData, setDraftData] = useState<Record<string, unknown> | null>(null);

  const activeId = settings.active_theme_id || 'builtin-default';
  const customCssEnabled = settings.theme_custom_css_enabled ?? true;

  function openEditor(item: ThemeItem) {
    setEditingId(item.builtin ? null : item.id);
    setDraftName(item.builtin ? `${item.name} Custom` : item.name);
    setDraftData({ ...(item.data ?? {}) });
  }

  function setDraftField(key: string, val: unknown) {
    setDraftData(prev => ({ ...(prev ?? {}), [key]: val }));
  }

  async function importThemeFile(file: File) {
    const raw = await file.text();
    let parsed: unknown;
    try {
      parsed = JSON.parse(raw);
    } catch {
      throw new Error('Selected file is not valid JSON.');
    }
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      throw new Error('SillyTavern theme JSON must be an object.');
    }
    sidecar.send('theme.import', {
      theme: parsed as Record<string, unknown>,
      filename: file.name,
    });
  }

  return (
    <fieldset>
      <legend>Appearance &amp; SillyTavern Themes (.json)</legend>
      <p className="muted">
        Import standard SillyTavern theme <code>.json</code> files directly (colors, chat display styles, avatar shapes, scale, blur, shadows, and sanitized <code>custom_css</code>).
      </p>

      <div className="toolbar" style={{ flexWrap: 'wrap', marginBottom: 14 }}>
        <button type="button" className="primary" disabled={!ready} onClick={() => fileRef.current?.click()}>
          + Import ST Theme (.json)
        </button>
        <input
          ref={fileRef}
          type="file"
          accept=".json,application/json"
          hidden
          onChange={e => {
            const f = e.target.files?.[0];
            if (f) void importThemeFile(f).catch(err => setError(String(err)));
            e.currentTarget.value = '';
          }}
        />
        <button type="button" disabled={!ready} onClick={() => sidecar.send('theme.export', { theme_id: activeId })}>
          Export Active (.json)
        </button>
        <button
          type="button"
          disabled={!ready || activeId === 'builtin-default'}
          onClick={() => sidecar.send('theme.reset', {})}
        >
          Reset to Default
        </button>
        <label className="checkbox-label" style={{ marginBottom: 0, marginLeft: 'auto' }}>
          <input
            type="checkbox"
            disabled={!ready}
            checked={customCssEnabled}
            onChange={e => sidecar.send('settings.update', { patch: { theme_custom_css_enabled: e.target.checked } })}
          />
          Run theme Custom CSS (sanitized)
        </label>
      </div>

      <div className="theme-grid">
        {themes.map(item => {
          const isActive = item.id === activeId;
          const d = item.data ?? {};
          const swatches = [
            String(d.chat_tint_color || '#10121b'),
            String(d.blur_tint_color || '#151823'),
            String(d.main_text_color || '#e6e7ee'),
            String(d.quote_text_color || '#eef0fa'),
          ];
          return (
            <div key={item.id} className={`theme-card ${isActive ? 'active' : ''}`}>
              <div className="theme-swatches" aria-hidden="true">
                {swatches.map((color, idx) => (
                  <span key={idx} style={{ background: color }} />
                ))}
              </div>
              <div className="theme-card-head">
                <strong>{item.name}</strong>
                <span className="eyebrow">{isActive ? 'ACTIVE' : item.builtin ? 'BUILT-IN' : 'IMPORTED'}</span>
              </div>
              <div className="toolbar" style={{ flexWrap: 'wrap' }}>
                <button
                  type="button"
                  disabled={!ready || isActive}
                  onClick={() => sidecar.send('theme.apply', { theme_id: item.id })}
                >
                  {isActive ? 'Applied' : 'Apply'}
                </button>
                <button type="button" disabled={!ready} onClick={() => openEditor(item)}>
                  Customize
                </button>
                <button type="button" disabled={!ready} onClick={() => sidecar.send('theme.export', { theme_id: item.id })}>
                  Export
                </button>
                {!item.builtin && (
                  <button type="button" disabled={!ready} onClick={() => sidecar.send('theme.delete', { theme_id: item.id })}>
                    Delete
                  </button>
                )}
              </div>
            </div>
          );
        })}
      </div>

      {draftData && (
        <div className="subcard" style={{ marginTop: 16 }}>
          <div className="subcard-head">
            <strong>{editingId ? 'Edit Saved Theme' : 'Save Customized Theme'}</strong>
            <div className="toolbar">
              <button
                type="button"
                className="primary"
                disabled={!ready || !draftName.trim()}
                onClick={() => {
                  sidecar.send('theme.save', {
                    theme_id: editingId,
                    name: draftName.trim(),
                    data: draftData,
                  });
                  setDraftData(null);
                  setEditingId(null);
                }}
              >
                Save &amp; Apply Theme
              </button>
              <button
                type="button"
                onClick={() => {
                  setDraftData(null);
                  setEditingId(null);
                }}
              >
                Cancel
              </button>
            </div>
          </div>

          <label>
            Theme name
            <input value={draftName} maxLength={120} onChange={e => setDraftName(e.target.value)} />
          </label>

          <div className="theme-color-grid">
            {ST_COLOR_FIELDS.map(field => {
              const rawColor = String(draftData[field.key] ?? field.fallback);
              return (
                <div key={field.key} className="theme-color-row">
                  <span>{field.label}</span>
                  <div className="inline-row" style={{ marginBottom: 0 }}>
                    <input
                      type="color"
                      aria-label={`${field.label} picker`}
                      value={colorToHex(rawColor)}
                      onChange={e => setDraftField(field.key, e.target.value)}
                      style={{ width: 42, padding: 2, height: 36 }}
                    />
                    <input
                      aria-label={field.label}
                      value={rawColor}
                      onChange={e => setDraftField(field.key, e.target.value)}
                    />
                  </div>
                </div>
              );
            })}
          </div>

          <div className="form-grid sampling" style={{ marginTop: 14 }}>
            <label>
              Chat style
              <select
                value={asNumber(draftData.chat_display, 0)}
                onChange={e => setDraftField('chat_display', Number(e.target.value))}
              >
                <option value={0}>Default (List)</option>
                <option value={1}>Bubbles</option>
                <option value={2}>Document</option>
              </select>
            </label>
            <label>
              Avatar shape
              <select
                value={asNumber(draftData.avatar_style, 3)}
                onChange={e => setDraftField('avatar_style', Number(e.target.value))}
              >
                <option value={0}>Round (Circle)</option>
                <option value={1}>Rectangular</option>
                <option value={2}>Square</option>
                <option value={3}>Rounded</option>
              </select>
            </label>
            <label>
              Chat width (vw)
              <input
                type="number"
                min={25}
                max={100}
                value={asNumber(draftData.chat_width, 62)}
                onChange={e => setDraftField('chat_width', Number(e.target.value))}
              />
            </label>
            <label>
              Font scale
              <input
                type="number"
                min={0.5}
                max={2}
                step={0.05}
                value={asNumber(draftData.font_scale, 1)}
                onChange={e => setDraftField('font_scale', Number(e.target.value))}
              />
            </label>
            <label>
              Blur strength (px)
              <input
                type="number"
                min={0}
                max={50}
                value={asNumber(draftData.blur_strength, 10)}
                onChange={e => setDraftField('blur_strength', Number(e.target.value))}
              />
            </label>
            <label>
              Shadow width (px)
              <input
                type="number"
                min={0}
                max={20}
                value={asNumber(draftData.shadow_width, 1)}
                onChange={e => setDraftField('shadow_width', Number(e.target.value))}
              />
            </label>
          </div>

          <div className="toolbar" style={{ flexWrap: 'wrap', gap: 18, marginBottom: 12 }}>
            <label className="checkbox-label" style={{ marginBottom: 0 }}>
              <input
                type="checkbox"
                checked={Boolean(draftData.noShadows)}
                onChange={e => setDraftField('noShadows', e.target.checked)}
              />
              Disable text shadows (noShadows)
            </label>
            <label className="checkbox-label" style={{ marginBottom: 0 }}>
              <input
                type="checkbox"
                checked={Boolean(draftData.fast_ui_mode)}
                onChange={e => setDraftField('fast_ui_mode', e.target.checked)}
              />
              Fast UI / No Blur
            </label>
          </div>

          <label style={{ marginBottom: 0 }}>
            Custom CSS (SillyTavern selectors &amp; <code>--SmartTheme*</code> supported; remote imports &amp; URLs blocked)
            <textarea
              rows={6}
              value={String(draftData.custom_css ?? '')}
              onChange={e => setDraftField('custom_css', e.target.value)}
              placeholder={'/* Example: */\n.mes[is_user="false"] .mes_block { border-left: 3px solid var(--SmartThemeQuoteColor); }'}
            />
          </label>
        </div>
      )}
    </fieldset>
  );
}
