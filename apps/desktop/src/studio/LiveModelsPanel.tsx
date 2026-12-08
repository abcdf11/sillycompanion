import { useState } from 'react';
import { canStartLive } from '../lib/liveModels';
import { sidecar } from '../lib/sidecar';
import { useApp } from '../lib/store';
import type { CompanionState, LiveProfile, LiveProfileDraft, Settings } from '../protocol';

const protocolLabels: Record<LiveProfile['protocol'], string> = {
  openai: 'OpenAI Realtime or compatible',
  grok: 'Grok Voice',
  gemini: 'Gemini Live',
  haru: 'Haru-4B Full-Duplex Server (haru.server)',
  speech_cpp: 'speech.cpp Full-Duplex GGUF (/v1/dialogue)',
  moshi: 'Moshi / PersonaPlex Full-Duplex',
};

const presets: Record<LiveProfile['protocol'], Pick<LiveProfileDraft, 'model' | 'voice' | 'endpoint' | 'sample_rate' | 'frame_ms' | 'full_duplex'>> = {
  openai: { model: 'gpt-realtime', voice: 'marin', endpoint: '', sample_rate: 24000, frame_ms: 133, full_duplex: false },
  grok: { model: 'grok-voice-latest', voice: 'eve', endpoint: '', sample_rate: 24000, frame_ms: 133, full_duplex: false },
  gemini: { model: 'gemini-4-live', voice: 'Leda', endpoint: '', sample_rate: 24000, frame_ms: 133, full_duplex: true },
  haru: { model: 'higurashi-ai/Haru-4B', voice: 'default', endpoint: 'ws://127.0.0.1:8998/api/chat', sample_rate: 24000, frame_ms: 133, full_duplex: true },
  speech_cpp: { model: 'Haru-4B-GGUF', voice: 'default', endpoint: 'ws://127.0.0.1:8080/v1/dialogue', sample_rate: 24000, frame_ms: 133, full_duplex: true },
  moshi: { model: 'moshi-local', voice: 'default', endpoint: 'ws://127.0.0.1:8998/api/chat', sample_rate: 24000, frame_ms: 80, full_duplex: true },
};

function isFullDuplexProtocol(protocol?: string): boolean {
  return protocol === 'haru' || protocol === 'speech_cpp' || protocol === 'moshi';
}

