import { useId, useRef, useState, type FormEvent } from 'react';
import { sidecar } from '../lib/sidecar';
import { useApp } from '../lib/store';
import { ST_COLOR_FIELDS, colorToHex, parseColorToRgba, resolveThemeAppearance, themePreviewStyle } from '../lib/themeRuntime';
import type { Settings, ThemeItem } from '../protocol';
import { Icon } from './Icons';

const DEFAULT_THEME_ID = 'builtin-default';
const TEXT_COLORS = ST_COLOR_FIELDS.slice(0, 4);
const SURFACE_COLORS = ST_COLOR_FIELDS.slice(4);
const RANGES = [
  { key: 'chat_width', label: 'Chat width', unit: '%', min: 25, max: 100, step: 1, fallback: 65 },
  { key: 'font_scale', label: 'Font scale', unit: '×', min: 0.5, max: 1.5, step: 0.01, fallback: 1 },
  { key: 'blur_strength', label: 'Panel blur', unit: 'px', min: 0, max: 30, step: 1, fallback: 0 },
  { key: 'shadow_width', label: 'Text shadow width', unit: 'px', min: 0, max: 5, step: 1, fallback: 0 },
] as const;

type ThemeData = ThemeItem['data'];
type Range = (typeof RANGES)[number];
type ColorField = (typeof ST_COLOR_FIELDS)[number];

function numberOr(value: unknown, fallback: number): number {
  return typeof value === 'number' && Number.isFinite(value) ? value : fallback;
}

function ThemeRange({ field, value, max, disabled, onChange }: {
  field: Range; value: number; max: number; disabled: boolean; onChange: (value: number) => void;
}) {
  const id = useId();
  const [draft, setDraft] = useState<string | null>(null);
  return <div className="theme-range">
    <label htmlFor={id}>{field.label}</label>
    <div className="theme-range-controls">
      <input id={id} type="range" min={field.min} max={max} step={field.step} value={value} disabled={disabled}
        onChange={event => onChange(event.currentTarget.valueAsNumber)}
      />
      <div className="theme-range-number">
        <input type="number" min={field.min} max={max} step={field.step} value={draft ?? value} disabled={disabled}
          aria-label={field.label + ' value'}
          onChange={event => {
            const next = event.currentTarget.valueAsNumber;
            setDraft(event.currentTarget.value);
            if (next >= field.min && next <= max) onChange(next);
          }}
          onBlur={event => {
            const next = event.currentTarget.valueAsNumber;
            if (Number.isFinite(next)) onChange(Math.max(field.min, Math.min(max, next)));
            setDraft(null);
          }}
        />
        <span aria-hidden="true">{field.unit}</span>
      </div>
    </div>
  </div>;
}

function ThemeColor({ field, value, onChange }: { field: ColorField; value: string; onChange: (value: string) => void }) {
  const id = useId();
  const rgba = parseColorToRgba(value);
  return <div className="theme-color-entry">
    <label htmlFor={id}>{field.label}</label>
    <div className="theme-color-controls">
      <input type="color" aria-label={field.label + ' picker'} value={colorToHex(rgba ? value : field.fallback)}
        onChange={event => {
          const hex = event.currentTarget.value;
          const rgb = parseColorToRgba(hex);
          const alpha = rgba?.[3] ?? 1;
          onChange(rgb && alpha < 1 ? 'rgba(' + rgb.slice(0, 3).join(', ') + ', ' + Number(alpha.toFixed(3)) + ')' : hex);
        }}
      />
      <input id={id} value={value} maxLength={96} spellCheck={false} aria-invalid={!rgba}
        aria-describedby={rgba ? undefined : id + '-error'}
        onChange={event => onChange(event.currentTarget.value)}
      />
    </div>
    {!rgba && <small className="theme-field-error" id={id + '-error'}>Enter a valid CSS color.</small>}
  </div>;
}

