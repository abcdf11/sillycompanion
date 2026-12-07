import { useEffect, useRef, useState, type FormEvent } from 'react';
import { sidecar } from '../lib/sidecar';
import { useApp } from '../lib/store';
import type { Message, Settings, SettingsPatch, ToolStep } from '../protocol';
import { AgentApprovalToast, AgentPanel } from './AgentPanel';
import { AvatarPacksPanel } from './AvatarPacksPanel';
import { CharacterEditor } from './CharacterEditor';
import { ApprovalPanel, CompanionPanel } from './CompanionPanel';
import { LorebooksPanel } from './LorebooksPanel';
import { PromptManager } from './PromptManager';

type Tab = 'chat' | 'agent' | 'avatars' | 'lorebooks' | 'characters' | 'settings' | 'companion';
export function StudioWindow() {
  const state = useApp();
  const [tab, setTab] = useState<Tab>('chat');
  const [inspecting, setInspecting] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(false);
  const snapshot = state.snapshot;
  const character = snapshot?.characters.find(c => c.id === snapshot.active_character_id);
  const ready = state.connection === 'connected' && !!snapshot;
  return <div className="studio-shell">
    <aside className="sidebar">
      <div className="wordmark"><span className="brand-mark">✦</span> sillycompanion</div>
      <div className="workspace-label">YOUR COMPANION SPACE</div>
      <nav aria-label="Studio sections">{([['chat', '◌', 'Conversation'], ['companion', '✦', 'Desktop companion'], ['agent', '⚡', 'Agent & MCP'], ['avatars', '☺', 'Avatars'], ['characters', '◇', 'Characters'], ['lorebooks', '◈', 'Lorebooks'], ['settings', '⚙', 'Model & prompts']] as const).map(([key, icon, label]) => <button key={key} aria-label={label} className={tab === key ? 'selected' : ''} onClick={() => setTab(key)}><span aria-hidden="true">{icon}</span>{label}</button>)}</nav>
      <div className="sidebar-note"><span>Made for your desktop.</span><p>Private conversations.<br/>A little personality.</p></div>
      <div className="connection"><span className={`status-dot ${ready ? 'online' : ''}`}/><span>{ready ? 'Local sidecar connected' : state.connection === 'connecting' ? 'Starting sidecar…' : 'Sidecar disconnected'}</span>{!ready && <button type="button" onClick={() => sidecar.reconnect()} style={{ marginLeft: 'auto', padding: '4px 8px', fontSize: '10px' }}>Reconnect</button>}</div>
    </aside>
    <main className="studio-main">
      <header className="studio-header"><div><span className="eyebrow">{tab === 'chat' ? 'A LITTLE COMPANY' : 'MAKE YOURSELF AT HOME'}</span><h1>{tab === 'chat' ? 'Conversation' : tab === 'agent' ? 'Agent & MCP' : tab === 'avatars' ? 'Avatars' : tab === 'characters' ? 'Your characters' : tab === 'lorebooks' ? 'Lorebooks' : tab === 'companion' ? 'Desktop companion' : 'Model & prompts'}</h1></div><span className="local-badge">◈ Local-first</span></header>
      {state.error && <div className="error-banner" role="alert"><span>{state.error}</span><button aria-label="Dismiss error" onClick={() => state.setError(null)}>×</button></div>}
      {!snapshot ? <div className="empty-state"><span className="empty-star">✦</span><h2>Getting your companion ready</h2><p>The desktop app starts its own local AI service.</p><p className="muted">{state.info?.error ?? 'Your chats and characters stay in your app data folder.'}</p></div> : <>
        {tab === 'chat' && <>
          <div className="chat-heading"><div className="companion-identity"><img src={character ? sidecar.avatarUrl(character.id) : '/rig/tray_icon.png'} alt=""/><div><strong>{character?.name ?? 'Choose a character'}</strong><span>{state.generating.includes(snapshot.active_chat?.id ?? '') ? 'Writing a reply…' : snapshot.active_chat?.title || 'Here with you'}</span></div></div><div className="toolbar"><button disabled={!ready || !character} onClick={() => { const next = !historyOpen; setHistoryOpen(next); if (next && character) sidecar.send('chat.list', { character_id: character.id }); }}>◷ History ({snapshot.chats.length})</button><button disabled={!ready || !snapshot.active_chat} onClick={() => { state.clearPrompt(); setInspecting(true); sidecar.send('prompt.inspect', { chat_id: snapshot.active_chat!.id }); }}>Inspect prompt</button><button disabled={!ready || !character || state.generating.length > 0} onClick={() => character && sidecar.send('chat.new', { character_id: character.id })}>＋ New chat</button></div></div>
          <div className="chat-workspace">
            <div className="chat-main-col"><ChatPane ready={ready}/></div>
            {historyOpen && <ChatHistoryDrawer ready={ready} onClose={() => setHistoryOpen(false)}/>}
          </div>
        </>}
        {tab === 'agent' && <AgentPanel ready={ready}/>}
        {tab === 'avatars' && <AvatarPacksPanel ready={ready}/>}
        {tab === 'lorebooks' && <LorebooksPanel ready={ready}/>}
        {tab === 'characters' && <Characters ready={ready}/>}
        {tab === 'settings' && <SettingsForm key={JSON.stringify(snapshot.settings)} settings={snapshot.settings} ready={ready}/>}
        {tab === 'companion' && <CompanionPanel ready={ready}/>}
      </>}
    </main>
    <ApprovalPanel/>
    <AgentApprovalToast/>
    <CharacterEditor ready={ready}/>
    {inspecting && <PromptInspectorModal onClose={() => setInspecting(false)}/>}
  </div>;
}

