import { useState } from 'react';
import { canStartLive } from '../lib/liveModels';
import { sidecar } from '../lib/sidecar';
import type { CompanionState, LiveProfile, LiveProfileDraft, Settings } from '../protocol';

const protocolLabels: Record<LiveProfile['protocol'], string> = {
  openai: 'OpenAI Realtime or compatible',
  grok: 'Grok Voice',
  gemini: 'Gemini Live',
};

const presets: Record<LiveProfile['protocol'], Pick<LiveProfileDraft, 'model' | 'voice'>> = {
  openai: { model: 'gpt-realtime', voice: 'marin' },
  grok: { model: 'grok-voice-latest', voice: 'eve' },
  gemini: { model: 'gemini-4-live', voice: 'Leda' },
};

export function LiveModelsPanel({ settings, companion, chatId, ready }: {
  settings: Settings; companion: CompanionState; chatId?: string; ready: boolean;
}) {
  const [draft, setDraft] = useState<LiveProfileDraft | null>(null);
  const [key, setKey] = useState('');
  const [removeKey, setRemoveKey] = useState(false);
  const selected = settings.live_profiles.find(profile => profile.id === settings.live_profile_id);
  const editing = settings.live_profiles.find(profile => profile.id === draft?.id);
  const inCall = companion.live || !!companion.live_protocol;

  function edit(profile?: LiveProfile) {
    if (profile) {
      const { id, name, protocol, model, voice, endpoint } = profile;
      setDraft({ id, name, protocol, model, voice, endpoint });
    } else {
      setDraft({ name: '', protocol: 'openai', endpoint: '', ...presets.openai });
    }
    setKey('');
    setRemoveKey(false);
  }

  return <fieldset>
    <legend>Voice conversations</legend>
    <label>Call model<select disabled={!ready || inCall} value={settings.live_profile_id} onChange={event => {
      sidecar.send('settings.update', { patch: { live_profile_id: event.currentTarget.value } });
    }}>
      <option value="">Gemini Live (Companion settings)</option>
      <option value="chat">Current chat model ({settings.model || 'set up a model'})</option>
      {settings.live_profiles.map(profile => <option key={profile.id} value={profile.id}>{profile.name} · {profile.model}</option>)}
    </select></label>
    {settings.live_profile_id === 'chat' && <p className="muted">Whisper transcribes on this device. Your chat backend receives the transcript, persona, and matching lore as usual. Replies use the selected text-to-speech provider.</p>}
    {selected && selected.protocol !== 'gemini' && <p className="muted">Click Mic to start streaming to {selected.endpoint || protocolLabels[selected.protocol]}, and click again to send the turn.</p>}
    <div className="feature-buttons">
      <button className="primary" disabled={!ready || !chatId || inCall || !canStartLive(settings)} onClick={() => sidecar.send('companion.control', { action: 'start_live', chat_id: chatId })}>Start voice call</button>
      <button disabled={!ready || !inCall} onClick={() => sidecar.send('companion.control', { action: 'stop_live' })}>End call</button>
      {inCall && companion.live_protocol !== 'gemini' && <button aria-pressed={companion.mic} onClick={() => sidecar.send('companion.control', {
        action: companion.live ? (companion.mic ? 'ptt_stop' : 'ptt_start') : (companion.mic ? 'mic_stop' : 'mic_start'),
        chat_id: chatId,
      })}>{companion.mic ? 'Send recording' : 'Mic'}</button>}
      <button disabled={!ready || inCall} onClick={() => edit()}>Add Live model</button>
      {selected && <button disabled={!ready || inCall} onClick={() => edit(selected)}>Edit profile</button>}
    </div>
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
          setDraft({ ...draft, ...presets[protocol], protocol, endpoint: '' });
          setKey('');
        }}>{Object.entries(protocolLabels).map(([id, label]) => <option key={id} value={id}>{label}</option>)}</select></label>
        <label>Model ID<input required maxLength={250} value={draft.model} onChange={event => setDraft({ ...draft, model: event.target.value })}/></label>
        <label>Voice ID<input required maxLength={250} value={draft.voice} onChange={event => setDraft({ ...draft, voice: event.target.value })}/></label>
        {draft.protocol !== 'gemini' && <label>Custom WebSocket endpoint<input maxLength={1000} placeholder="Use the provider endpoint" value={draft.endpoint} onChange={event => setDraft({ ...draft, endpoint: event.target.value })}/></label>}
        <label>API key<input type="password" autoComplete="new-password" maxLength={4000} disabled={removeKey} value={key} placeholder={editing?.has_api_key ? 'Saved' : 'Enter key'} onChange={event => setKey(event.target.value)}/></label>
      </div>
      {editing?.has_api_key && <label><input type="checkbox" checked={removeKey} onChange={event => setRemoveKey(event.target.checked)}/> Remove stored API key</label>}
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
