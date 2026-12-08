import { useEffect, useState } from 'react';
import { sidecar } from '../lib/sidecar';
import type { CompanionState, Settings, SettingsPatch } from '../protocol';

const LIVE_MODELS: ReadonlyArray<{ id: string; label: string }> = [
  { id: 'gemini-2.5-flash-native-audio-preview-12-2025', label: 'Gemini 2.5 Flash Native Audio · Dec 2025 (Recommended)' },
  { id: 'gemini-2.5-flash-native-audio-preview-09-2025', label: 'Gemini 2.5 Flash Native Audio · Sep 2025' },
  { id: 'gemini-3.1-flash-live-preview', label: 'Gemini 3.1 Flash Live Preview' },
  { id: 'gemini-live-2.5-flash-preview', label: 'Gemini Live 2.5 Flash Preview' },
  { id: 'gemini-2.0-flash-live-001', label: 'Gemini 2.0 Flash Live' },
];

const LIVE_VOICES: ReadonlyArray<string> = [
  'Leda', 'Achernar', 'Aoede', 'Puck', 'Charon', 'Kore', 'Fenrir', 'Zephyr',
];

export function GeminiLivePanel({
  settings,
  companion,
  chatId,
  ready,
}: {
  settings: Settings;
  companion: CompanionState;
  chatId?: string;
  ready: boolean;
}) {
  const [geminiKey, setGeminiKey] = useState('');
  const [model, setModel] = useState(settings.live_model);
  const [voice, setVoice] = useState(settings.live_voice);

  useEffect(() => {
    setModel(settings.live_model);
  }, [settings.live_model]);

  useEffect(() => {
    setVoice(settings.live_voice);
  }, [settings.live_voice]);

  const modelPreset = LIVE_MODELS.some(m => m.id === model) ? model : '';
  const voicePreset = LIVE_VOICES.includes(voice) ? voice : '';
  const inCall = companion.live || !!companion.live_protocol;

  function toggle(key: 'live_auto_start' | 'live_continuous_screen' | 'live_continuous_pc_audio') {
    sidecar.send('settings.update', { patch: { [key]: !settings[key] } as SettingsPatch });
  }

  return (
    <fieldset>
      <legend>Gemini Live settings</legend>
      <p className="muted">
        Streams your microphone to Gemini with real-time audio replies. When enabled, Gemini can watch your screen, hear PC audio, and delegate tasks to OpenClaw (<code>do_task</code>).
      </p>
      <div className="toggle-grid" style={{ marginBottom: 12 }}>
        {([
          ['live_auto_start', 'Auto-start Live API on app launch', 'Starts Gemini Live automatically once your Gemini API key is saved.'],
          ['live_continuous_screen', 'Watch screen continuously during Live calls', 'Streams primary screen updates without a 60s limit while Live is active (paused by Blindfold).'],
          ['live_continuous_pc_audio', 'Hear PC audio continuously during Live calls', 'Forwards system/browser/game audio notes to Gemini for the full Live call.'],
        ] as const).map(([key, title, description]) => (
          <label className="toggle-row" key={key}>
            <div>
              <strong>{title}</strong>
              <small>{description}</small>
            </div>
            <input disabled={!ready} type="checkbox" checked={settings[key]} onChange={() => toggle(key)} />
          </label>
        ))}
      </div>
      <form
        onSubmit={event => {
          event.preventDefault();
          const patch: SettingsPatch = { live_model: model, live_voice: voice };
          if (geminiKey) patch.gemini_api_key = geminiKey;
          sidecar.send('settings.update', { patch });
          setGeminiKey('');
        }}
      >
        <div className="form-grid">
          <label>
            Gemini API key
            <input
              type="password"
              autoComplete="new-password"
              value={geminiKey}
              placeholder={settings.gemini_api_key ? 'Original key migrated / saved' : 'Paste a Gemini API key'}
              onChange={event => setGeminiKey(event.target.value)}
            />
          </label>
          <label>
            Live API model preset
            <select
              value={modelPreset}
              onChange={event => {
                if (event.target.value) setModel(event.target.value);
              }}
            >
              {LIVE_MODELS.map(m => (
                <option key={m.id} value={m.id}>
                  {m.label}
                </option>
              ))}
              <option value="">Custom model ID…</option>
            </select>
          </label>
          <label>
            Live model
            <input
              value={model}
              onChange={event => setModel(event.target.value)}
              placeholder="gemini-2.5-flash-native-audio-preview-12-2025"
              required
            />
          </label>
          <label>
            Live voice preset
            <select
              value={voicePreset}
              onChange={event => {
                if (event.target.value) setVoice(event.target.value);
              }}
            >
              {LIVE_VOICES.map(v => (
                <option key={v} value={v}>
                  {v}
                </option>
              ))}
              <option value="">Custom voice…</option>
            </select>
          </label>
          <label>
            Live voice
            <input value={voice} onChange={event => setVoice(event.target.value)} required />
          </label>
        </div>
        <div className="feature-buttons">
          <button disabled={!ready}>Save live-call settings</button>
          <button
            type="button"
            disabled={!ready || !settings.gemini_api_key || inCall}
            className="primary"
            onClick={() => sidecar.send('companion.control', { action: 'start_live_full', chat_id: chatId })}
          >
            Start Live + Screen + Audio + OpenClaw
          </button>
          <button
            type="button"
            disabled={!ready || !settings.gemini_api_key || inCall}
            onClick={() => sidecar.send('companion.control', { action: 'start_gemini', chat_id: chatId })}
          >
            Start Live
          </button>
          <button
            type="button"
            disabled={!settings.gemini_api_key}
            onClick={() => sidecar.send('settings.update', { patch: { gemini_api_key: '' } })}
          >
            Clear key
          </button>
        </div>
      </form>
    </fieldset>
  );
}