function ChatHistoryDrawer({ ready, onClose }: { ready: boolean; onClose: () => void }) {
  const snapshot = useApp(s => s.snapshot);
  const generating = useApp(s => s.generating);
  const fileRef = useRef<HTMLInputElement>(null);
  const cid = snapshot?.active_character_id;
  const activeId = snapshot?.active_chat?.id;
  const chats = snapshot?.chats ?? [];

  async function importJsonl(file: File) {
    if (!cid) return;
    const bytes = new Uint8Array(await file.arrayBuffer());
    let binary = '';
    for (let i = 0; i < bytes.length; i += 8192) binary += String.fromCharCode(...bytes.subarray(i, i + 8192));
    sidecar.send('chat.import_jsonl', { character_id: cid, filename: file.name, data_base64: btoa(binary) });
  }

  return (
    <aside className="history-drawer" aria-label="Chat history">
      <div className="subcard-head">
        <strong>Chat history &amp; branches</strong>
        <div className="toolbar">
          <button disabled={!ready || !cid} onClick={() => fileRef.current?.click()}>Import JSONL</button>
          <button onClick={onClose} aria-label="Close history">×</button>
          <input ref={fileRef} type="file" accept=".jsonl,.txt" hidden onChange={e => { const f = e.target.files?.[0]; if (f) void importJsonl(f).catch(err => useApp.getState().setError(String(err))); e.currentTarget.value = ''; }}/>
        </div>
      </div>
      <div className="history-list">
        {chats.map(c => (
          <div key={c.id} className={`history-item ${c.id === activeId ? 'selected' : ''}`}>
            <button type="button" className="history-open" disabled={!ready || generating.length > 0} onClick={() => sidecar.send('chat.open', { chat_id: c.id })}>
              <strong>{c.title}</strong>
              <span className="muted">{c.parent_chat_id ? '⑂ Branch · ' : ''}{c.message_count} msgs</span>
              {c.preview && <small>{c.preview}</small>}
            </button>
            <div className="toolbar">
              <button type="button" disabled={!ready} onClick={() => sidecar.send('chat.export_jsonl', { chat_id: c.id })}>JSONL ↓</button>
              <button type="button" disabled={!ready || generating.includes(c.id)} onClick={() => sidecar.send('chat.delete_chat', { chat_id: c.id })}>Delete</button>
            </div>
          </div>
        ))}
      </div>
    </aside>
  );
}