function ThemePreview({ data, isDefault }: { data: ThemeData; isDefault: boolean }) {
  const appearance = resolveThemeAppearance(data);
  return <aside className="theme-preview-wrap" aria-labelledby="appearance-preview">
    <div className="theme-preview-caption">
      <h2 id="appearance-preview">Live preview</h2>
      <span>{appearance.chatWidth}% chat width</span>
    </div>
    <div
      className="theme-preview"
      data-st-theme={isDefault ? undefined : 'preview'}
      data-chat-display={appearance.chatDisplay}
      data-avatar-style={appearance.avatarStyle}
      style={themePreviewStyle(appearance)}
    >
      <div className="theme-preview-header">
        <span className="theme-preview-avatar"><Icon name="sparkles" size="sm"/></span>
        <strong>Sample conversation</strong>
      </div>
      <div className="theme-preview-messages">
        <div className="theme-preview-message assistant">
          <span className="theme-preview-avatar"><Icon name="bot" size="sm"/></span>
          <div className="theme-preview-copy">
            <strong>Companion</strong>
            <p><em>She opens the map.</em> <span className="theme-preview-quote">“Where to?”</span></p>
          </div>
        </div>
        <div className="theme-preview-message user">
          <span className="theme-preview-avatar"><Icon name="users" size="sm"/></span>
          <div className="theme-preview-copy">
            <strong>You</strong>
            <p>Let’s follow the river.</p>
          </div>
        </div>
        <div className="theme-preview-message assistant">
          <span className="theme-preview-avatar"><Icon name="bot" size="sm"/></span>
          <div className="theme-preview-copy">
            <strong>Companion</strong>
            <p>Then we’ll meet at <u>the old bridge</u>.</p>
          </div>
        </div>
      </div>
      <div className="theme-preview-composer" aria-hidden="true">
        <span>Write a message…</span>
        <span className="theme-preview-send"><Icon name="send" size="sm"/></span>
      </div>
      <div className="theme-preview-swatches" aria-hidden="true">
        <span/><span/><span/><span/><span/><span/>
      </div>
    </div>
  </aside>;
}

