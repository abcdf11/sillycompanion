import { useEffect, useRef, useState, type FormEvent } from 'react';
import { t } from '../lib/i18n';
import { sidecar } from '../lib/sidecar';
import { useApp } from '../lib/store';
import { useSillyTavernTheme } from '../lib/themeRuntime';
import type { Message, MessageAttachment, Settings, SettingsPatch, ToolStep } from '../protocol';
import { AgentApprovalToast, AgentPanel } from './AgentPanel';
import { AvatarPacksPanel } from './AvatarPacksPanel';
import { CharacterEditor } from './CharacterEditor';
import { ChatMarkdown } from './ChatMarkdown';
import { ApprovalPanel, CompanionPanel } from './CompanionPanel';
import { GeminiLivePanel } from './GeminiLivePanel';
import { Icon, type IconName } from './Icons';
import { LiveModelsPanel } from './LiveModelsPanel';
import { LorebooksPanel } from './LorebooksPanel';
import { PromptManager } from './PromptManager';
import { SongCoverPanel } from './SongCoverPanel';
import { ThemePanel } from './ThemePanel';
import { TtsPanel } from './TtsPanel';
import { WorkbenchPanel } from './WorkbenchPanel';

type Tab = 'chat' | 'companion' | 'agent' | 'workbench' | 'avatars' | 'lorebooks' | 'characters' | 'appearance' | 'settings';
export function StudioWindow() {
  useSillyTavernTheme();
  const state = useApp();
  const [tab, setTab] = useState<Tab>('chat');
  const [inspecting, setInspecting] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(false);
  const snapshot = state.snapshot;
  const lang = snapshot?.settings.ui_language || 'en';
  const character = snapshot?.characters.find(c => c.id === snapshot.active_character_id);
  const ready = state.connection === 'connected' && !!snapshot;
  const navItems: ReadonlyArray<readonly [Tab, IconName, string]> = [
    ['chat', 'chat', t(lang, 'nav.chat')],
    ['companion', 'sparkles', t(lang, 'nav.companion')],
    ['agent', 'bot', t(lang, 'nav.agent')],
    ['workbench', 'wrench', t(lang, 'nav.workbench')],
    ['avatars', 'smile', t(lang, 'nav.avatars')],
    ['characters', 'users', t(lang, 'nav.characters')],
    ['lorebooks', 'book', t(lang, 'nav.lorebooks')],
    ['appearance', 'palette', t(lang, 'nav.appearance')],
    ['settings', 'sliders', t(lang, 'nav.settings')],
  ];
  const headerTitle =
    tab === 'chat' ? t(lang, 'nav.chat') :
    tab === 'companion' ? t(lang, 'nav.companion') :
    tab === 'agent' ? t(lang, 'nav.agent') :
    tab === 'workbench' ? t(lang, 'nav.workbench') :
    tab === 'avatars' ? t(lang, 'nav.avatars') :
    tab === 'characters' ? t(lang, 'nav.characters') :
    tab === 'lorebooks' ? t(lang, 'nav.lorebooks') :
    tab === 'appearance' ? t(lang, 'nav.appearance') :
    t(lang, 'nav.settings');
  return <div className="studio-shell">
    <aside className="sidebar">
      <div className="wordmark"><img className="brand-mark" src="/icon.png" alt=""/><span>SillyCompanion</span></div>
      <div className="workspace-label">{t(lang, 'workspace.label')}</div>
      <nav aria-label="Studio sections">{navItems.map(([key, icon, label]) => <button key={key} aria-label={label} aria-current={tab === key ? 'page' : undefined} className={tab === key ? 'selected' : ''} onClick={() => setTab(key)}><Icon name={icon}/>{label}</button>)}</nav>
      <div className="sidebar-note"><span>Made for your desktop.</span><p>Private conversations.<br/>A little personality.</p></div>
      <div className="connection"><span className={`status-dot ${ready ? 'online' : ''}`}/><span>{ready ? 'Local sidecar connected' : state.connection === 'connecting' ? 'Starting sidecar…' : 'Sidecar disconnected'}</span>{!ready && <button type="button" onClick={() => sidecar.reconnect()} style={{ marginLeft: 'auto', padding: '4px 8px', minHeight: 28, fontSize: '12px' }}>Reconnect</button>}</div>
    </aside>
    <main className="studio-main">
      <header className="studio-header"><div>{tab !== 'appearance' && <span className="eyebrow">{tab === 'chat' ? 'A LITTLE COMPANY' : 'MAKE YOURSELF AT HOME'}</span>}<h1>{headerTitle}</h1></div></header>
      {state.error && <div className="error-banner" role="alert"><span>{state.error}</span><button aria-label="Dismiss error" onClick={() => state.setError(null)}>×</button></div>}
      {!snapshot ? <div className="empty-state"><span className="empty-star">✦</span><h2>Getting your companion ready</h2><p>The desktop app starts its own local AI service.</p><p className="muted">{state.info?.error ?? 'Your chats and characters stay in your app data folder.'}</p></div> : <>
        {tab === 'chat' && <>
          <div className="chat-heading"><div className="companion-identity"><img key={character?.id ?? 'none'} src={character ? sidecar.avatarUrl(character.id) : '/icon.png'} alt=""/><div><strong>{character?.name ?? 'Choose a character'}</strong>{state.generating.includes(snapshot.active_chat?.id ?? '') ? <span className="typing-label" aria-live="polite">Writing a reply…</span> : <span>{snapshot.active_chat?.title || 'Here with you'}</span>}</div></div><div className="toolbar"><button disabled={!ready || !character} onClick={() => { const next = !historyOpen; setHistoryOpen(next); if (next && character) sidecar.send('chat.list', { character_id: character.id }); }}><Icon name="history" size="sm"/>{t(lang, 'chat.history')} ({snapshot.chats.length})</button><button disabled={!ready || !snapshot.active_chat} onClick={() => { state.clearPrompt(); setInspecting(true); sidecar.send('prompt.inspect', { chat_id: snapshot.active_chat!.id }); }}>{t(lang, 'chat.inspect')}</button><button disabled={!ready || !character || state.generating.length > 0} onClick={() => character && sidecar.send('chat.new', { character_id: character.id })}><Icon name="plus" size="sm"/>{t(lang, 'chat.new')}</button></div></div>
          <div className="chat-workspace">
            <div id="sheld" className="chat-main-col"><ChatPane ready={ready}/></div>
            {historyOpen && <ChatHistoryDrawer ready={ready} onClose={() => setHistoryOpen(false)}/>}
          </div>
        </>}
        {tab === 'agent' && <AgentPanel ready={ready}/>}
        {tab === 'workbench' && <WorkbenchPanel ready={ready} onOpenChat={() => setTab('chat')}/>}
        {tab === 'avatars' && <AvatarPacksPanel ready={ready}/>}
        {tab === 'lorebooks' && <LorebooksPanel ready={ready}/>}
        {tab === 'appearance' && <ThemePanel settings={snapshot.settings} ready={ready}/>}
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
  const [historyQuery, setHistoryQuery] = useState('');
  const fileRef = useRef<HTMLInputElement>(null);
  const cid = snapshot?.active_character_id;
  const activeId = snapshot?.active_chat?.id;
  const chats = (snapshot?.chats ?? []).filter(c => {
    const q = historyQuery.trim().toLowerCase();
    return !q || c.title.toLowerCase().includes(q) || c.preview.toLowerCase().includes(q);
  });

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
      <input
        aria-label="Filter saved chats"
        value={historyQuery}
        onChange={e => setHistoryQuery(e.target.value)}
        placeholder="Search saved chats…"
      />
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
  const budget = prompt?.budget as Record<string, unknown> | undefined;
  const lorebook = prompt?.lorebook as { tokens_used?: number; budget_tokens?: number; budget_overflowed?: boolean; activated?: Array<Record<string, unknown>>; rejected?: Array<Record<string, unknown>> } | undefined;
  const memHits = prompt?.memory ?? [];
  const dbHits = prompt?.databank ?? [];
  return (
    <div className="modal-backdrop" onClick={onClose}>
      <section className="inspector" role="dialog" aria-modal="true" aria-label="Prompt inspector" onClick={event => event.stopPropagation()}>
        <div className="modal-title"><div><span className="eyebrow">TRANSPARENT BY DESIGN</span><h2>Prompt inspector</h2></div><button autoFocus aria-label="Close prompt inspector" onClick={onClose}>×</button></div>
        <p className="muted">Last request before provider translation. Credentials are omitted.</p>
        {prompt ? <>
          <div className="inspector-summary">
            <span>{prompt.model ?? 'No request yet'}</span>
            <span>{prompt.token_estimate.toLocaleString()} prompt tokens ({String(budget?.tokenizer ?? 'estimate')})</span>
            {prompt.usage && <span>Measured: {prompt.usage.prompt_tokens.toLocaleString()} in / {prompt.usage.completion_tokens.toLocaleString()} out</span>}
            {prompt.tools && prompt.tools.length > 0 && <span>Tools offered: {prompt.tools.length}</span>}
            {prompt.tool_note && <span className="warning">{prompt.tool_note}</span>}
          </div>
          {budget && budget.context_limit !== undefined && (
            <p className="muted">
              Budget: {budget.context_limit ? `${String(budget.total_estimate ?? prompt.token_estimate)} / ${String(budget.available_budget ?? 0)} prompt tokens (${String(budget.pruned_messages ?? 0)} older turns pruned)` : 'Unlimited'} · fixed {String(budget.fixed_tokens ?? 0)} · history {String(budget.history_tokens ?? 0)}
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
          {memHits.length > 0 && (
            <details>
              <summary>Recalled episodic memories ({memHits.length})</summary>
              <pre>{JSON.stringify(memHits, null, 2)}</pre>
            </details>
          )}
          {dbHits.length > 0 && (
            <details>
              <summary>Data Bank RAG chunks ({dbHits.length})</summary>
              <pre>{JSON.stringify(dbHits, null, 2)}</pre>
            </details>
          )}
        </> : <p>Loading the last request…</p>}
      </section>
    </div>
  );
}

const SLASH_COMMANDS: ReadonlyArray<{ cmd: string; insert: string; desc: string }> = [
  { cmd: '/summarize', insert: '/summarize', desc: 'Summarize earlier turns into rolling context' },
  { cmd: '/clear', insert: '/clear', desc: 'Start a fresh chat (keeps previous history)' },
  { cmd: '/agent', insert: '/agent ', desc: 'Delegate a computer task to OpenClaw' },
  { cmd: '/task', insert: '/task ', desc: 'Alias for /agent' },
  { cmd: '/emote', insert: '/emote HAPPY', desc: 'Trigger avatar expression tag' },
  { cmd: '/action', insert: '/action WAVE', desc: 'Trigger avatar motion (WAVE, NOD, JUMP, PAT, POKE)' },
  { cmd: '/walk', insert: '/walk', desc: 'Turn desktop pet roaming on' },
  { cmd: '/roll', insert: '/roll 1d20', desc: 'Roll dice (e.g. 2d6+3)' },
  { cmd: '/check-screen', insert: '/check-screen ', desc: 'One-shot screen check' },
  { cmd: '/imagine', insert: '/imagine ', desc: 'Generate an image' },
  { cmd: '/sd', insert: '/sd scene', desc: 'SillyTavern scene/custom image generation (/sd scene, /sd you, /sd bg, /sd <prompt>)' },
  { cmd: '/translate', insert: '/translate ', desc: 'Translate text' },
  { cmd: '/setvar', insert: '/setvar key=name value', desc: 'Set a local chat variable' },
  { cmd: '/getvar', insert: '/getvar name', desc: 'Read a local chat variable' },
  { cmd: '/addvar', insert: '/addvar key=name delta', desc: 'Add to a variable' },
  { cmd: '/flushvar', insert: '/flushvar name', desc: 'Delete a chat variable' },
  { cmd: '/echo', insert: '/echo ', desc: 'Echo STscript pipeline output' },
  { cmd: '/send', insert: '/send ', desc: 'Send text as message' },
];

function ChatPane({ ready }: { ready: boolean }) {
  const state = useApp();
  const [text, setText] = useState('');
  const [chatQuery, setChatQuery] = useState('');
  const [slashDismissed, setSlashDismissed] = useState(false);
  const [slashIndex, setSlashIndex] = useState(0);
  const [summaryOpen, setSummaryOpen] = useState(false);
  const [summaryDraft, setSummaryDraft] = useState('');
  const [pendingAttachments, setPendingAttachments] = useState<MessageAttachment[]>([]);
  const [uploadingImage, setUploadingImage] = useState(false);
  const bottom = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const attachRef = useRef<HTMLInputElement>(null);
  const chat = state.snapshot?.active_chat;
  const companion = state.snapshot?.companion;
  const settings = state.snapshot?.settings;
  const lang = settings?.ui_language || 'en';
  const wb = state.snapshot?.workbench;
  const activeGroup = wb?.groups.find(g => g.chat_id === chat?.id);
  const quickReplies = (wb?.quick_replies ?? []).filter(q => q.enabled);
  const busy = !!chat && state.generating.includes(chat.id);
  const lastAssistant = chat?.messages.filter(m => m.role === 'assistant').at(-1);
  const lastMessage = chat?.messages.at(-1);
  const streamingId = busy && lastMessage?.role === 'assistant' ? lastMessage.id : null;
  const awaitingFirstToken = busy && lastMessage?.role !== 'assistant';
  const character = state.snapshot?.characters.find(c => c.id === state.snapshot?.active_character_id);

  useEffect(() => {
    setSummaryDraft(chat?.summary || '');
  }, [chat?.id, chat?.summary]);

  useEffect(() => {
    if (!chatQuery.trim()) bottom.current?.scrollIntoView({ block: 'end' });
  }, [chat?.messages, chat?.id, chatQuery]);

  useEffect(() => {
    if (!chat || !ready || busy || !lastAssistant || lastAssistant.swipe_count <= 1) return;
    function onKey(e: KeyboardEvent) {
      if (e.altKey || e.ctrlKey || e.metaKey) return;
      const target = e.target as HTMLElement | null;
      const tag = target?.tagName;
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || target?.isContentEditable) return;
      if (e.key === 'ArrowLeft' && lastAssistant!.swipe_id > 0) {
        e.preventDefault();
        sidecar.send('chat.swipe', { chat_id: chat!.id, message_id: lastAssistant!.id, index: lastAssistant!.swipe_id - 1 });
      } else if (e.key === 'ArrowRight' && lastAssistant!.swipe_id + 1 < lastAssistant!.swipe_count) {
        e.preventDefault();
        sidecar.send('chat.swipe', { chat_id: chat!.id, message_id: lastAssistant!.id, index: lastAssistant!.swipe_id + 1 });
      }
    }
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [chat?.id, ready, busy, lastAssistant?.id, lastAssistant?.swipe_id, lastAssistant?.swipe_count]);

  const slashToken = text.startsWith('/') && !text.includes('\n') && !text.includes(' ') ? text.toLowerCase() : '';
  const slashMatches = !slashDismissed && slashToken
    ? SLASH_COMMANDS.filter(item => item.cmd.startsWith(slashToken)).slice(0, 8)
    : [];

  function acceptSlash(insert: string) {
    setText(insert);
    setSlashDismissed(true);
    setSlashIndex(0);
    inputRef.current?.focus();
  }

  async function uploadImageFiles(files: Iterable<File>) {
    const picked = Array.from(files).filter(f => f.type.startsWith('image/') || /\.(png|jpe?g|webp|gif)$/i.test(f.name));
    if (picked.length === 0) return;
    setUploadingImage(true);
    try {
      const uploaded: MessageAttachment[] = [];
      for (const file of picked.slice(0, 6 - pendingAttachments.length)) {
        uploaded.push(await sidecar.uploadAttachment(file));
      }
      if (uploaded.length) setPendingAttachments(prev => [...prev, ...uploaded].slice(0, 6));
    } catch (error) {
      state.setError(String(error));
    } finally {
      setUploadingImage(false);
    }
  }

  function send(event: FormEvent) {
    event.preventDefault();
    if ((!text.trim() && pendingAttachments.length === 0) || !ready || busy) return;
    const payload = pendingAttachments.length
      ? { chat_id: chat?.id, text: text.trim(), attachments: pendingAttachments }
      : { chat_id: chat?.id, text: text.trim() };
    if (sidecar.send('chat.send', payload)) {
      setText('');
      setPendingAttachments([]);
      setSlashDismissed(false);
    }
  }

  const trimmedQuery = chatQuery.trim().toLowerCase();
  const visibleMessages = (chat?.messages ?? []).filter(m => !trimmedQuery || m.text.toLowerCase().includes(trimmedQuery));
  const voiceStatus = companion?.mic ? (companion.subtitle || 'Listening… click Stop to send') : companion?.subtitle === 'Transcribing…' ? 'Transcribing…' : companion?.speaking ? 'Speaking…' : (companion?.mic === false && companion?.status && companion.status !== 'Ready. Screen and microphone are off.') ? companion.status : null;

  return <><div className="chat-utility-bar">
    <input
      aria-label="Search messages in chat"
      value={chatQuery}
      onChange={e => setChatQuery(e.target.value)}
      placeholder="Search messages in this chat…"
    />
    <button type="button" disabled={!ready || !chat || busy} onClick={() => chat && sidecar.send('chat.summarize', { chat_id: chat.id })}>
      Summarize now
    </button>
    <button type="button" onClick={() => setSummaryOpen(v => !v)}>
      {summaryOpen ? 'Hide summary' : chat?.summary ? 'Summary ●' : 'Summary'}
    </button>
  </div>
  {summaryOpen && chat && (
    <div className="summary-bar">
      <div className="subcard-head">
        <strong>Rolling conversation summary {chat.summary_through_ordinal ? `(through turn #${chat.summary_through_ordinal})` : ''}</strong>
        <div className="toolbar">
          <button type="button" disabled={!ready} onClick={() => sidecar.send('chat.set_summary', { chat_id: chat.id, summary: summaryDraft })}>Save summary</button>
          {chat.summary && <button type="button" disabled={!ready} onClick={() => { setSummaryDraft(''); sidecar.send('chat.set_summary', { chat_id: chat.id, summary: '' }); }}>Clear</button>}
        </div>
      </div>
      <textarea rows={3} value={summaryDraft} onChange={e => setSummaryDraft(e.target.value)} placeholder="Rolling summary appears here when auto-summarize runs or you click Summarize now."/>
    </div>
  )}
  <section id="chat" className="messages" aria-label="Conversation messages">
    <div className="conversation-start"><span/>A new little moment<span/></div>
    {visibleMessages.map(message => <MessageRow key={message.id} message={message} disabled={!ready || busy} streaming={message.id === streamingId}/>)}
    {awaitingFirstToken && !trimmedQuery && <article className="message mes assistant is-streaming" aria-live="polite"><div className="message-avatar mesAvatarWrapper">{character ? <img src={sidecar.avatarUrl(character.id)} alt=""/> : <Icon name="sparkles" size="sm"/>}</div><div className="message-content mes_block"><div className="md-body mes_text"><span className="typing-dots" aria-label={`${character?.name ?? 'Companion'} is typing`}><i/><i/><i/></span></div></div></article>}
    {!chat?.messages.length && <div className="empty-state"><h2>{t(lang, 'chat.hello')}</h2><p>{t(lang, 'chat.choose_char')}</p></div>}
    {chat?.messages.length && !visibleMessages.length ? <p className="muted" style={{ textAlign: 'center', marginTop: 24 }}>No messages matching "{chatQuery}".</p> : null}
    <div ref={bottom}/>
  </section><div className="composer-wrap">
    {activeGroup && (
      <div className="toolbar" style={{ marginBottom: 6 }}>
        <span className="muted">Group ({activeGroup.name}):</span>
        <button type="button" disabled={!ready || busy} onClick={() => sidecar.send('group.trigger', { group_id: activeGroup.id })}>Auto turn</button>
        {activeGroup.member_ids.map(mid => {
          const ch = state.snapshot?.characters.find(c => c.id === mid);
          return (
            <button key={mid} type="button" disabled={!ready || busy} onClick={() => sidecar.send('group.trigger', { group_id: activeGroup.id, character_id: mid })}>
              {ch?.name || mid}
            </button>
          );
        })}
      </div>
    )}
    {quickReplies.length > 0 && (
      <div className="toolbar" style={{ marginBottom: 6 }}>
        {quickReplies.map(qr => (
          <button key={qr.id} type="button" disabled={!ready || !chat || busy} onClick={() => chat && sidecar.send('chat.send', { chat_id: chat.id, text: qr.command })}>
            {qr.icon ? `${qr.icon} ` : ''}{qr.label}
          </button>
        ))}
      </div>
    )}
    {slashMatches.length > 0 && (
      <div className="slash-menu" role="listbox" aria-label="Slash command suggestions">
        {slashMatches.map((item, idx) => (
          <button
            key={item.cmd}
            type="button"
            className={idx === slashIndex ? 'selected' : ''}
            onClick={() => acceptSlash(item.insert)}
          >
            <code>{item.cmd}</code>
            <span>{item.desc}</span>
          </button>
        ))}
      </div>
    )}
    <form
      id="send_form"
      className="composer"
      onSubmit={send}
      onDragOver={event => {
        if (event.dataTransfer.types.includes('Files')) event.preventDefault();
      }}
      onDrop={event => {
        if (event.dataTransfer.files?.length) {
          event.preventDefault();
          void uploadImageFiles(event.dataTransfer.files);
        }
      }}
    >
      <input
        ref={attachRef}
        type="file"
        accept="image/png,image/jpeg,image/webp,image/gif"
        multiple
        hidden
        onChange={event => {
          const files = event.target.files;
          if (files?.length) void uploadImageFiles(files);
          event.currentTarget.value = '';
        }}
      />
      {pendingAttachments.length > 0 && (
        <div className="composer-attachments">
          {pendingAttachments.map(att => (
            <div className="attachment-chip" key={att.filename}>
              <img src={sidecar.attachmentUrl(att.filename)} alt={att.filename}/>
              <span>{att.width && att.height ? `${att.width}×${att.height}` : att.filename}</span>
              <button
                type="button"
                aria-label={`Remove ${att.filename}`}
                onClick={() => setPendingAttachments(prev => prev.filter(x => x.filename !== att.filename))}
              >
                ×
              </button>
            </div>
          ))}
        </div>
      )}
      <label className="sr-only" htmlFor="send_textarea">Message your companion</label>
      <textarea
        ref={inputRef}
        id="send_textarea"
        maxLength={20000}
        value={text}
        onChange={event => { setText(event.target.value); setSlashDismissed(false); setSlashIndex(0); }}
        onPaste={event => {
          const items = Array.from(event.clipboardData?.items ?? []);
          const files = items.filter(it => it.type.startsWith('image/')).map(it => it.getAsFile()).filter((f): f is File => f !== null);
          if (files.length) {
            event.preventDefault();
            void uploadImageFiles(files);
          }
        }}
        onKeyDown={event => {
          if (slashMatches.length > 0) {
            if (event.key === 'ArrowDown') { event.preventDefault(); setSlashIndex(i => (i + 1) % slashMatches.length); return; }
            if (event.key === 'ArrowUp') { event.preventDefault(); setSlashIndex(i => (i - 1 + slashMatches.length) % slashMatches.length); return; }
            if (event.key === 'Tab') { event.preventDefault(); acceptSlash((slashMatches[slashIndex] ?? slashMatches[0]).insert); return; }
            if (event.key === 'Escape') { event.preventDefault(); setSlashDismissed(true); return; }
          }
          if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); event.currentTarget.form?.requestSubmit(); }
        }}
        placeholder={t(lang, 'chat.placeholder')}
        rows={2}
      />
      <div className="composer-bottom">
        <button
          type="button"
          className="composer-add"
          disabled={!ready || uploadingImage || pendingAttachments.length >= 6}
          aria-label="Attach image"
          title="Attach image for Vision (or paste/drop image)"
          onClick={() => attachRef.current?.click()}
        >
          {uploadingImage ? '…' : <Icon name="plus" size="sm"/>}
        </button>
        <span>{voiceStatus ?? `${settings?.backend ?? 'litellm'} · ${settings?.model ?? 'Choose a model'}`}</span>
        <div className="toolbar">
          <button type="button" aria-pressed={!!settings?.voice_enabled} disabled={!ready} onClick={() => sidecar.send('settings.update', { patch: { voice_enabled: !settings?.voice_enabled } })}><Icon name={settings?.voice_enabled ? 'volume' : 'volume-off'} size="sm"/>Voice</button>
          <button type="button" aria-pressed={!!companion?.mic} disabled={!ready} onClick={() => sidecar.send('companion.control', { action: companion?.live ? (companion.mic ? 'ptt_stop' : 'ptt_start') : (companion?.mic ? 'mic_stop' : 'mic_start'), chat_id: chat?.id })}><Icon name={companion?.mic ? 'stop' : 'mic'} size="sm"/>{companion?.mic ? 'Stop' : 'Mic'}</button>
          {busy ? <button type="button" onClick={() => chat && sidecar.send('chat.stop', { chat_id: chat.id })}><Icon name="stop" size="sm"/>{t(lang, 'chat.stop')}</button> : <button className="primary" disabled={!ready || !chat || (!text.trim() && pendingAttachments.length === 0)}>{t(lang, 'chat.send')}<Icon name="send" size="sm"/></button>}
        </div>
      </div>
    </form><div className="composer-hint">Enter to send · Paste/drop images for Vision · Type / for /sd &amp; commands · ←/→ swipe latest reply <span>Screen access is off</span></div></div></>;
}

function MessageRow({ message, disabled, streaming = false }: { message: Message; disabled: boolean; streaming?: boolean }) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(message.text);
  const [lightboxUrl, setLightboxUrl] = useState<string | null>(null);
  const snapshot = useApp(s => s.snapshot);
  const translated = useApp(s => s.translations[message.id]);
  const lang = snapshot?.settings.ui_language || 'en';
  const name = message.role === 'user'
    ? snapshot?.settings.user_name
    : (message.speaker_name || snapshot?.characters.find(c => c.id === (message.speaker_id || snapshot.active_character_id))?.name);
  const attachments = message.attachments ?? [];
  const imgMatch = message.text.match(/\/generated\/(img_[a-f0-9]+\.(?:png|jpg|jpeg|webp))/i);
  const showLegacyGenerated = imgMatch && !attachments.some(a => a.filename === imgMatch[1]);
  const speakerId = message.role === 'assistant' ? (message.speaker_id || snapshot?.active_character_id || '') : '';
  return <article
    className={`message mes ${message.role}${streaming ? ' is-streaming' : ''}`}
    aria-busy={streaming || undefined}
    data-is-user={message.role === 'user' ? 'true' : 'false'}
    {...({ is_user: message.role === 'user' ? 'true' : 'false' } as Record<string, string>)}
  ><div className="message-avatar mesAvatarWrapper">{message.role === 'user' ? <div className="avatar">You</div> : speakerId ? <img className="avatar" src={sidecar.avatarUrl(speakerId)} alt=""/> : <div className="avatar"><Icon name="sparkles" size="sm"/></div>}</div><div className="message-content mes_block"><div className="message-meta ch_name"><strong className="name_text">{name ?? message.role}</strong><time>{new Date(message.created_at * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}</time>{message.emotion && <span className="emotion-label">{message.emotion.toLowerCase()}</span>}</div>
    {message.tool_steps?.length ? <ToolSteps steps={message.tool_steps}/> : null}
    {editing ? <form className="edit-message" onSubmit={event => { event.preventDefault(); if (sidecar.send('chat.edit', { chat_id: message.chat_id, message_id: message.id, text: draft })) setEditing(false); }}><textarea aria-label="Edit message" value={draft} onChange={event => setDraft(event.target.value)} maxLength={20000}/><button className="primary" disabled={disabled}>Save edit</button><button type="button" onClick={() => setEditing(false)}>Cancel</button></form> : <>
      {(message.text || streaming) && (streaming && !message.text ? <div className="md-body mes_text"><span className="typing-dots" aria-label="Typing"><i/><i/><i/></span></div> : <ChatMarkdown text={message.text || '…'}/>)}
      {attachments.length > 0 && (
        <div className="message-attachments">
          {attachments.map(att => {
            const url = att.kind === 'generated' ? sidecar.generatedUrl(att.filename) : sidecar.attachmentUrl(att.filename);
            return (
              <div className="message-attachment-card" key={att.filename}>
                <img src={url} alt={att.caption || att.prompt || 'Chat attachment'} className="message-image" onClick={() => setLightboxUrl(url)}/>
                {att.caption && <small>Vision caption: {att.caption}</small>}
              </div>
            );
          })}
        </div>
      )}
      {showLegacyGenerated && <img src={sidecar.generatedUrl(imgMatch![1])} alt="Generated visual" className="message-image" onClick={() => setLightboxUrl(sidecar.generatedUrl(imgMatch![1]))}/>}
      {translated && <p className="muted translation"><strong>[{translated.target_lang}]</strong> {translated.text}</p>}
    </>}
    {lightboxUrl && (
      <div className="modal-backdrop" onClick={() => setLightboxUrl(null)}>
        <img src={lightboxUrl} alt="Full size view" className="image-lightbox" onClick={e => e.stopPropagation()}/>
      </div>
    )}
    <div className="message-actions"><button disabled={disabled} onClick={() => { setDraft(message.text); setEditing(true); }}>Edit</button><button disabled={disabled} onClick={() => sidecar.send('chat.delete', { chat_id: message.chat_id, message_id: message.id })}>Delete</button><button disabled={disabled} onClick={() => sidecar.send('chat.branch', { chat_id: message.chat_id, message_id: message.id, swipe_index: message.swipe_id })}>Branch</button>{message.text.trim() && <button disabled={disabled} onClick={() => sidecar.send('translate.run', { text: message.text, target_lang: snapshot?.settings.translate_target_lang || 'en', message_id: message.id })}>{t(lang, 'chat.translate')}</button>}{message.role === 'assistant' && <><button disabled={disabled} onClick={() => sidecar.send('chat.regenerate', { chat_id: message.chat_id, message_id: message.id })}>Regenerate</button><div className="swipes"><button aria-label="Previous response draft" disabled={disabled || message.swipe_id <= 0} onClick={() => sidecar.send('chat.swipe', { chat_id: message.chat_id, message_id: message.id, index: message.swipe_id - 1 })}>‹</button><span>{message.swipe_id + 1}/{message.swipe_count}</span><button aria-label="Next response draft" disabled={disabled || message.swipe_id + 1 >= message.swipe_count} onClick={() => sidecar.send('chat.swipe', { chat_id: message.chat_id, message_id: message.id, index: message.swipe_id + 1 })}>›</button></div></>}</div>
  </div></article>;
}

function Characters({ ready }: { ready: boolean }) {
  const state = useApp();
  const [charQuery, setCharQuery] = useState('');
  const input = useRef<HTMLInputElement>(null);
  const q = charQuery.trim().toLowerCase();
  const filteredChars = (state.snapshot?.characters ?? []).filter(c =>
    !q || c.name.toLowerCase().includes(q) || c.creator.toLowerCase().includes(q) || c.tags.some(tTag => tTag.toLowerCase().includes(q)),
  );
  return <section className="settings-content"><div className="section-heading"><div><h2>Someone to share your day with.</h2><p className="muted">Import SillyTavern V2 / V3 character cards. Your original fields travel with them.</p></div><button className="primary" disabled={!ready} onClick={() => input.current?.click()}>＋ Import card</button><input ref={input} type="file" accept=".png,.json" hidden onChange={event => { const file = event.target.files?.[0]; if (file) void sidecar.importCard(file).catch(error => state.setError(String(error))); event.currentTarget.value = ''; }}/></div>
    <div style={{ marginBottom: 18 }}>
      <input aria-label="Search character cards" value={charQuery} onChange={e => setCharQuery(e.target.value)} placeholder="Search characters by name, creator, or tag…"/>
    </div>
    <div className="character-grid">{filteredChars.map(character => <article className={`character-card ${state.snapshot?.active_character_id === character.id ? 'active' : ''}`} key={character.id}><img className="character-portrait" src={sidecar.avatarUrl(character.id)} alt={character.name}/><div className="character-info"><span className="eyebrow">{state.snapshot?.active_character_id === character.id ? 'YOUR ACTIVE COMPANION' : 'CHARACTER CARD'}</span><h3>{character.name}</h3><p className="muted">{character.creator ? `by ${character.creator}` : 'Local character'} · {character.tags.join(', ') || 'Ready to chat'}</p><div className="character-controls"><button disabled={!ready || state.generating.length > 0 || state.snapshot?.active_character_id === character.id} onClick={() => sidecar.send('character.select', { character_id: character.id })}>Choose companion</button><button disabled={!ready} onClick={() => sidecar.send('character.get', { character_id: character.id })}>Edit</button><button disabled={!ready} onClick={() => sidecar.send('character.export', { character_id: character.id, format: 'png' })}>PNG ↓</button><button disabled={!ready} onClick={() => sidecar.send('character.export', { character_id: character.id, format: 'json' })}>JSON ↓</button></div></div></article>)}</div>
  </section>;
}

function SettingsForm({ settings, ready }: { settings: Settings; ready: boolean }) {
  const snapshot = useApp(s => s.snapshot)!;
  const [patch, setPatch] = useState<SettingsPatch>({});
  const [notice, setNotice] = useState('');
  const [memQuery, setMemQuery] = useState('');
  const memSummary = snapshot.memory;
  const memList = useApp(s => s.memoryList);
  const memSearch = useApp(s => s.memorySearch);
  const activeChar = snapshot.active_character_id;
  const wb = snapshot.workbench;
  const fetchedModels = useApp(s => s.workbenchModels);
  const lang = settings.ui_language || 'en';
  const value = { ...settings, ...patch };
  function change<K extends keyof SettingsPatch>(key: K, next: SettingsPatch[K]) { setPatch(previous => ({ ...previous, [key]: next })); setNotice(''); }
  return <section className="settings-content">
    <div className="section-heading"><div><h2>The mind behind the company.</h2><p className="muted">Connect a local Chat or Text Completion server, cloud APIs, TTS voice engines, Live call models, and prompts.</p></div><button type="submit" form="model-settings-form" className="primary" disabled={!ready || Object.keys(patch).length === 0}>{t(lang, 'settings.save')}</button></div>{notice && <p role="status">{notice}</p>}
    <form id="model-settings-form" onSubmit={event => { event.preventDefault(); if (sidecar.send('settings.update', { patch })) setNotice('Saving settings…'); }}>
    <fieldset><legend>{t(lang, 'settings.backend')}</legend><label>Provider catalog preset ({wb?.providers.length ?? 0} backends)<select defaultValue="" onChange={event => { const prov = wb?.providers.find(p => p.id === event.target.value); if (prov) setPatch(p => ({ ...p, backend: prov.backend, api_mode: prov.api_mode, model: prov.model, api_base: prov.api_base })); }}><option value="">Choose a starting point…</option>{(wb?.providers ?? []).map(prov => <option key={prov.id} value={prov.id}>{prov.name}</option>)}</select></label>
      <div className="form-grid">
        <label>Backend driver<select value={value.backend} onChange={event => change('backend', event.target.value as Settings['backend'])}><option value="litellm">LiteLLM (OpenAI / Cloud / Ollama Chat)</option><option value="koboldcpp">KoboldCpp (Direct Text Completion)</option><option value="llamacpp">llama.cpp Server (Direct /completion)</option><option value="ooba_text">Oobabooga / TabbyAPI / vLLM (/v1/completions)</option><option value="novelai">NovelAI Direct API</option><option value="horde">AI Horde Distributed</option></select></label>
        <label>API mode<select value={value.api_mode} onChange={event => change('api_mode', event.target.value as Settings['api_mode'])}><option value="chat">Chat Completion (messages)</option><option value="text">Text Completion (Instruct formatted)</option></select></label>
        <label>Instruct template (Text mode)<select value={value.instruct_template} onChange={event => change('instruct_template', event.target.value)}>{(wb?.instruct_templates ?? [{ id: 'chatml', name: 'ChatML' }]).map(tpl => <option key={tpl.id} value={tpl.id}>{tpl.name}</option>)}</select></label>
        <label>Model ID<input required value={value.model} maxLength={250} onChange={event => change('model', event.target.value)} placeholder="provider/model"/><small>Enter exact model ID or click Fetch Models below.</small></label>
        <label>API base URL<input value={value.api_base} onChange={event => change('api_base', event.target.value)} placeholder="Leave blank for provider default"/></label>
        <label>API key<input type="password" autoComplete="new-password" value={patch.api_key ?? ''} onChange={event => change('api_key', event.target.value)} placeholder={settings.api_key ? 'Key saved · enter to replace or clear' : 'Optional for local models'}/><small>Stored locally in SQLite. Never included in broadcasts.</small></label>
        <label>NovelAI API key<input type="password" autoComplete="new-password" value={patch.novelai_api_key ?? ''} onChange={event => change('novelai_api_key', event.target.value)} placeholder={settings.novelai_api_key ? 'NovelAI key saved' : 'pst-... (only for NovelAI)'}/></label>
        <label>AI Horde API key<input type="password" autoComplete="new-password" value={patch.horde_api_key ?? ''} onChange={event => change('horde_api_key', event.target.value)} placeholder={settings.horde_api_key ? 'Horde key saved' : '0000000000 = anonymous'}/></label>
        <label>Your name<input value={value.user_name} maxLength={100} onChange={event => change('user_name', event.target.value)}/></label>
      </div>
      <div className="toolbar" style={{ marginTop: 8 }}>
        <button type="button" disabled={!ready} onClick={() => sidecar.send('backend.list_models', { backend: value.backend, api_base: value.api_base, api_key: patch.api_key ?? '' })}>{t(lang, 'settings.fetch_models')}</button>
        {fetchedModels.length > 0 && <span className="muted">{fetchedModels.length} model(s) discovered:</span>}
      </div>
      {fetchedModels.length > 0 && (
        <div className="toolbar" style={{ flexWrap: 'wrap', marginTop: 6 }}>
          {fetchedModels.slice(0, 30).map(m => (
            <button key={m} type="button" onClick={() => change('model', value.backend === 'litellm' && !m.includes('/') ? `openai/${m}` : m)}>
              {m}
            </button>
          ))}
        </div>
      )}
    </fieldset>
    <fieldset><legend>{t(lang, 'settings.samplers')}</legend><div className="form-grid sampling">{([['temperature', 'Temperature', 0, 2, 0.05], ['top_p', 'Top-p', 0, 1, 0.01], ['min_p', 'Min-p', 0, 1, 0.01], ['top_k', 'Top-k', 0, 1000, 1], ['repetition_penalty', 'Repetition penalty', 0.01, 2, 0.01], ['max_tokens', 'Max reply tokens', 1, 32768, 1], ['max_history_messages', 'History messages', 1, 500, 1]] as const).map(([key, label, min, max, step]) => <label key={key}>{label}<input type="number" required min={min} max={max} step={step} value={value[key]} onChange={event => change(key, Number(event.target.value))}/></label>)}</div>
      <details style={{ marginTop: 10 }}>
        <summary>Advanced samplers (DRY, XTC, Mirostat, Typical-P, Top-A, TFS, Stop/Ban strings)</summary>
        <div className="form-grid sampling" style={{ marginTop: 8 }}>
          {([
            ['typical_p', 'Typical-P', 0, 1, 0.01],
            ['top_a', 'Top-A', 0, 2, 0.01],
            ['tfs', 'Tail Free Sampling', 0, 1, 0.01],
            ['smoothing_factor', 'Smoothing factor', 0, 10, 0.05],
            ['mirostat_mode', 'Mirostat mode (0/1/2)', 0, 2, 1],
            ['mirostat_tau', 'Mirostat tau', 0, 20, 0.1],
            ['mirostat_eta', 'Mirostat eta', 0, 1, 0.01],
            ['dry_multiplier', 'DRY multiplier', 0, 5, 0.05],
            ['dry_base', 'DRY base', 1, 4, 0.05],
            ['dry_allowed_length', 'DRY allowed length', 0, 20, 1],
            ['xtc_threshold', 'XTC threshold', 0, 1, 0.01],
            ['xtc_probability', 'XTC probability', 0, 1, 0.01],
            ['frequency_penalty', 'Frequency penalty', -2, 2, 0.05],
            ['presence_penalty', 'Presence penalty', -2, 2, 0.05],
          ] as const).map(([key, label, min, max, step]) => (
            <label key={key}>{label}<input type="number" min={min} max={max} step={step} value={value[key]} onChange={event => change(key, Number(event.target.value))}/></label>
          ))}
        </div>
        <div className="form-grid" style={{ marginTop: 8 }}>
          <label>Stop strings (one per line)<textarea rows={2} value={value.stop_strings} onChange={event => change('stop_strings', event.target.value)} placeholder={'### User:\n<|eot_id|>'}/></label>
          <label>Banned tokens (comma/newline-separated)<textarea rows={2} value={value.banned_tokens} onChange={event => change('banned_tokens', event.target.value)} placeholder="delve, tapestry"/></label>
        </div>
      </details>
      <p className="muted">Sampler availability depends on the selected model backend.</p>
    </fieldset>
    <fieldset><legend>Persona & prompts</legend><label>Your persona<textarea rows={3} maxLength={20000} value={value.persona_description} onChange={event => change('persona_description', event.target.value)}/></label><label>Main system prompt<textarea rows={4} maxLength={20000} value={value.main_prompt} onChange={event => change('main_prompt', event.target.value)}/></label><label>Post-history instructions<textarea rows={3} maxLength={20000} value={value.jailbreak_prompt} onChange={event => change('jailbreak_prompt', event.target.value)}/></label><label className="checkbox-label"><input type="checkbox" checked={value.prefer_character_prompt} onChange={event => change('prefer_character_prompt', event.target.checked)}/>Prefer character card system prompt</label><label className="checkbox-label"><input type="checkbox" checked={value.prefer_character_jailbreak} onChange={event => change('prefer_character_jailbreak', event.target.checked)}/>Prefer character post-history instructions</label><label className="checkbox-label"><input type="checkbox" checked={value.tag_instructions} onChange={event => change('tag_instructions', event.target.checked)}/>Request avatar emotion and action tags</label></fieldset>
    <fieldset><legend>Long-term Episodic Memory (LanceDB)</legend><p className="muted">Indexes past conversations so your companion can recall facts from earlier sessions. Backend: <code>{memList?.backend ?? memSummary?.backend ?? 'local-cosine'}</code> · Stored episodes: <strong>{memList?.count ?? memSummary?.count ?? 0}</strong></p><label className="checkbox-label"><input type="checkbox" checked={value.memory_enabled} onChange={event => change('memory_enabled', event.target.checked)}/>Enable episodic memory recall &amp; indexing</label><div className="form-grid sampling"><label>Retrieved memories per reply<input type="number" min={1} max={20} value={value.memory_top_k} onChange={event => change('memory_top_k', Number(event.target.value))}/></label><label>Embedding model (blank = offline local hash vectors)<input value={value.memory_embedding_model} onChange={event => change('memory_embedding_model', event.target.value)} placeholder="e.g. text-embedding-3-small"/></label></div><div className="toolbar"><button type="button" disabled={!ready || !activeChar} onClick={() => sidecar.send('memory.reindex', { character_id: activeChar, limit: 200 })}>Index past chats</button><button type="button" disabled={!ready} onClick={() => sidecar.send('memory.list', { character_id: activeChar, limit: 30 })}>Refresh list</button><button type="button" disabled={!ready} onClick={() => sidecar.send('memory.clear', { character_id: activeChar })}>Clear character memory</button></div><div className="toolbar"><input value={memQuery} onChange={event => setMemQuery(event.target.value)} placeholder="Search remembered conversations…"/><button type="button" disabled={!ready || !memQuery.trim()} onClick={() => sidecar.send('memory.search', { query: memQuery.trim(), character_id: activeChar, limit: 8 })}>Search</button></div>{(memSearch?.episodes ?? memList?.episodes ?? []).slice(0, 10).map(ep => <div key={ep.id} className="subcard-head"><span>{ep.score !== undefined ? `[${ep.score}] ` : ''}{ep.summary}</span><button type="button" onClick={() => sidecar.send('memory.delete', { memory_id: ep.id })}>×</button></div>)}</fieldset>
    <PromptManager value={value} onChange={change}/>
    </form>
    <TtsPanel settings={settings} ready={ready}/>
    <LiveModelsPanel settings={settings} companion={snapshot.companion} chatId={snapshot.active_chat?.id} ready={ready}/>
    <GeminiLivePanel settings={settings} companion={snapshot.companion} chatId={snapshot.active_chat?.id} ready={ready}/>
    <SongCoverPanel ready={ready} speaking={snapshot.companion.speaking}/>
  </section>;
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