function PromptInspectorModal({ onClose }: { onClose: () => void }) {
  const prompt = useApp(s => s.prompt);
  const budget = prompt?.budget as Record<string, number> | undefined;
  const lorebook = prompt?.lorebook as { tokens_used?: number; budget_tokens?: number; budget_overflowed?: boolean; activated?: Array<Record<string, unknown>>; rejected?: Array<Record<string, unknown>> } | undefined;
  return (
    <div className="modal-backdrop" onClick={onClose}>
      <section className="inspector" role="dialog" aria-modal="true" aria-label="Prompt inspector" onClick={event => event.stopPropagation()}>
        <div className="modal-title"><div><span className="eyebrow">TRANSPARENT BY DESIGN</span><h2>Prompt inspector</h2></div><button autoFocus aria-label="Close prompt inspector" onClick={onClose}>×</button></div>
        <p className="muted">Last LiteLLM request before provider translation. Credentials are omitted. Token counts below are estimates.</p>
        {prompt ? <>
          <div className="inspector-summary">
            <span>{prompt.model ?? 'No request yet'}</span>
            <span>~{prompt.token_estimate.toLocaleString()} prompt tokens (estimate)</span>
            {prompt.usage && <span>Measured: {prompt.usage.prompt_tokens.toLocaleString()} in / {prompt.usage.completion_tokens.toLocaleString()} out</span>}
            {prompt.tools && prompt.tools.length > 0 && <span>Tools offered: {prompt.tools.length}</span>}
            {prompt.tool_note && <span className="warning">{prompt.tool_note}</span>}
          </div>
          {budget && budget.context_limit !== undefined && (
            <p className="muted">
              Budget: {budget.context_limit ? `${budget.total_estimate ?? prompt.token_estimate} / ${budget.available_budget} prompt tokens (${budget.pruned_messages ?? 0} older turns pruned)` : 'Unlimited'} · fixed {budget.fixed_tokens ?? 0} · history {budget.history_tokens ?? 0}
            </p>
          )}
          <pre>{prompt.request ? JSON.stringify(prompt.request, null, 2) : 'Send a message to capture the first prompt.'}</pre>
          <details><summary>Prompt block attribution</summary><pre>{JSON.stringify(prompt.messages, null, 2)}</pre></details>
          {lorebook && (
            <details>
              <summary>Lorebook trace ({lorebook.activated?.length ?? 0} activated, {lorebook.rejected?.length ?? 0} skipped · {lorebook.tokens_used ?? 0}/{lorebook.budget_tokens ?? 0} tokens)</summary>
              <pre>{JSON.stringify(lorebook, null, 2)}</pre>
            </details>
          )}
        </> : <p>Loading the last request…</p>}
      </section>
    </div>
  );
}

