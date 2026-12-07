import { useEffect, useState } from 'react';
import { resetPet } from '../lib/desktop';
import { sidecar } from '../lib/sidecar';
import { useApp } from '../lib/store';
import type { CompanionAction, SettingsPatch } from '../protocol';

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

export function CompanionPanel({ ready }: { ready: boolean }) {
  const snapshot = useApp(s => s.snapshot)!;
  const [geminiKey, setGeminiKey] = useState('');
  const [model, setModel] = useState(snapshot.settings.live_model);
  const [voice, setVoice] = useState(snapshot.settings.live_voice);
  const { settings, companion } = snapshot;
  useEffect(() => { setModel(snapshot.settings.live_model); }, [snapshot.settings.live_model]);
  useEffect(() => { setVoice(snapshot.settings.live_voice); }, [snapshot.settings.live_voice]);
  const modelPreset = LIVE_MODELS.some(m => m.id === model) ? model : '';
  const voicePreset = LIVE_VOICES.includes(voice) ? voice : '';
  const control = (action: CompanionAction) => sidecar.send('companion.control', { action });
  function toggle(key: 'pet_roam' | 'pet_perch' | 'pet_idle_motion' | 'pet_reduced_motion' | 'pet_always_on_top' | 'pet_blindfold' | 'voice_enabled' | 'pc_control_enabled' | 'legacy_persona_enabled') {
    sidecar.send('settings.update', { patch: { [key]: !settings[key] } as SettingsPatch });
  }
  return <section className="settings-content companion-settings">
    <div className="section-heading"><div><h2>A companion that lives with you.</h2><p className="muted">SillyCompanion&apos;s interactive pet, voice, and awareness controls in one app.</p></div><button onClick={() => void resetPet()}>Bring Companion home</button></div>
    <div className="companion-status" role="status"><span className={`status-dot ${companion.live || companion.voice ? 'online' : ''}`}/>{companion.status}</div>
    <fieldset><legend>Life on your desktop</legend><div className="toggle-grid">{([
      ['pet_roam', 'Desktop roam', 'Little hops around your monitor. Pauses when you interact.'],
      ['pet_perch', 'Titlebar perching', 'Sit on top of the active window titlebar when headroom is available (bounds only; no titles captured).'],
      ['pet_idle_motion', 'Breathing, blinking & eye tracking', 'Gentle movement, with a reduced-motion preference respected.'],
      ['pet_reduced_motion', 'Reduced motion (accessibility)', 'Disable hops, titlebar perching, and idle animation loops.'],
      ['pet_always_on_top', 'Always on top', 'Keep your companion visible while you work.'],
      ['pet_blindfold', 'Blindfold', 'Cover her eyes and stop any screen sharing.'],
      ['voice_enabled', 'Read replies aloud', 'Original high-pitched Edge TTS voice. Reply text is sent to the speech service.'],
      ['legacy_persona_enabled', 'Use original persona & memory', 'Load locally migrated brain files into the selected model prompt.'],
      ['pc_control_enabled', 'Allow computer-action proposals', 'Windows mouse and keyboard tools. Every action still needs your approval.'],
    ] as const).map(([key, title, description]) => <label className="toggle-row" key={key}><div><strong>{title}</strong><small>{description}</small></div><input disabled={!ready} type="checkbox" checked={settings[key]} onChange={() => toggle(key)}/></label>)}</div></fieldset>
    <fieldset><legend>Talk to SillyCompanion</legend><p className="muted">Click the Mic button (in Conversation or on the pet) to start recording, then click Stop to transcribe and send. Whisper runs on your PC; download its tiny.en model once before the first use.</p><div className="feature-buttons"><button disabled={!ready} onClick={() => control('install_whisper')}>Download Whisper tiny.en</button><button disabled={!ready} onClick={() => control('stop_speaking')}>Stop speaking</button></div></fieldset>
    <fieldset><legend>Original Gemini Live call</legend><p className="muted">A live call streams your microphone to Gemini and plays its voice response. Screen and PC audio stay separate controls.</p><form onSubmit={event => { event.preventDefault(); const patch: SettingsPatch = { live_model: model, live_voice: voice }; if (geminiKey) patch.gemini_api_key = geminiKey; sidecar.send('settings.update', { patch }); setGeminiKey(''); }}><div className="form-grid"><label>Gemini API key<input type="password" autoComplete="new-password" value={geminiKey} placeholder={settings.gemini_api_key ? 'Original key migrated / saved' : 'Paste a Gemini API key'} onChange={event => setGeminiKey(event.target.value)}/></label><label>Live API model preset<select value={modelPreset} onChange={event => { if (event.target.value) setModel(event.target.value); }}>{LIVE_MODELS.map(m => <option key={m.id} value={m.id}>{m.label}</option>)}<option value="">Custom model ID…</option></select></label><label>Live model<input value={model} onChange={event => setModel(event.target.value)} placeholder="gemini-2.5-flash-native-audio-preview-12-2025" required/></label><label>Live voice preset<select value={voicePreset} onChange={event => { if (event.target.value) setVoice(event.target.value); }}>{LIVE_VOICES.map(v => <option key={v} value={v}>{v}</option>)}<option value="">Custom voice…</option></select></label><label>Live voice<input value={voice} onChange={event => setVoice(event.target.value)} required/></label></div><div className="feature-buttons"><button disabled={!ready}>Save live-call settings</button><button type="button" disabled={!ready || !settings.gemini_api_key || companion.live} className="primary" onClick={() => control('start_live')}>Start live call · share mic</button><button type="button" disabled={!companion.live} onClick={() => control('stop_live')}>End call</button><button type="button" disabled={!settings.gemini_api_key} onClick={() => sidecar.send('settings.update', { patch: { gemini_api_key: '' } })}>Clear key</button></div></form></fieldset>
    <fieldset><legend>Screen & computer audio</legend><p className="muted">These controls send captured content to Gemini. Sharing lasts 60 seconds per click and ends when you stop the live call.</p><div className="feature-buttons"><button disabled={!ready || !settings.gemini_api_key || settings.pet_blindfold} onClick={() => control('check_screen')}>Check screen once</button><button disabled={!companion.live || settings.pet_blindfold || companion.screen} onClick={() => control('share_screen')}>Share primary screen · 60 sec</button><button disabled={!companion.screen} onClick={() => control('stop_screen')}>Stop screen</button><button disabled={!companion.live || companion.pc_audio} onClick={() => control('listen_pc')}>Share PC audio · 60 sec</button><button disabled={!companion.pc_audio} onClick={() => control('stop_pc')}>Stop PC audio</button></div><p className="privacy-status">Screen: {companion.screen ? 'sharing' : 'off'} · PC audio: {companion.pc_audio ? 'sharing' : 'off'} · Microphone: {companion.live ? 'live call' : companion.mic ? 'local recording' : 'off'}</p></fieldset>
    <fieldset><legend>Original Gemini website brain</legend><p className="muted">Optional fallback using your installed Edge (Windows) or Chrome browser. Sign in yourself in the browser, then finish setup here. No browser profile or sign-in data is included in the installer.</p><div className="feature-buttons"><button disabled={!ready || companion.live} onClick={() => control('web_login')}>Open Gemini sign-in</button><button disabled={!companion.web} onClick={() => control('web_finish')}>I've finished sign-in</button><button disabled={!ready || companion.live || companion.web} onClick={() => control('web_start')}>Use website brain</button><button disabled={!companion.web} onClick={() => control('web_stop')}>Use LiteLLM again</button></div></fieldset>
    <fieldset><legend>Companion activity</legend><div className="activity-log">{companion.logs.length ? companion.logs.map(log => <div key={log.id}><time>{new Date(log.created_at * 1000).toLocaleTimeString()}</time><span className="emotion-label">{log.kind}</span><p>{log.text}</p></div>) : <p className="muted">Voice, sharing and approval activity will appear here.</p>}</div></fieldset>
  </section>;
}

export function ApprovalPanel() {
  const approval = useApp(s => s.snapshot?.companion.approvals[0]);
  if (!approval) return null;
  return <div className="approval-toast" role="alertdialog" aria-label="Approve computer action"><span className="eyebrow">SILLYCOMPANION WANTS TO USE YOUR PC</span><h3>{approval.tool}</h3><pre>{JSON.stringify(approval.arguments, null, 2)}</pre><p className="muted">One action only. Expires after 60 seconds. The approved target window is restored before execution.</p><div className="feature-buttons"><button className="primary" onClick={() => sidecar.send('approval.decide', { call_id: approval.id, allow: true })}>Allow once</button><button onClick={() => sidecar.send('approval.decide', { call_id: approval.id, allow: false })}>Deny</button></div></div>;
}