export function LiveModelsPanel({ settings, companion, chatId, ready }: {
  settings: Settings; companion: CompanionState; chatId?: string; ready: boolean;
}) {
  const wb = useApp(s => s.snapshot?.workbench);
  const s2sModels = wb?.s2s_models ?? [];

  const [draft, setDraft] = useState<LiveProfileDraft | null>(null);
  const [key, setKey] = useState('');
  const [removeKey, setRemoveKey] = useState(false);

  // Local Full-Duplex S2S Importer (Haru-4B / speech.cpp GGUF / Moshi)
  const [showS2sImport, setShowS2sImport] = useState(false);
  const [s2sName, setS2sName] = useState('');
  const [s2sEngine, setS2sEngine] = useState<'auto' | 'haru_gguf' | 'haru_hf' | 'moshi_local' | 'custom_s2s'>('auto');
  const [s2sPath, setS2sPath] = useState('');
  const [s2sRefAudio, setS2sRefAudio] = useState('');
  const [s2sCmd, setS2sCmd] = useState('');
  const [s2sEndpoint, setS2sEndpoint] = useState('');
  const [s2sSampleRate, setS2sSampleRate] = useState(24000);
  const [s2sFrameMs, setS2sFrameMs] = useState(133);
  const [s2sFullDuplex, setS2sFullDuplex] = useState(true);

  const selected = settings.live_profiles.find(profile => profile.id === settings.live_profile_id);
  const editing = settings.live_profiles.find(profile => profile.id === draft?.id);
  const inCall = companion.live || !!companion.live_protocol;
  const activeFullDuplex = isFullDuplexProtocol(companion.live_protocol);

  function edit(profile?: LiveProfile) {
    if (profile) {
      const {
        id, name, protocol, model, voice, endpoint,
        model_path, server_command, ref_audio_path, sample_rate, frame_ms, full_duplex,
      } = profile;
      setDraft({
        id, name, protocol, model, voice, endpoint,
        model_path, server_command, ref_audio_path, sample_rate, frame_ms, full_duplex,
      });
    } else {
      setDraft({
        name: '',
        protocol: 'haru',
        model_path: '',
        server_command: '',
        ref_audio_path: '',
        ...presets.haru,
      });
    }
    setKey('');
    setRemoveKey(false);
  }

  return <fieldset>
    <legend>Voice conversations &amp; All Call Types</legend>
    <label>Call model<select disabled={!ready || inCall} value={settings.live_profile_id} onChange={event => {
      sidecar.send('settings.update', { patch: { live_profile_id: event.currentTarget.value } });
    }}>
      <optgroup label="Built-in Call Modes">
        <option value="">Gemini Live (Audio only · Companion settings)</option>
        <option value="chat">Chat Model + Whisper + TTS ({settings.model || 'set up a model'})</option>
      </optgroup>
      <optgroup label={`Saved Live & Full-Duplex Profiles (${settings.live_profiles.length})`}>
        {settings.live_profiles.map(profile => <option key={profile.id} value={profile.id}>{profile.name} · {profile.model} ({profile.protocol})</option>)}
      </optgroup>
    </select></label>
    {settings.live_profile_id === 'chat' && <p className="muted">Whisper transcribes on this device. Your chat backend receives the transcript, persona, and matching lore as usual. Replies use the selected text-to-speech provider.</p>}
    {selected && !isFullDuplexProtocol(selected.protocol) && selected.protocol !== 'gemini' && (
      <p className="muted">Click Mic to start streaming to {selected.endpoint || protocolLabels[selected.protocol]}, and click again to send the turn.</p>
    )}
    {selected && isFullDuplexProtocol(selected.protocol) && (
      <p className="muted">
        Full-duplex S2S ({selected.sample_rate} Hz / {selected.frame_ms} ms frames) on <code>{selected.endpoint || presets[selected.protocol].endpoint}</code>.
        {selected.server_command ? ' Auto-launches your local speech server lazily on call start and stops it on End call.' : ''}
      </p>
    )}
    <div className="feature-buttons">
      <button className="primary" disabled={!ready || !chatId || inCall || !canStartLive(settings)} onClick={() => sidecar.send('companion.control', { action: 'start_live', chat_id: chatId })}>Start Live</button>
      <button className="primary" disabled={!ready || inCall || !settings.gemini_api_key} onClick={() => sidecar.send('companion.control', { action: 'start_live_full', chat_id: chatId })}>Start Live + Screen + Audio + OpenClaw</button>
      <button disabled={!ready || !inCall} onClick={() => sidecar.send('companion.control', { action: 'stop_live' })}>End call</button>
      {inCall && companion.live_protocol !== 'gemini' && <button aria-pressed={companion.mic} onClick={() => sidecar.send('companion.control', {
        action: companion.live ? (companion.mic ? 'ptt_stop' : 'ptt_start') : (companion.mic ? 'mic_stop' : 'mic_start'),
        chat_id: chatId,
      })}>{activeFullDuplex ? (companion.mic ? 'Mute mic' : 'Unmute mic') : (companion.mic ? 'Send recording' : 'Mic')}</button>}
      <button type="button" disabled={!ready || inCall} onClick={() => edit()}>Add Live model</button>
      {selected && <button type="button" disabled={!ready || inCall} onClick={() => edit(selected)}>Edit profile</button>}
      <button type="button" disabled={!ready || inCall} onClick={() => setShowS2sImport(v => !v)}>
        {showS2sImport ? 'Hide local S2S importer' : 'Import local Haru / GGUF'}
      </button>
    </div>

    {showS2sImport && (
      <form
        style={{ marginTop: 12 }}
        onSubmit={event => {
          event.preventDefault();
          sidecar.send('s2s.register', {
            model_path: s2sPath.trim(),
            name: s2sName.trim(),
            engine: s2sEngine,
            server_command: s2sCmd.trim(),
            ref_audio_path: s2sRefAudio.trim(),
            endpoint: s2sEndpoint.trim(),
            sample_rate: s2sSampleRate,
            frame_ms: s2sFrameMs,
            full_duplex: s2sFullDuplex,
            create_live_profile: true,
          });
          setS2sName('');
          setS2sPath('');
          setS2sRefAudio('');
          setS2sCmd('');
          setS2sEndpoint('');
          setShowS2sImport(false);
        }}
      >
        <div className="subcard">
          <strong>Import local Full-Duplex Speech Model (Haru-4B, speech.cpp GGUF, Moshi)</strong>
          <p className="muted" style={{ marginTop: 4 }}>
            Links an existing <code>.gguf</code> file or HuggingFace model folder directly without duplicating multi-GB weights. Optionally supply a launch command with <code>{'{model_path}'}</code> so SillyCompanion spawns it only during calls.
          </p>
          <div className="form-grid" style={{ marginTop: 8 }}>
            <label>Display name<input maxLength={120} value={s2sName} onChange={e => setS2sName(e.target.value)} placeholder="Haru-4B Local"/></label>
            <label>Runtime engine<select value={s2sEngine} onChange={e => setS2sEngine(e.target.value as typeof s2sEngine)}>
              <option value="auto">Auto-detect (.gguf / HF folder)</option>
              <option value="haru_gguf">Haru-4B GGUF (speech.cpp :8080)</option>
              <option value="haru_hf">Haru-4B HuggingFace (haru.server :8998)</option>
              <option value="moshi_local">Moshi / PersonaPlex (:8998)</option>
              <option value="custom_s2s">Custom 24 kHz PCM WebSocket</option>
            </select></label>
            <label>Local model path (.gguf or folder)<input maxLength={1000} value={s2sPath} onChange={e => setS2sPath(e.target.value)} placeholder="C:\Models\Haru-4B-Q8_0.gguf"/></label>
            <label>Reference voice clip (.wav, optional)<input maxLength={1000} value={s2sRefAudio} onChange={e => setS2sRefAudio(e.target.value)} placeholder="C:\Voices\character_ref.wav"/></label>
            <label>WebSocket endpoint (blank = engine default)<input maxLength={1000} value={s2sEndpoint} onChange={e => setS2sEndpoint(e.target.value)} placeholder="ws://127.0.0.1:8998/api/chat"/></label>
            <label>Auto-launch server command (optional)<input maxLength={1000} value={s2sCmd} onChange={e => setS2sCmd(e.target.value)} placeholder="speech-server --model {model_path} --port 8080"/></label>
            <label>Sample rate (Hz)<input type="number" min={8000} max={48000} value={s2sSampleRate} onChange={e => setS2sSampleRate(Number(e.target.value))}/></label>
            <label>Frame clock (ms, Haru = 133)<input type="number" min={20} max={500} value={s2sFrameMs} onChange={e => setS2sFrameMs(Number(e.target.value))}/></label>
          </div>
          <label className="checkbox-label" style={{ marginTop: 6 }}>
            <input type="checkbox" checked={s2sFullDuplex} onChange={e => setS2sFullDuplex(e.target.checked)}/>
            Always-on full-duplex mic (interrupt &amp; overlap naturally; uncheck for Mic toggle)
          </label>
          <div className="feature-buttons" style={{ marginTop: 8 }}>
            <button type="submit" className="primary" disabled={!ready || (!s2sPath.trim() && !s2sEndpoint.trim())}>Register &amp; Select Live Profile</button>
            <button type="button" onClick={() => setShowS2sImport(false)}>Cancel</button>
          </div>
        </div>
      </form>
    )}

    {s2sModels.length > 0 && (
      <div className="subcard" style={{ marginTop: 10 }}>
        <strong>Registered local S2S models ({s2sModels.length})</strong>
        {s2sModels.map(m => (
          <div key={m.id} className="subcard-head" style={{ marginTop: 6 }}>
            <div>
              <strong>{m.name}</strong> <span className="emotion-label">{m.engine}</span>{' '}
              <small className="muted">{m.model_path || m.endpoint}</small>
            </div>
            <button type="button" disabled={!ready || inCall} onClick={() => sidecar.send('s2s.delete', { model_id: m.id })}>Remove</button>
          </div>
        ))}
      </div>
    )}

    {draft && <form onSubmit={event => {
      event.preventDefault();
      sidecar.send('live.profile.save', { ...draft, api_key: removeKey ? '' : key || undefined });
      setDraft(null);
      setKey('');
    }}>
      <div className="form-grid">
        <label>Profile name<input required maxLength={100} value={draft.name} onChange={event => setDraft({ ...draft, name: event.target.value })}/></label>
        <label>Live API<select value={draft.protocol} onChange={event => {
          const protocol = event.target.value as LiveProfile['protocol'];
          setDraft({ ...draft, ...presets[protocol], protocol });
          setKey('');
        }}>{Object.entries(protocolLabels).map(([id, label]) => <option key={id} value={id}>{label}</option>)}</select></label>
        <label>Model ID<input required maxLength={250} value={draft.model} onChange={event => setDraft({ ...draft, model: event.target.value })}/></label>
        <label>Voice ID / clone label<input required maxLength={250} value={draft.voice} onChange={event => setDraft({ ...draft, voice: event.target.value })}/></label>
        {draft.protocol !== 'gemini' && <label>Custom WebSocket endpoint<input maxLength={1000} placeholder={presets[draft.protocol].endpoint || 'Use the provider endpoint'} value={draft.endpoint} onChange={event => setDraft({ ...draft, endpoint: event.target.value })}/></label>}
        {isFullDuplexProtocol(draft.protocol) ? (
          <>
            <label>Local model path (.gguf or folder)<input maxLength={1000} value={draft.model_path ?? ''} onChange={event => setDraft({ ...draft, model_path: event.target.value })}/></label>
            <label>Reference voice (.wav)<input maxLength={1000} value={draft.ref_audio_path ?? ''} onChange={event => setDraft({ ...draft, ref_audio_path: event.target.value })}/></label>
            <label>Auto-launch command (optional)<input maxLength={1000} value={draft.server_command ?? ''} onChange={event => setDraft({ ...draft, server_command: event.target.value })}/></label>
            <label>Sample rate (Hz)<input type="number" min={8000} max={48000} value={draft.sample_rate ?? 24000} onChange={event => setDraft({ ...draft, sample_rate: Number(event.target.value) })}/></label>
            <label>Frame clock (ms)<input type="number" min={20} max={500} value={draft.frame_ms ?? 133} onChange={event => setDraft({ ...draft, frame_ms: Number(event.target.value) })}/></label>
          </>
        ) : (
          <label>API key<input type="password" autoComplete="new-password" maxLength={4000} disabled={removeKey} value={key} placeholder={editing?.has_api_key ? 'Saved' : 'Enter key'} onChange={event => setKey(event.target.value)}/></label>
        )}
      </div>
      {isFullDuplexProtocol(draft.protocol) && (
        <label className="checkbox-label">
          <input type="checkbox" checked={draft.full_duplex ?? true} onChange={event => setDraft({ ...draft, full_duplex: event.target.checked })}/>
          Full-duplex always-on mic
        </label>
      )}
      {editing?.has_api_key && !isFullDuplexProtocol(draft.protocol) && (
        <label><input type="checkbox" checked={removeKey} onChange={event => setRemoveKey(event.target.checked)}/> Remove stored API key</label>
      )}
      <div className="feature-buttons">
        <button disabled={!ready || inCall}>Save profile</button>
        <button type="button" onClick={() => { setDraft(null); setKey(''); }}>Cancel</button>
        {editing && <button type="button" disabled={!ready || inCall} onClick={() => {
          sidecar.send('live.profile.delete', { id: editing.id });
          setDraft(null);
          setKey('');
        }}>Delete profile</button>}
      </div>
    </form>}
  </fieldset>;
}