function ChatPane({ ready }: { ready: boolean }) {
  const state = useApp();
  const [text, setText] = useState('');
  const bottom = useRef<HTMLDivElement>(null);
  const chat = state.snapshot?.active_chat;
  const companion = state.snapshot?.companion;
  const settings = state.snapshot?.settings;
  const busy = !!chat && state.generating.includes(chat.id);
  useEffect(() => { bottom.current?.scrollIntoView({ block: 'end' }); }, [chat?.messages, chat?.id]);
  function send(event: FormEvent) { event.preventDefault(); if (text.trim() && ready && !busy && sidecar.send('chat.send', { chat_id: chat?.id, text: text.trim() })) setText(''); }
  const voiceStatus = companion?.mic ? (companion.subtitle || 'Listening… click Stop to send') : companion?.subtitle === 'Transcribing…' ? 'Transcribing…' : companion?.speaking ? 'Speaking…' : (companion?.mic === false && companion?.status && companion.status !== 'Ready. Screen and microphone are off.') ? companion.status : null;
  return <><section className="messages" aria-label="Conversation messages">
    <div className="conversation-start"><span/>A new little moment<span/></div>
    {chat?.messages.map(message => <MessageRow key={message.id} message={message} disabled={!ready || busy}/>)}
    {!chat?.messages.length && <div className="empty-state"><h2>Say hello.</h2><p>Choose a character and start a conversation.</p></div>}<div ref={bottom}/>
  </section><div className="composer-wrap"><form className="composer" onSubmit={send}><label className="sr-only" htmlFor="chat-message">Message your companion</label><textarea id="chat-message" maxLength={20000} value={text} onChange={event => setText(event.target.value)} onKeyDown={event => { if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); event.currentTarget.form?.requestSubmit(); } }} placeholder="Tell me what's on your mind…" rows={2}/><div className="composer-bottom"><span>{voiceStatus ?? settings?.model ?? 'Choose a model'}</span><div className="toolbar"><button type="button" aria-pressed={!!settings?.voice_enabled} disabled={!ready} onClick={() => sidecar.send('settings.update', { patch: { voice_enabled: !settings?.voice_enabled } })}>{settings?.voice_enabled ? '♫ Voice' : '♪ Voice'}</button><button type="button" aria-pressed={!!companion?.mic} disabled={!ready} onClick={() => sidecar.send('companion.control', { action: companion?.live ? (companion.mic ? 'ptt_stop' : 'ptt_start') : (companion?.mic ? 'mic_stop' : 'mic_start') })}>{companion?.mic ? '● Stop' : '○ Mic'}</button>{busy ? <button type="button" onClick={() => chat && sidecar.send('chat.stop', { chat_id: chat.id })}>■ Stop</button> : <button className="primary" disabled={!ready || !chat || !text.trim()}>Send ↗</button>}</div></div></form><div className="composer-hint">Enter to send · Shift + Enter for a new line <span>Screen access is off</span></div></div></>;
}

function MessageRow({ message, disabled }: { message: Message; disabled: boolean }) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(message.text);
  const snapshot = useApp(s => s.snapshot);
  const name = message.role === 'user' ? snapshot?.settings.user_name : snapshot?.characters.find(c => c.id === snapshot.active_character_id)?.name;
  return <article className={`message ${message.role}`}><div className="message-avatar">{message.role === 'user' ? 'You' : '✦'}</div><div className="message-content"><div className="message-meta"><strong>{name ?? message.role}</strong><time>{new Date(message.created_at * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}</time>{message.emotion && <span className="emotion-label">{message.emotion.toLowerCase()}</span>}</div>
    {message.tool_steps?.length ? <ToolSteps steps={message.tool_steps}/> : null}
    {editing ? <form className="edit-message" onSubmit={event => { event.preventDefault(); if (sidecar.send('chat.edit', { chat_id: message.chat_id, message_id: message.id, text: draft })) setEditing(false); }}><textarea aria-label="Edit message" value={draft} onChange={event => setDraft(event.target.value)} maxLength={20000}/><button className="primary" disabled={disabled}>Save edit</button><button type="button" onClick={() => setEditing(false)}>Cancel</button></form> : <p className="message-text">{message.text || '…'}</p>}
    <div className="message-actions"><button disabled={disabled} onClick={() => { setDraft(message.text); setEditing(true); }}>Edit</button><button disabled={disabled} onClick={() => sidecar.send('chat.delete', { chat_id: message.chat_id, message_id: message.id })}>Delete</button><button disabled={disabled} onClick={() => sidecar.send('chat.branch', { chat_id: message.chat_id, message_id: message.id, swipe_index: message.swipe_id })}>⑂ Branch</button>{message.role === 'assistant' && <><button disabled={disabled} onClick={() => sidecar.send('chat.regenerate', { chat_id: message.chat_id, message_id: message.id })}>↻ Regenerate</button><div className="swipes"><button aria-label="Previous response draft" disabled={disabled || message.swipe_id <= 0} onClick={() => sidecar.send('chat.swipe', { chat_id: message.chat_id, message_id: message.id, index: message.swipe_id - 1 })}>‹</button><span>{message.swipe_id + 1}/{message.swipe_count}</span><button aria-label="Next response draft" disabled={disabled || message.swipe_id + 1 >= message.swipe_count} onClick={() => sidecar.send('chat.swipe', { chat_id: message.chat_id, message_id: message.id, index: message.swipe_id + 1 })}>›</button></div></>}</div>
  </div></article>;
}