export function ThemePanel({ settings, ready }: { settings: Settings; ready: boolean }) {
  const themes = useApp(state => state.snapshot?.workbench?.themes) ?? [];
  const fileInput = useRef<HTMLInputElement>(null);
  const [drafts, setDrafts] = useState<Record<string, ThemeData>>({});
  const [action, setAction] = useState<'copy' | 'delete' | null>(null);
  const [copyName, setCopyName] = useState('');
  const [importError, setImportError] = useState('');
  const activeTheme = themes.find(item => item.id === settings.active_theme_id) ?? themes[0];
  const activeId = activeTheme?.id ?? DEFAULT_THEME_ID;
  const draft = drafts[activeId];
  const data = draft ?? activeTheme?.data ?? {};
  const invalidColor = ST_COLOR_FIELDS.some(field => !parseColorToRgba(String(data[field.key] ?? field.fallback)));
  const canEdit = ready && !!activeTheme;

  function changeField(key: string, value: unknown) {
    setDrafts(previous => ({ ...previous, [activeId]: { ...(previous[activeId] ?? activeTheme?.data), [key]: value } }));
  }

  function clearDraft() {
    setDrafts(previous => {
      const next = { ...previous };
      delete next[activeId];
      return next;
    });
  }

  function saveTheme(name: string, themeId: string | null) {
    if (!canEdit || invalidColor || !name.trim()) return;
    if (sidecar.send('theme.save', { theme_id: themeId, name: name.trim(), data })) {
      clearDraft();
      setAction(null);
    }
  }

  async function importTheme(file: File) {
    setImportError('');
    try {
      const value: unknown = JSON.parse(await file.text());
      if (!value || typeof value !== 'object' || Array.isArray(value)) {
        setImportError('Choose a JSON file containing a SillyTavern theme object.');
        return;
      }
      sidecar.send('theme.import', { theme: value as Record<string, unknown>, filename: file.name });
      setAction(null);
    } catch {
      setImportError('This file could not be read as JSON.');
    }
  }

  const colorText = (field: ColorField) => String(data[field.key] ?? field.fallback);
  const renderColors = (fields: readonly ColorField[]) => fields.map(field => (
    <ThemeColor key={field.key} field={field} value={colorText(field)} onChange={value => changeField(field.key, value)}/>
  ));

  return <section className="settings-content theme-page" aria-label="Appearance">
    <div className="theme-page-inner">
      <div className="theme-preset-bar">
        <div className="theme-preset-select">
          <label htmlFor="appearance-theme">Theme preset</label>
          <select id="appearance-theme" value={activeId} disabled={!canEdit}
            onChange={event => {
              setAction(null);
              sidecar.send('theme.apply', { theme_id: event.currentTarget.value });
            }}
          >
            <optgroup label="Built-in presets">
              {themes.filter(item => item.builtin).map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
            </optgroup>
            {themes.some(item => !item.builtin) && <optgroup label="Saved presets">
              {themes.filter(item => !item.builtin).map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
            </optgroup>}
          </select>
        </div>
        <div className="theme-file-actions">
          <button type="button" disabled={!ready} onClick={() => fileInput.current?.click()}>
            <Icon name="upload" size="sm"/>Import JSON
          </button>
          <input ref={fileInput} type="file" accept=".json,application/json" aria-label="Import SillyTavern theme" hidden
            onChange={event => {
              const file = event.currentTarget.files?.[0];
              if (file) void importTheme(file);
              event.currentTarget.value = '';
            }}
          />
          <button type="button" disabled={!canEdit} onClick={() => sidecar.send('theme.export', { theme_id: activeId })}>
            <Icon name="download" size="sm"/>Export JSON
          </button>
        </div>
      </div>
      {importError && <p className="theme-field-error theme-import-error" role="alert">{importError}</p>}
      {activeTheme && <div className="theme-workspace">
        <ThemePreview data={data} isDefault={activeId === DEFAULT_THEME_ID && !draft}/>
        <div className="theme-editor">
          <div className="theme-editor-actions">
            <div className="theme-editor-state">
              <h2>Customize preset</h2>
              <span role="status" aria-atomic="true">{draft ? 'Unsaved preview' : 'Applied to Studio'}</span>
            </div>
            <div className="theme-action-row">
              {draft && <button type="button" onClick={clearDraft}>Discard edits</button>}
              {!activeTheme.builtin && <button type="button" className="primary" disabled={!canEdit || !draft || invalidColor}
                onClick={() => saveTheme(activeTheme.name, activeId)}
              >Save changes</button>}
              <button type="button" className={activeTheme.builtin ? 'primary' : undefined} disabled={!canEdit}
                onClick={() => {
                  setCopyName(activeTheme.name + ' Copy');
                  setAction('copy');
                }}
              >Save as new</button>
            </div>
          </div>
          {action === 'copy' && <form className="theme-inline-action" onSubmit={(event: FormEvent) => {
            event.preventDefault();
            saveTheme(copyName, null);
          }}>
            <label>New preset name<input autoFocus required value={copyName} maxLength={120} onChange={event => setCopyName(event.target.value)}/></label>
            <div className="theme-action-row">
              <button className="primary" disabled={!canEdit || invalidColor || !copyName.trim()}>Save &amp; apply</button>
              <button type="button" onClick={() => setAction(null)}>Cancel</button>
            </div>
          </form>}

          <fieldset className="theme-fieldset">
            <legend>Chat layout</legend>
            <div className="theme-select-grid">
              <label>Chat style
                <select value={numberOr(data.chat_display, 1)} onChange={event => changeField('chat_display', Number(event.target.value))}>
                  <option value={0}>Flat</option><option value={1}>Bubbles</option><option value={2}>Document</option>
                </select>
              </label>
              <label>Avatar shape
                <select value={numberOr(data.avatar_style, 3)} onChange={event => changeField('avatar_style', Number(event.target.value))}>
                  <option value={0}>Circle</option><option value={2}>Square</option><option value={3}>Rounded</option><option value={1}>Rectangle</option>
                </select>
              </label>
            </div>
            <div className="theme-range-grid">
              {RANGES.slice(0, 2).map(field => <ThemeRange key={activeId + field.key} field={field}
                value={numberOr(data[field.key], field.fallback)}
                max={Math.max(field.max, numberOr(activeTheme.data[field.key], field.fallback))}
                disabled={false}
                onChange={value => changeField(field.key, value)}
              />)}
            </div>
          </fieldset>

          <details className="theme-disclosure" open>
            <summary>Theme colors</summary>
            <div className="theme-disclosure-body">
              <p className="theme-hint">Choose a color or enter a CSS value. Changing a swatch keeps its opacity.</p>
              <h3>Text</h3>
              <div className="theme-color-grid">{renderColors(TEXT_COLORS)}</div>
              <h3>Surfaces and effects</h3>
              <div className="theme-color-grid">{renderColors(SURFACE_COLORS)}</div>
            </div>
          </details>

          <details className="theme-disclosure">
            <summary>Effects and custom CSS</summary>
            <div className="theme-disclosure-body">
              <div className="theme-range-grid">
                {RANGES.slice(2).map(field => <ThemeRange key={activeId + field.key} field={field}
                  value={numberOr(data[field.key], field.fallback)}
                  max={Math.max(field.max, numberOr(activeTheme.data[field.key], field.fallback))}
                  disabled={Boolean(field.key === 'blur_strength' ? data.fast_ui_mode : data.noShadows)}
                  onChange={value => changeField(field.key, value)}
                />)}
              </div>
              <div className="theme-effect-toggles">
                <label className="checkbox-label"><input type="checkbox" checked={Boolean(data.fast_ui_mode)} onChange={event => changeField('fast_ui_mode', event.target.checked)}/>Disable panel blur</label>
                <label className="checkbox-label"><input type="checkbox" checked={Boolean(data.noShadows)} onChange={event => changeField('noShadows', event.target.checked)}/>Disable text shadows</label>
              </div>
              <label>Custom CSS
                <textarea rows={6} spellCheck={false} value={String(data.custom_css ?? '')}
                  aria-describedby="theme-css-help"
                  onChange={event => changeField('custom_css', event.target.value)}
                />
              </label>
              <p id="theme-css-help" className="theme-hint">Saved CSS applies to Studio. The preview shows the color, layout, and effect controls above.</p>
              <label className="checkbox-label">
                <input type="checkbox" disabled={!ready} checked={settings.theme_custom_css_enabled}
                  onChange={event => sidecar.send('settings.update', { patch: { theme_custom_css_enabled: event.target.checked } })}
                />Apply saved custom CSS
              </label>
            </div>
          </details>

          <div className="theme-preset-footer">
            <button type="button" disabled={!ready || activeId === DEFAULT_THEME_ID}
              onClick={() => { setAction(null); sidecar.send('theme.reset', {}); }}>Use default theme</button>
            {!activeTheme.builtin && <button className="theme-delete" type="button" disabled={!canEdit}
              onClick={() => setAction('delete')}>Delete preset</button>}
          </div>
          {action === 'delete' && !activeTheme.builtin && <div className="theme-inline-action">
            <p>Delete {activeTheme.name}?</p>
            <div className="theme-action-row">
              <button type="button" onClick={() => setAction(null)}>Cancel</button>
              <button type="button" className="theme-delete" disabled={!canEdit} onClick={() => {
                if (sidecar.send('theme.delete', { theme_id: activeId })) {
                  clearDraft();
                  setAction(null);
                }
              }}>Delete saved preset</button>
            </div>
          </div>}
        </div>
      </div>}
    </div>
  </section>;
}
