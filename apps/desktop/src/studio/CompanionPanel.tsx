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
  const audioDevices = useApp(s => s.audioDevices);
  const [geminiKey, setGeminiKey] = useState('');
  const [elevenKey, setElevenKey] = useState('');
  const [model, setModel] = useState(snapshot.settings.live_model);
  const [voice, setVoice] = useState(snapshot.settings.live_voice);
  const [ttsProvider, setTtsProvider] = useState(snapshot.settings.tts_provider);
  const [ttsVoice, setTtsVoice] = useState(snapshot.settings.tts_voice);
  const [kokoroUrl, setKokoroUrl] = useState(snapshot.settings.kokoro_url);
  const [kokoroVoice, setKokoroVoice] = useState(snapshot.settings.kokoro_voice);
  const [elevenVoiceId, setElevenVoiceId] = useState(snapshot.settings.elevenlabs_voice_id);
  const [elevenModelId, setElevenModelId] = useState(snapshot.settings.elevenlabs_model_id);
  const [gptUrl, setGptUrl] = useState(snapshot.settings.gpt_sovits_url);
  const [gptRefAudio, setGptRefAudio] = useState(snapshot.settings.gpt_sovits_ref_audio);
  const [gptPromptText, setGptPromptText] = useState(snapshot.settings.gpt_sovits_prompt_text);
  const [gptLang, setGptLang] = useState(snapshot.settings.gpt_sovits_lang);
  const { settings, companion } = snapshot;
  useEffect(() => { if (ready) sidecar.send('audio.list_devices', {}); }, [ready]);
  useEffect(() => { setModel(snapshot.settings.live_model); }, [snapshot.settings.live_model]);
  useEffect(() => { setVoice(snapshot.settings.live_voice); }, [snapshot.settings.live_voice]);
  useEffect(() => {
    setTtsProvider(snapshot.settings.tts_provider);
    setTtsVoice(snapshot.settings.tts_voice);
    setKokoroUrl(snapshot.settings.kokoro_url);
    setKokoroVoice(snapshot.settings.kokoro_voice);
    setElevenVoiceId(snapshot.settings.elevenlabs_voice_id);
    setElevenModelId(snapshot.settings.elevenlabs_model_id);
    setGptUrl(snapshot.settings.gpt_sovits_url);
    setGptRefAudio(snapshot.settings.gpt_sovits_ref_audio);
    setGptPromptText(snapshot.settings.gpt_sovits_prompt_text);
    setGptLang(snapshot.settings.gpt_sovits_lang);
  }, [snapshot.settings]);
  const modelPreset = LIVE_MODELS.some(m => m.id === model) ? model : '';
  const voicePreset = LIVE_VOICES.includes(voice) ? voice : '';
  const control = (action: CompanionAction) => sidecar.send('companion.control', { action });
  function toggle(key: 'pet_roam' | 'pet_perch' | 'pet_idle_motion' | 'pet_reduced_motion' | 'pet_always_on_top' | 'pet_blindfold' | 'share_active_window' | 'voice_enabled' | 'pc_control_enabled' | 'legacy_persona_enabled' | 'live_auto_start' | 'live_continuous_screen' | 'live_continuous_pc_audio') {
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
      ['share_active_window', 'Share active window title', 'Off by default. Sends only the foreground window title (no pixels) so app-change triggers and {{active_window}} work. Password, banking, sign-in and private windows become "a private window". Paused by Blindfold.'],
      ['voice_enabled', 'Read replies aloud', 'Original high-pitched Edge TTS voice. Reply text is sent to the speech service.'],
      ['legacy_persona_enabled', 'Use original persona & memory', 'Load locally migrated brain files into the selected model prompt.'],
      ['pc_control_enabled', 'Allow computer-action proposals', 'Windows mouse and keyboard tools. Every action still needs your approval.'],
    ] as const).map(([key, title, description]) => <label className="toggle-row" key={key}><div><strong>{title}</strong><small>{description}</small></div><input disabled={!ready} type="checkbox" checked={settings[key]} onChange={() => toggle(key)}/></label>)}</div></fieldset>
    <fieldset><legend>Talk to SillyCompanion &amp; Audio Devices</legend><p className="muted">Choose which microphone and speaker/headphone output SillyCompanion uses for Live calls, Whisper push-to-talk, TTS playback, and PC audio capture.</p>
      <div className="form-grid" style={{ marginBottom: 10 }}>
        <label>Microphone (Input)
          <select disabled={!ready} value={settings.audio_input_device} onChange={e => sidecar.send('settings.update', { patch: { audio_input_device: e.target.value } })}>
            <option value="">System default microphone</option>
            {settings.audio_input_device && !(audioDevices?.inputs ?? []).some(d => d.name === settings.audio_input_device) && (
              <option value={settings.audio_input_device}>{settings.audio_input_device} (saved)</option>
            )}
            {(audioDevices?.inputs ?? []).map(dev => (
              <option key={dev.id} value={dev.name}>
                {dev.name}{dev.is_default ? ' (Default)' : ''}{dev.hostapi ? ` · ${dev.hostapi}` : ''}
              </option>
            ))}
          </select>
        </label>
        <label>Speaker / Headphones (Output)
          <select disabled={!ready} value={settings.audio_output_device} onChange={e => sidecar.send('settings.update', { patch: { audio_output_device: e.target.value } })}>
            <option value="">System default output</option>
            {settings.audio_output_device && !(audioDevices?.outputs ?? []).some(d => d.name === settings.audio_output_device) && (
              <option value={settings.audio_output_device}>{settings.audio_output_device} (saved)</option>
            )}
            {(audioDevices?.outputs ?? []).map(dev => (
              <option key={dev.id} value={dev.name}>
                {dev.name}{dev.is_default ? ' (Default)' : ''}{dev.hostapi ? ` · ${dev.hostapi}` : ''}
              </option>
            ))}
          </select>
        </label>
      </div>
      {audioDevices?.error && <p className="muted">Audio probe note: {audioDevices.error}</p>}
      <div className="feature-buttons"><button type="button" disabled={!ready} onClick={() => sidecar.send('audio.list_devices', {})}>Refresh audio devices</button><button disabled={!ready} onClick={() => control('install_whisper')}>Download Whisper tiny.en</button><button disabled={!ready} onClick={() => control('stop_speaking')}>Stop speaking</button></div>
    </fieldset>
    <fieldset><legend>Voice engine &amp; timed visemes (TTS)</legend><p className="muted">Select Edge TTS (free built-in), Kokoro, ElevenLabs (with native alignment visemes), or GPT-SoVITS.</p><form onSubmit={event => {
      event.preventDefault();
      const patch: SettingsPatch = {
        tts_provider: ttsProvider,
        tts_voice: ttsVoice,
        kokoro_url: kokoroUrl,
        kokoro_voice: kokoroVoice,
        elevenlabs_voice_id: elevenVoiceId,
        elevenlabs_model_id: elevenModelId,
        gpt_sovits_url: gptUrl,
        gpt_sovits_ref_audio: gptRefAudio,
        gpt_sovits_prompt_text: gptPromptText,
        gpt_sovits_lang: gptLang,
      };
      if (elevenKey) patch.elevenlabs_api_key = elevenKey;
      sidecar.send('settings.update', { patch });
      setElevenKey('');
    }}><div className="form-grid">
      <label>TTS provider<select value={ttsProvider} onChange={e => setTtsProvider(e.target.value as typeof ttsProvider)}><option value="edge">Edge TTS (built-in)</option><option value="kokoro">Kokoro TTS server</option><option value="elevenlabs">ElevenLabs</option><option value="gpt_sovits">GPT-SoVITS</option></select></label>
      {ttsProvider === 'edge' && <label>Edge voice<input value={ttsVoice} onChange={e => setTtsVoice(e.target.value)} placeholder="en-US-AnaNeural"/></label>}
      {ttsProvider === 'kokoro' && <><label>Kokoro API URL<input value={kokoroUrl} onChange={e => setKokoroUrl(e.target.value)} placeholder="http://127.0.0.1:8880"/></label><label>Kokoro voice<input value={kokoroVoice} onChange={e => setKokoroVoice(e.target.value)} placeholder="af_heart"/></label></>}
      {ttsProvider === 'elevenlabs' && <><label>ElevenLabs API key<input type="password" autoComplete="new-password" value={elevenKey} onChange={e => setElevenKey(e.target.value)} placeholder={settings.elevenlabs_api_key ? 'Key saved · enter to replace' : 'xi-api-key'}/></label><label>Voice ID<input value={elevenVoiceId} onChange={e => setElevenVoiceId(e.target.value)}/></label><label>Model ID<input value={elevenModelId} onChange={e => setElevenModelId(e.target.value)}/></label></>}
      {ttsProvider === 'gpt_sovits' && <><label>GPT-SoVITS API URL<input value={gptUrl} onChange={e => setGptUrl(e.target.value)} placeholder="http://127.0.0.1:9880"/></label><label>Reference audio path<input value={gptRefAudio} onChange={e => setGptRefAudio(e.target.value)} placeholder="C:\\path\\to\\ref.wav"/></label><label>Prompt text<input value={gptPromptText} onChange={e => setGptPromptText(e.target.value)}/></label><label>Language<input value={gptLang} onChange={e => setGptLang(e.target.value)} placeholder="en"/></label></>}
    </div><div className="feature-buttons"><button disabled={!ready}>Save TTS settings</button>{ttsProvider === 'elevenlabs' && settings.elevenlabs_api_key && <button type="button" onClick={() => sidecar.send('settings.update', { patch: { elevenlabs_api_key: '' } })}>Clear ElevenLabs key</button>}</div></form></fieldset>
    <fieldset><legend>Original Gemini Live call</legend><p className="muted">Streams your microphone to Gemini with real-time audio replies. When enabled, Gemini can watch your screen, hear PC audio, and delegate tasks to OpenClaw (<code>do_task</code>).</p><div className="toggle-grid" style={{ marginBottom: 12 }}>{([
      ['live_auto_start', 'Auto-start Live API on app launch', 'Starts Gemini Live automatically once your Gemini API key is saved.'],
      ['live_continuous_screen', 'Watch screen continuously during Live calls', 'Streams primary screen updates without a 60s limit while Live is active (paused by Blindfold).'],
      ['live_continuous_pc_audio', 'Hear PC audio continuously during Live calls', 'Forwards system/browser/game audio notes to Gemini for the full Live call.'],
    ] as const).map(([key, title, description]) => <label className="toggle-row" key={key}><div><strong>{title}</strong><small>{description}</small></div><input disabled={!ready} type="checkbox" checked={settings[key]} onChange={() => toggle(key)}/></label>)}</div><form onSubmit={event => { event.preventDefault(); const patch: SettingsPatch = { live_model: model, live_voice: voice }; if (geminiKey) patch.gemini_api_key = geminiKey; sidecar.send('settings.update', { patch }); setGeminiKey(''); }}><div className="form-grid"><label>Gemini API key<input type="password" autoComplete="new-password" value={geminiKey} placeholder={settings.gemini_api_key ? 'Original key migrated / saved' : 'Paste a Gemini API key'} onChange={event => setGeminiKey(event.target.value)}/></label><label>Live API model preset<select value={modelPreset} onChange={event => { if (event.target.value) setModel(event.target.value); }}>{LIVE_MODELS.map(m => <option key={m.id} value={m.id}>{m.label}</option>)}<option value="">Custom model ID…</option></select></label><label>Live model<input value={model} onChange={event => setModel(event.target.value)} placeholder="gemini-2.5-flash-native-audio-preview-12-2025" required/></label><label>Live voice preset<select value={voicePreset} onChange={event => { if (event.target.value) setVoice(event.target.value); }}>{LIVE_VOICES.map(v => <option key={v} value={v}>{v}</option>)}<option value="">Custom voice…</option></select></label><label>Live voice<input value={voice} onChange={event => setVoice(event.target.value)} required/></label></div><div className="feature-buttons"><button disabled={!ready}>Save live-call settings</button><button type="button" disabled={!ready || !settings.gemini_api_key || companion.live} className="primary" onClick={() => control('start_live_full')}>Start Live + Screen + Audio + OpenClaw</button><button type="button" disabled={!ready || !settings.gemini_api_key || companion.live} onClick={() => control('start_live')}>Start mic-only Live call</button><button type="button" disabled={!companion.live} onClick={() => control('stop_live')}>End call</button><button type="button" disabled={!settings.gemini_api_key} onClick={() => sidecar.send('settings.update', { patch: { gemini_api_key: '' } })}>Clear key</button></div></form></fieldset>
    <fieldset><legend>Screen & computer audio</legend><p className="muted">Watch screen and hear PC audio during Live calls ({settings.live_continuous_screen || settings.live_continuous_pc_audio ? 'continuous mode enabled' : '60s per click unless continuous mode is on'}). Ends when you stop the live call.</p><div className="feature-buttons"><button disabled={!ready || !settings.gemini_api_key || settings.pet_blindfold} onClick={() => control('check_screen')}>Check screen once</button><button disabled={!companion.live || settings.pet_blindfold || companion.screen} onClick={() => control('share_screen')}>{settings.live_continuous_screen ? 'Watch screen (continuous)' : 'Watch screen · 60 sec'}</button><button disabled={!companion.screen} onClick={() => control('stop_screen')}>Stop screen</button><button disabled={!companion.live || companion.pc_audio} onClick={() => control('listen_pc')}>{settings.live_continuous_pc_audio ? 'Hear PC audio (continuous)' : 'Hear PC audio · 60 sec'}</button><button disabled={!companion.pc_audio} onClick={() => control('stop_pc')}>Stop PC audio</button></div><p className="privacy-status">Screen: {companion.screen ? 'watching' : 'off'} · PC audio: {companion.pc_audio ? 'listening' : 'off'} · OpenClaw: {settings.openclaw_enabled ? 'attached' : 'off'} · Microphone: {companion.live ? 'live call' : companion.mic ? 'local recording' : 'off'}</p></fieldset>
    <fieldset><legend>Original Gemini website brain</legend><p className="muted">Optional fallback using your installed Edge (Windows) or Chrome browser. Sign in yourself in the browser, then finish setup here. No browser profile or sign-in data is included in the installer.</p><div className="feature-buttons"><button disabled={!ready || companion.live} onClick={() => control('web_login')}>Open Gemini sign-in</button><button disabled={!companion.web} onClick={() => control('web_finish')}>I've finished sign-in</button><button disabled={!ready || companion.live || companion.web} onClick={() => control('web_start')}>Use website brain</button><button disabled={!companion.web} onClick={() => control('web_stop')}>Use LiteLLM again</button></div></fieldset>
    <fieldset><legend>Companion activity</legend><div className="activity-log">{companion.logs.length ? companion.logs.map(log => <div key={log.id}><time>{new Date(log.created_at * 1000).toLocaleTimeString()}</time><span className="emotion-label">{log.kind}</span><p>{log.text}</p></div>) : <p className="muted">Voice, sharing and approval activity will appear here.</p>}</div></fieldset>
  </section>;
}

export function ApprovalPanel() {
  const approval = useApp(s => s.snapshot?.companion.approvals[0]);
  if (!approval) return null;
  return <div className="approval-toast" role="alertdialog" aria-label="Approve computer action"><span className="eyebrow">SILLYCOMPANION WANTS TO USE YOUR PC</span><h3>{approval.tool}</h3><pre>{JSON.stringify(approval.arguments, null, 2)}</pre><p className="muted">One action only. Expires after 60 seconds. The approved target window is restored before execution.</p><div className="feature-buttons"><button className="primary" onClick={() => sidecar.send('approval.decide', { call_id: approval.id, allow: true })}>Allow once</button><button onClick={() => sidecar.send('approval.decide', { call_id: approval.id, allow: false })}>Deny</button></div></div>;
}