function Characters({ ready }: { ready: boolean }) {
  const state = useApp();
  const input = useRef<HTMLInputElement>(null);
  return <section className="settings-content"><div className="section-heading"><div><h2>Someone to share your day with.</h2><p className="muted">Import SillyTavern V2 / V3 character cards. Your original fields travel with them.</p></div><button className="primary" disabled={!ready} onClick={() => input.current?.click()}>＋ Import card</button><input ref={input} type="file" accept=".png,.json" hidden onChange={event => { const file = event.target.files?.[0]; if (file) void sidecar.importCard(file).catch(error => state.setError(String(error))); event.currentTarget.value = ''; }}/></div>
    <div className="character-grid">{state.snapshot?.characters.map(character => <article className={`character-card ${state.snapshot?.active_character_id === character.id ? 'active' : ''}`} key={character.id}><img className="character-portrait" src={sidecar.avatarUrl(character.id)} alt={character.name}/><div className="character-info"><span className="eyebrow">{state.snapshot?.active_character_id === character.id ? 'YOUR ACTIVE COMPANION' : 'CHARACTER CARD'}</span><h3>{character.name}</h3><p className="muted">{character.creator ? `by ${character.creator}` : 'Local character'} · {character.tags.join(', ') || 'Ready to chat'}</p><div className="character-controls"><button disabled={!ready || state.generating.length > 0 || state.snapshot?.active_character_id === character.id} onClick={() => sidecar.send('character.select', { character_id: character.id })}>Choose companion</button><button disabled={!ready} onClick={() => sidecar.send('character.get', { character_id: character.id })}>Edit</button><button disabled={!ready} onClick={() => sidecar.send('character.export', { character_id: character.id, format: 'png' })}>PNG ↓</button><button disabled={!ready} onClick={() => sidecar.send('character.export', { character_id: character.id, format: 'json' })}>JSON ↓</button></div></div></article>)}</div>
  </section>;
}

