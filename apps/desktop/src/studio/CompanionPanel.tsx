import { useEffect } from 'react';
import { resetPet } from '../lib/desktop';
import { sidecar } from '../lib/sidecar';
import { useApp } from '../lib/store';
import type { CompanionAction, SettingsPatch } from '../protocol';

export function CompanionPanel({ ready }: { ready: boolean }) {
  const snapshot = useApp(s => s.snapshot)!;
  const audioDevices = useApp(s => s.audioDevices);
  const { settings, companion } = snapshot;

  useEffect(() => {
    if (ready) sidecar.send('audio.list_devices', {});
  }, [ready]);

  const control = (action: CompanionAction) =>
    sidecar.send('companion.control', { action, chat_id: snapshot.active_chat?.id });
  const geminiCall = companion.live && companion.live_protocol === 'gemini';
  const inCall = companion.live || !!companion.live_protocol;

  function toggle(
    key:
      | 'pet_roam'
      | 'pet_perch'
      | 'pet_idle_motion'
      | 'pet_reduced_motion'
      | 'pet_always_on_top'
      | 'pet_blindfold'
      | 'share_active_window'
      | 'voice_enabled'
      | 'pc_control_enabled'
      | 'legacy_persona_enabled',
  ) {
    sidecar.send('settings.update', { patch: { [key]: !settings[key] } as SettingsPatch });
  }

  return (
    <section className="settings-content companion-settings">
      <div className="section-heading">
        <div>
          <h2>A companion that lives with you.</h2>
          <p className="muted">SillyCompanion&apos;s interactive pet, hardware audio, and desktop awareness controls. TTS &amp; Live voice models are configured in Model &amp; prompts.</p>
        </div>
        <button onClick={() => void resetPet()}>Bring Companion home</button>
      </div>

      <div className="companion-status" role="status">
        <span className={`status-dot ${inCall || companion.voice ? 'online' : ''}`} />
        {companion.status}
      </div>

      <fieldset>
        <legend>Life on your desktop</legend>
        <div className="toggle-grid">
          {([
            ['pet_roam', 'Desktop roam', 'Little hops around your monitor. Pauses when you interact.'],
            ['pet_perch', 'Titlebar perching', 'Sit on top of the active window titlebar when headroom is available (bounds only; no titles captured).'],
            ['pet_idle_motion', 'Breathing, blinking & eye tracking', 'Gentle movement, with a reduced-motion preference respected.'],
            ['pet_reduced_motion', 'Reduced motion (accessibility)', 'Disable hops, titlebar perching, and idle animation loops.'],
            ['pet_always_on_top', 'Always on top', 'Keep your companion visible while you work.'],
            ['pet_blindfold', 'Blindfold', 'Cover her eyes and stop any screen sharing.'],
            ['share_active_window', 'Share active window title', 'Off by default. Sends only the foreground window title (no pixels) so app-change triggers and {{active_window}} work. Password, banking, sign-in and private windows become "a private window". Paused by Blindfold.'],
            ['voice_enabled', 'Read replies aloud', 'Speaks replies using the TTS provider / local voice model selected in Model & prompts.'],
            ['legacy_persona_enabled', 'Use original persona & memory', 'Load locally migrated brain files into the selected model prompt.'],
            ['pc_control_enabled', 'Fast local PC actions (<1s)', 'Instant local URL/YouTube search, app launch, media keys, window switching, and Windows mouse/keyboard tools in Chat and Gemini Live. Reserves OpenClaw for large tasks. Every action still needs your approval.'],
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
      </fieldset>

      <fieldset>
        <legend>Audio Devices &amp; Whisper STT</legend>
        <p className="muted">Choose which microphone and speaker/headphone output SillyCompanion uses for Live calls, Whisper push-to-talk, TTS playback, and PC audio capture.</p>
        <div className="form-grid" style={{ marginBottom: 10 }}>
          <label>
            Microphone (Input)
            <select
              disabled={!ready}
              value={settings.audio_input_device}
              onChange={e => sidecar.send('settings.update', { patch: { audio_input_device: e.target.value } })}
            >
              <option value="">System default microphone</option>
              {settings.audio_input_device &&
                !(audioDevices?.inputs ?? []).some(d => (d.spec || d.name) === settings.audio_input_device) && (
                  <option value={settings.audio_input_device}>{settings.audio_input_device} (saved)</option>
                )}
              {(audioDevices?.inputs ?? []).map(dev => {
                const value = dev.spec || dev.name;
                return (
                  <option key={dev.spec || dev.id} value={value}>
                    {dev.name}
                    {dev.is_default ? ' (Default)' : ''}
                    {dev.hostapi ? ` · ${dev.hostapi}` : ''}
                  </option>
                );
              })}
            </select>
          </label>
          <label>
            Speaker / Headphones (Output)
            <select
              disabled={!ready}
              value={settings.audio_output_device}
              onChange={e => sidecar.send('settings.update', { patch: { audio_output_device: e.target.value } })}
            >
              <option value="">System default output</option>
              {settings.audio_output_device &&
                !(audioDevices?.outputs ?? []).some(d => (d.spec || d.name) === settings.audio_output_device) && (
                  <option value={settings.audio_output_device}>{settings.audio_output_device} (saved)</option>
                )}
              {(audioDevices?.outputs ?? []).map(dev => {
                const value = dev.spec || dev.name;
                return (
                  <option key={dev.spec || dev.id} value={value}>
                    {dev.name}
                    {dev.is_default ? ' (Default)' : ''}
                    {dev.hostapi ? ` · ${dev.hostapi}` : ''}
                  </option>
                );
              })}
            </select>
          </label>
        </div>
        {audioDevices?.error && <p className="muted">Audio probe note: {audioDevices.error}</p>}
        <div className="feature-buttons">
          <button type="button" disabled={!ready} onClick={() => sidecar.send('audio.list_devices', {})}>
            Refresh audio devices
          </button>
          <button disabled={!ready} onClick={() => control('install_whisper')}>
            Download Whisper tiny.en
          </button>
          <button disabled={!ready} onClick={() => control('stop_speaking')}>
            Stop speaking
          </button>
        </div>
      </fieldset>

      <fieldset>
        <legend>Screen &amp; computer audio</legend>
        <p className="muted">
          Watch screen and hear PC audio during Live calls ({settings.live_continuous_screen || settings.live_continuous_pc_audio ? 'continuous mode enabled' : '60s per click unless continuous mode is on'}). Ends when you stop the live call.
        </p>
        <div className="feature-buttons">
          <button disabled={!ready || !settings.gemini_api_key || settings.pet_blindfold} onClick={() => control('check_screen')}>
            Check screen once
          </button>
          <button
            disabled={!geminiCall || !settings.gemini_api_key || settings.pet_blindfold || companion.screen}
            onClick={() => control('share_screen')}
          >
            {settings.live_continuous_screen ? 'Watch screen (continuous)' : 'Watch screen · 60 sec'}
          </button>
          <button disabled={!companion.screen} onClick={() => control('stop_screen')}>
            Stop screen
          </button>
          <button
            disabled={!geminiCall || !settings.gemini_api_key || companion.pc_audio}
            onClick={() => control('listen_pc')}
          >
            {settings.live_continuous_pc_audio ? 'Hear PC audio (continuous)' : 'Hear PC audio · 60 sec'}
          </button>
          <button disabled={!companion.pc_audio} onClick={() => control('stop_pc')}>
            Stop PC audio
          </button>
        </div>
        <p className="privacy-status">
          Screen: {companion.screen ? 'watching' : 'off'} · PC audio: {companion.pc_audio ? 'listening' : 'off'} · OpenClaw:{' '}
          {settings.openclaw_enabled ? 'attached' : 'off'} · Microphone:{' '}
          {companion.live ? 'live call' : companion.mic ? 'local recording' : 'off'}
        </p>
      </fieldset>

      <fieldset>
        <legend>Original Gemini website brain</legend>
        <p className="muted">
          Optional fallback using your installed Edge (Windows) or Chrome browser. Sign in yourself in the browser, then finish setup here. No browser profile or sign-in data is included in the installer.
        </p>
        <div className="feature-buttons">
          <button disabled={!ready || inCall} onClick={() => control('web_login')}>
            Open Gemini sign-in
          </button>
          <button disabled={!companion.web} onClick={() => control('web_finish')}>
            I&apos;ve finished sign-in
          </button>
          <button disabled={!ready || inCall || companion.web} onClick={() => control('web_start')}>
            Use website brain
          </button>
          <button disabled={!companion.web} onClick={() => control('web_stop')}>
            Use LiteLLM again
          </button>
        </div>
      </fieldset>

      <fieldset>
        <legend>Companion activity</legend>
        <div className="activity-log">
          {companion.logs.length ? (
            companion.logs.map(log => (
              <div key={log.id}>
                <time>{new Date(log.created_at * 1000).toLocaleTimeString()}</time>
                <span className="emotion-label">{log.kind}</span>
                <p>{log.text}</p>
              </div>
            ))
          ) : (
            <p className="muted">Voice, sharing and approval activity will appear here.</p>
          )}
        </div>
      </fieldset>
    </section>
  );
}

export function ApprovalPanel() {
  const approval = useApp(s => s.snapshot?.companion.approvals[0]);
  if (!approval) return null;
  return (
    <div className="approval-toast" role="alertdialog" aria-label="Approve computer action">
      <span className="eyebrow">SILLYCOMPANION WANTS TO USE YOUR PC</span>
      <h3>{approval.tool}</h3>
      <pre>{JSON.stringify(approval.arguments, null, 2)}</pre>
      <p className="muted">One action only. Expires after 60 seconds. The approved target window is restored before execution.</p>
      <div className="feature-buttons">
        <button className="primary" onClick={() => sidecar.send('approval.decide', { call_id: approval.id, allow: true })}>
          Allow once
        </button>
        <button onClick={() => sidecar.send('approval.decide', { call_id: approval.id, allow: false })}>Deny</button>
      </div>
    </div>
  );
}