function SettingsForm({ settings, ready }: { settings: Settings; ready: boolean }) {
  const [patch, setPatch] = useState<SettingsPatch>({});
  const [notice, setNotice] = useState('');
  const value = { ...settings, ...patch };
  function change<K extends keyof SettingsPatch>(key: K, next: SettingsPatch[K]) { setPatch(previous => ({ ...previous, [key]: next })); setNotice(''); }
  return <form className="settings-content" onSubmit={event => { event.preventDefault(); if (sidecar.send('settings.update', { patch })) setNotice('Saving settings…'); }}>
    <div className="section-heading"><div><h2>The mind behind the company.</h2><p className="muted">Connect a local model or your own cloud API. Providers receive the assembled chat prompt.</p></div><button className="primary" disabled={!ready || Object.keys(patch).length === 0}>Save changes</button></div>{notice && <p role="status">{notice}</p>}
    <fieldset><legend>Model connection</legend><label>Provider preset<select defaultValue="" onChange={event => { const presets: Record<string, [string, string]> = { local: ['openai/local-model', 'http://127.0.0.1:1234/v1'], ollama: ['ollama/llama3.1', 'http://127.0.0.1:11434'], openclaw: ['openai/openclaw/default', 'http://127.0.0.1:18800/v1'], openai: ['openai/', ''], anthropic: ['anthropic/', ''], openrouter: ['openrouter/', ''] }; const preset = presets[event.target.value]; if (preset) setPatch(p => ({ ...p, model: preset[0], api_base: preset[1] })); }}><option value="">Choose a starting point…</option><option value="local">LM Studio / llama.cpp (OpenAI-compatible)</option><option value="ollama">Ollama</option><option value="openclaw">OpenClaw Gateway (Agent Brain)</option><option value="openai">OpenAI</option><option value="anthropic">Anthropic</option><option value="openrouter">OpenRouter</option></select></label><div className="form-grid"><label>LiteLLM model ID<input required value={value.model} maxLength={250} onChange={event => change('model', event.target.value)} placeholder="provider/model"/><small>Enter the exact installed or provider model name.</small></label><label>API base URL<input value={value.api_base} onChange={event => change('api_base', event.target.value)} placeholder="Leave blank for the provider default"/></label><label>API key<input type="password" autoComplete="new-password" value={patch.api_key ?? ''} onChange={event => change('api_key', event.target.value)} placeholder={settings.api_key ? 'Key saved · enter to replace or clear' : 'Optional for a local model'}/><small>Stored in your local app database. Never included in state broadcasts.</small></label><label>Your name<input value={value.user_name} maxLength={100} onChange={event => change('user_name', event.target.value)}/></label></div></fieldset>
    <fieldset><legend>Sampling</legend><div className="form-grid sampling">{([['temperature', 'Temperature', 0, 2, 0.05], ['top_p', 'Top-p', 0, 1, 0.01], ['min_p', 'Min-p', 0, 1, 0.01], ['top_k', 'Top-k', 0, 1000, 1], ['repetition_penalty', 'Repetition penalty', 0.01, 2, 0.01], ['max_tokens', 'Max reply tokens', 1, 32768, 1], ['max_history_messages', 'History messages', 1, 500, 1]] as const).map(([key, label, min, max, step]) => <label key={key}>{label}<input type="number" required min={min} max={max} step={step} value={value[key]} onChange={event => change(key, Number(event.target.value))}/></label>)}</div><p className="muted">Sampler availability depends on the selected model backend.</p></fieldset>
    <fieldset><legend>Persona & prompts</legend><label>Your persona<textarea rows={3} maxLength={20000} value={value.persona_description} onChange={event => change('persona_description', event.target.value)}/></label><label>Main system prompt<textarea rows={4} maxLength={20000} value={value.main_prompt} onChange={event => change('main_prompt', event.target.value)}/></label><label>Post-history instructions<textarea rows={3} maxLength={20000} value={value.jailbreak_prompt} onChange={event => change('jailbreak_prompt', event.target.value)}/></label><label className="checkbox-label"><input type="checkbox" checked={value.prefer_character_prompt} onChange={event => change('prefer_character_prompt', event.target.checked)}/>Prefer character card system prompt</label><label className="checkbox-label"><input type="checkbox" checked={value.prefer_character_jailbreak} onChange={event => change('prefer_character_jailbreak', event.target.checked)}/>Prefer character post-history instructions</label><label className="checkbox-label"><input type="checkbox" checked={value.tag_instructions} onChange={event => change('tag_instructions', event.target.checked)}/>Request avatar emotion and action tags</label></fieldset>
    <PromptManager value={value} onChange={change}/>
  </form>;
}

const TOOL_STATUS: Record<ToolStep['status'], { icon: string; label: string }> = {
  running: { icon: '⋯', label: 'running (waiting for approval or result)' },
  done: { icon: '✓', label: 'done' },
  denied: { icon: '⊘', label: 'denied' },
  error: { icon: '!', label: 'failed' },
  stopped: { icon: '■', label: 'stopped' },
};

/** Tool calls the companion made while writing this reply. */
function ToolSteps({ steps }: { steps: ToolStep[] }) {
  return <ol className="tool-steps" aria-label="Tools used for this reply">{steps.map(step => {
    const status = TOOL_STATUS[step.status];
    return <li key={step.id} className={`tool-step ${step.status}`}>
      <span className="tool-icon" aria-label={status.label} title={status.label}>{status.icon}</span>
      <details><summary><code>{step.tool}</code> <span className="tool-status">{status.label}</span></summary>
        <pre>{step.arguments}</pre>{step.preview && <pre>{step.preview}</pre>}</details>
    </li>;
  })}</ol>;
}
