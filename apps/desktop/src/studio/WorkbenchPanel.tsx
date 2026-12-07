import { useRef, useState, type ChangeEvent, type FormEvent } from 'react';
import { LANGUAGES, t } from '../lib/i18n';
import { sidecar } from '../lib/sidecar';
import { useApp } from '../lib/store';
import type { RegexScript, SettingsPatch } from '../protocol';

type WbTab = 'presets' | 'groups' | 'regex' | 'scripts' | 'databank' | 'extensions';

export function WorkbenchPanel({ ready, onOpenChat }: { ready: boolean; onOpenChat: () => void }) {
  const snapshot = useApp(s => s.snapshot);
  const databankHits = useApp(s => s.databankHits);
  const lastScriptResult = useApp(s => s.lastScriptResult);
  const lastImage = useApp(s => s.lastImage);
  const manualTranslation = useApp(s => s.translations['__manual__']);

  const [subtab, setSubtab] = useState<WbTab>('presets');
  const settings = snapshot?.settings;
  const wb = snapshot?.workbench;
  const lang = settings?.ui_language || 'en';
  const characters = snapshot?.characters ?? [];
  const activeCharId = snapshot?.active_character_id ?? '';
  const activeChatId = snapshot?.active_chat?.id ?? '';

  // Group Chat form state
  const [groupName, setGroupName] = useState('');
  const [groupMembers, setGroupMembers] = useState<string[]>([]);
  const [groupMuted, setGroupMuted] = useState<string[]>([]);
  const [groupStrategy, setGroupStrategy] = useState<'natural' | 'list' | 'pooled' | 'manual'>('natural');
  const [groupSelf, setGroupSelf] = useState(false);

  // Regex form state
  const [rxName, setRxName] = useState('');
  const [rxFind, setRxFind] = useState('');
  const [rxReplace, setRxReplace] = useState('');
  const [rxPlace, setRxPlace] = useState<Array<'user_input' | 'ai_output' | 'prompt'>>(['ai_output']);
  const [rxMinDepth, setRxMinDepth] = useState(0);
  const [rxMaxDepth, setRxMaxDepth] = useState(0);
  const [rxTrim, setRxTrim] = useState('');

  // STscript & Quick Replies state
  const [scriptText, setScriptText] = useState('/roll 1d20 | /setvar key=roll {{pipe}} | /echo Rolled {{getvar::roll}}!');
  const [qrLabel, setQrLabel] = useState('');
  const [qrIcon, setQrIcon] = useState('⚡');
  const [qrCommand, setQrCommand] = useState('');

  // Data Bank state
  const [dbName, setDbName] = useState('');
  const [dbScope, setDbScope] = useState<'global' | 'character' | 'chat'>('global');
  const [dbContent, setDbContent] = useState('');
  const [dbQuery, setDbQuery] = useState('');
  const fileRef = useRef<HTMLInputElement>(null);

  // Image & Translation state (secret inputs bound to local string drafts only)
  const [imgPrompt, setImgPrompt] = useState('warm anime portrait at sunset, soft lighting');
  const [imgKeyDraft, setImgKeyDraft] = useState('');
  const [imgUrlDraft, setImgUrlDraft] = useState<string | null>(null);
  const [imgModelDraft, setImgModelDraft] = useState<string | null>(null);

  const [trSample, setTrSample] = useState('Hello! How are you feeling today?');
  const [trKeyDraft, setTrKeyDraft] = useState('');
  const [trUrlDraft, setTrUrlDraft] = useState<string | null>(null);
  const [trLangDraft, setTrLangDraft] = useState<string | null>(null);

  function toggleInList(list: string[], id: string, setList: (next: string[]) => void) {
    setList(list.includes(id) ? list.filter(x => x !== id) : [...list, id]);
  }

  function saveGroup(event: FormEvent) {
    event.preventDefault();
    if (!groupName.trim() || groupMembers.length === 0) return;
    sidecar.send('group.save', {
      name: groupName.trim(),
      member_ids: groupMembers,
      muted_ids: groupMuted.filter(id => groupMembers.includes(id)),
      activation_strategy: groupStrategy,
      allow_self_responses: groupSelf,
    });
    setGroupName('');
  }

  function togglePlacement(place: 'user_input' | 'ai_output' | 'prompt') {
    setRxPlace(prev => (prev.includes(place) ? prev.filter(p => p !== place) : [...prev, place]));
  }

  function saveRegex(event: FormEvent) {
    event.preventDefault();
    if (!rxName.trim() || !rxFind.trim()) return;
    const trims = rxTrim
      .split(/[\n,]/)
      .map(s => s.trim())
      .filter(Boolean);
    sidecar.send('regex.save', {
      name: rxName.trim(),
      find_regex: rxFind.trim(),
      replace_string: rxReplace,
      placement: rxPlace.length ? rxPlace : ['ai_output'],
      enabled: true,
      min_depth: rxMinDepth,
      max_depth: rxMaxDepth,
      trim_strings: trims,
    });
    setRxName('');
    setRxFind('');
    setRxReplace('');
    setRxTrim('');
  }

  function toggleRegexEnabled(rx: RegexScript) {
    sidecar.send('regex.save', {
      script_id: rx.id,
      name: rx.name,
      find_regex: rx.find_regex,
      replace_string: rx.replace_string,
      placement: rx.placement,
      enabled: !rx.enabled,
      min_depth: rx.min_depth,
      max_depth: rx.max_depth,
      trim_strings: rx.trim_strings,
    });
  }

  function saveQuickReply(event: FormEvent) {
    event.preventDefault();
    if (!qrLabel.trim() || !qrCommand.trim()) return;
    sidecar.send('quickreply.save', {
      label: qrLabel.trim(),
      icon: qrIcon.trim(),
      command: qrCommand.trim(),
      enabled: true,
    });
    setQrLabel('');
    setQrCommand('');
  }

  async function onPickDataBankFile(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.currentTarget.value = '';
    if (!file) return;
    const text = await file.text();
    setDbName(file.name);
    setDbContent(text.slice(0, 500000));
  }

  function uploadDataBank(event: FormEvent) {
    event.preventDefault();
    if (!dbName.trim() || !dbContent.trim()) return;
    const scopeId = dbScope === 'character' ? activeCharId : dbScope === 'chat' ? activeChatId : '';
    sidecar.send('databank.upload', {
      name: dbName.trim(),
      content: dbContent,
      scope: dbScope,
      scope_id: scopeId,
    });
    setDbName('');
    setDbContent('');
  }

  return (
    <section className="settings-content">
      <div className="section-heading">
        <div>
          <span className="eyebrow">WORKBENCH</span>
          <h2>{t(lang, 'wb.title')}</h2>
          <p className="muted">{t(lang, 'wb.subtitle')}</p>
        </div>
      </div>

      <div className="toolbar" role="tablist" aria-label="Workbench tools">
        {([
          ['presets', t(lang, 'wb.tab.presets')],
          ['groups', t(lang, 'wb.tab.groups')],
          ['regex', t(lang, 'wb.tab.regex')],
          ['scripts', t(lang, 'wb.tab.scripts')],
          ['databank', t(lang, 'wb.tab.databank')],
          ['extensions', t(lang, 'wb.tab.extensions')],
        ] as const).map(([key, label]) => (
          <button
            key={key}
            type="button"
            role="tab"
            aria-selected={subtab === key}
            className={subtab === key ? 'primary' : ''}
            onClick={() => setSubtab(key)}
          >
            {label}
          </button>
        ))}
      </div>

      {subtab === 'presets' && (
        <>
          <fieldset>
            <legend>{t(lang, 'wb.language')}</legend>
            <label>
              {t(lang, 'wb.language')}
              <select
                disabled={!ready}
                value={lang}
                onChange={e => sidecar.send('settings.update', { patch: { ui_language: e.target.value } })}
              >
                {LANGUAGES.map(l => (
                  <option key={l.code} value={l.code}>
                    {l.name} ({l.code})
                  </option>
                ))}
              </select>
            </label>
          </fieldset>

          <fieldset>
            <legend>{t(lang, 'wb.model_presets')}</legend>
            <div className="form-grid">
              {(wb?.model_presets ?? []).map(preset => (
                <div key={preset.id} className="subcard-head">
                  <div>
                    <strong>{preset.name}</strong>
                    <p className="muted">{preset.description}</p>
                  </div>
                  <button
                    type="button"
                    className="primary"
                    disabled={!ready}
                    onClick={() => sidecar.send('preset.apply_family', { preset_id: preset.id })}
                  >
                    {t(lang, 'wb.apply_preset')}
                  </button>
                </div>
              ))}
            </div>
          </fieldset>
        </>
      )}

      {subtab === 'groups' && (
        <>
          <form onSubmit={saveGroup}>
            <fieldset>
              <legend>{t(lang, 'wb.groups_title')}</legend>
              <div className="form-grid">
                <label>
                  Group name
                  <input
                    required
                    value={groupName}
                    onChange={e => setGroupName(e.target.value)}
                    placeholder="e.g. Tea Party Crew"
                    maxLength={120}
                  />
                </label>
                <label>
                  Turn order strategy
                  <select
                    value={groupStrategy}
                    onChange={e => setGroupStrategy(e.target.value as 'natural' | 'list' | 'pooled' | 'manual')}
                  >
                    <option value="natural">Natural (mentions + talkativeness)</option>
                    <option value="list">Round-robin list</option>
                    <option value="pooled">Random pooled</option>
                    <option value="manual">Manual pick only</option>
                  </select>
                </label>
              </div>
              <label className="checkbox-label">
                <input
                  type="checkbox"
                  checked={groupSelf}
                  onChange={e => setGroupSelf(e.target.checked)}
                />
                Allow consecutive replies by same speaker
              </label>

              <p className="muted">Members &amp; mute state:</p>
              <div className="form-grid">
                {characters.map(c => {
                  const isMember = groupMembers.includes(c.id);
                  const isMuted = groupMuted.includes(c.id);
                  return (
                    <div key={c.id} className="subcard-head">
                      <label className="checkbox-label">
                        <input
                          type="checkbox"
                          checked={isMember}
                          onChange={() => toggleInList(groupMembers, c.id, setGroupMembers)}
                        />
                        {c.name}
                      </label>
                      {isMember && (
                        <label className="checkbox-label">
                          <input
                            type="checkbox"
                            checked={isMuted}
                            onChange={() => toggleInList(groupMuted, c.id, setGroupMuted)}
                          />
                          Muted
                        </label>
                      )}
                    </div>
                  );
                })}
              </div>
              <div className="toolbar">
                <button className="primary" disabled={!ready || !groupName.trim() || groupMembers.length === 0}>
                  Create group chat
                </button>
              </div>
            </fieldset>
          </form>

          <fieldset>
            <legend>Saved Groups ({wb?.groups.length ?? 0})</legend>
            {(wb?.groups ?? []).map(grp => (
              <div key={grp.id} className="subcard-head">
                <div>
                  <strong>{grp.name}</strong>
                  <p className="muted">
                    Strategy: {grp.activation_strategy} · Members:{' '}
                    {grp.member_ids
                      .map(id => characters.find(c => c.id === id)?.name || id)
                      .join(', ')}
                  </p>
                </div>
                <div className="toolbar">
                  <button
                    type="button"
                    className="primary"
                    disabled={!ready}
                    onClick={() => {
                      sidecar.send('group.open', { group_id: grp.id });
                      onOpenChat();
                    }}
                  >
                    Open Group Chat
                  </button>
                  <button
                    type="button"
                    disabled={!ready}
                    onClick={() => sidecar.send('group.delete', { group_id: grp.id })}
                  >
                    Delete
                  </button>
                </div>
              </div>
            ))}
          </fieldset>
        </>
      )}

      {subtab === 'regex' && (
        <>
          <form onSubmit={saveRegex}>
            <fieldset>
              <legend>{t(lang, 'wb.regex_title')}</legend>
              <div className="form-grid">
                <label>
                  Script name
                  <input required value={rxName} onChange={e => setRxName(e.target.value)} placeholder="Strip *action* tags" />
                </label>
                <label>
                  Find regex (supports /pattern/flags)
                  <input required value={rxFind} onChange={e => setRxFind(e.target.value)} placeholder="/\*([^*]+)\*/g" />
                </label>
                <label>
                  Replace string
                  <input value={rxReplace} onChange={e => setRxReplace(e.target.value)} placeholder="$1 or {{match}}" />
                </label>
                <label>
                  Trim strings (comma-separated)
                  <input value={rxTrim} onChange={e => setRxTrim(e.target.value)} placeholder="*, `" />
                </label>
                <label>
                  Min depth
                  <input type="number" min={0} max={500} value={rxMinDepth} onChange={e => setRxMinDepth(Number(e.target.value))} />
                </label>
                <label>
                  Max depth (0 = unlimited)
                  <input type="number" min={0} max={500} value={rxMaxDepth} onChange={e => setRxMaxDepth(Number(e.target.value))} />
                </label>
              </div>
              <div className="toolbar">
                {(['user_input', 'ai_output', 'prompt'] as const).map(place => (
                  <label key={place} className="checkbox-label">
                    <input type="checkbox" checked={rxPlace.includes(place)} onChange={() => togglePlacement(place)} />
                    {place}
                  </label>
                ))}
              </div>
              <div className="toolbar">
                <button className="primary" disabled={!ready || !rxName.trim() || !rxFind.trim()}>
                  Save Regex Script
                </button>
              </div>
            </fieldset>
          </form>

          <fieldset>
            <legend>Configured Scripts ({wb?.regex_scripts.length ?? 0})</legend>
            {(wb?.regex_scripts ?? []).map(rx => (
              <div key={rx.id} className="subcard-head">
                <div>
                  <strong>{rx.name}</strong> <code>{rx.find_regex}</code> → <code>{rx.replace_string || '(empty)'}</code>
                  <p className="muted">
                    Placements: {rx.placement.join(', ')} · Depth {rx.min_depth}..{rx.max_depth || '∞'}
                  </p>
                </div>
                <div className="toolbar">
                  <button type="button" disabled={!ready} onClick={() => toggleRegexEnabled(rx)}>
                    {rx.enabled ? 'Enabled' : 'Disabled'}
                  </button>
                  <button type="button" disabled={!ready} onClick={() => sidecar.send('regex.delete', { script_id: rx.id })}>
                    Delete
                  </button>
                </div>
              </div>
            ))}
          </fieldset>
        </>
      )}

      {subtab === 'scripts' && (
        <>
          <fieldset>
            <legend>{t(lang, 'wb.qr_title')}</legend>
            <label>
              STscript pipeline
              <textarea rows={3} value={scriptText} onChange={e => setScriptText(e.target.value)} />
            </label>
            <div className="toolbar">
              <button
                type="button"
                className="primary"
                disabled={!ready || !scriptText.trim()}
                onClick={() => sidecar.send('script.run', { script: scriptText, chat_id: activeChatId || null })}
              >
                Run STscript
              </button>
            </div>
            {lastScriptResult && (
              <pre>
                {JSON.stringify(lastScriptResult, null, 2)}
              </pre>
            )}
          </fieldset>

          <form onSubmit={saveQuickReply}>
            <fieldset>
              <legend>Quick Replies</legend>
              <div className="form-grid">
                <label>
                  Label
                  <input required value={qrLabel} onChange={e => setQrLabel(e.target.value)} placeholder="Roll d20" />
                </label>
                <label>
                  Icon
                  <input value={qrIcon} onChange={e => setQrIcon(e.target.value)} maxLength={16} />
                </label>
              </div>
              <label>
                Command / message
                <input required value={qrCommand} onChange={e => setQrCommand(e.target.value)} placeholder="/roll 1d20 | /send I rolled {{pipe}}" />
              </label>
              <div className="toolbar">
                <button className="primary" disabled={!ready || !qrLabel.trim() || !qrCommand.trim()}>
                  Save Quick Reply
                </button>
              </div>
            </fieldset>
          </form>

          <fieldset>
            <legend>Saved Quick Replies ({wb?.quick_replies.length ?? 0})</legend>
            {(wb?.quick_replies ?? []).map(qr => (
              <div key={qr.id} className="subcard-head">
                <div>
                  <strong>
                    {qr.icon ? `${qr.icon} ` : ''}
                    {qr.label}
                  </strong>
                  <p className="muted">
                    <code>{qr.command}</code>
                  </p>
                </div>
                <div className="toolbar">
                  <button
                    type="button"
                    disabled={!ready || !activeChatId}
                    onClick={() => sidecar.send('chat.send', { chat_id: activeChatId, text: qr.command })}
                  >
                    Trigger in Chat
                  </button>
                  <button
                    type="button"
                    disabled={!ready}
                    onClick={() => sidecar.send('quickreply.delete', { reply_id: qr.id })}
                  >
                    Delete
                  </button>
                </div>
              </div>
            ))}
          </fieldset>
        </>
      )}

      {subtab === 'databank' && (
        <>
          <fieldset>
            <legend>{t(lang, 'wb.databank_title')}</legend>
            <label className="checkbox-label">
              <input
                type="checkbox"
                disabled={!ready}
                checked={!!settings?.databank_enabled}
                onChange={e => sidecar.send('settings.update', { patch: { databank_enabled: e.target.checked } })}
              />
              Inject matching Data Bank chunks into prompts automatically
            </label>
            <label>
              Chunks per prompt (top-k)
              <input
                type="number"
                min={1}
                max={12}
                disabled={!ready}
                value={settings?.databank_top_k ?? 4}
                onChange={e => sidecar.send('settings.update', { patch: { databank_top_k: Number(e.target.value) } })}
              />
            </label>
          </fieldset>

          <form onSubmit={uploadDataBank}>
            <fieldset>
              <legend>Add Document</legend>
              <div className="form-grid">
                <label>
                  Document name
                  <input required value={dbName} onChange={e => setDbName(e.target.value)} placeholder="world_notes.md" />
                </label>
                <label>
                  Scope
                  <select value={dbScope} onChange={e => setDbScope(e.target.value as 'global' | 'character' | 'chat')}>
                    <option value="global">Global (all chats)</option>
                    <option value="character" disabled={!activeCharId}>
                      Active character only
                    </option>
                    <option value="chat" disabled={!activeChatId}>
                      Active chat only
                    </option>
                  </select>
                </label>
              </div>
              <label>
                Document text
                <textarea rows={5} value={dbContent} onChange={e => setDbContent(e.target.value)} placeholder="Paste notes or choose a local file…" />
              </label>
              <div className="toolbar">
                <button type="button" onClick={() => fileRef.current?.click()}>
                  Choose file (.txt/.md/.json)
                </button>
                <input ref={fileRef} type="file" accept=".txt,.md,.json,.csv,.py,.ts" hidden onChange={onPickDataBankFile} />
                <button className="primary" disabled={!ready || !dbName.trim() || !dbContent.trim()}>
                  Index Document
                </button>
              </div>
            </fieldset>
          </form>

          <fieldset>
            <legend>Indexed Documents ({wb?.databank_docs.length ?? 0}) &amp; Search Test</legend>
            <div className="toolbar">
              <input value={dbQuery} onChange={e => setDbQuery(e.target.value)} placeholder="Test semantic query…" />
              <button
                type="button"
                disabled={!ready || !dbQuery.trim()}
                onClick={() =>
                  sidecar.send('databank.search', {
                    query: dbQuery.trim(),
                    character_id: activeCharId || null,
                    chat_id: activeChatId || null,
                    limit: 6,
                  })
                }
              >
                Search Data Bank
              </button>
            </div>
            {(wb?.databank_docs ?? []).map(doc => (
              <div key={doc.id} className="subcard-head">
                <div>
                  <strong>{doc.name}</strong> ({doc.scope} · {doc.chunk_count} chunks · {doc.char_count} chars)
                </div>
                <div className="toolbar">
                  <button
                    type="button"
                    disabled={!ready}
                    onClick={() => sidecar.send('databank.toggle', { doc_id: doc.id, enabled: !doc.enabled })}
                  >
                    {doc.enabled ? 'Enabled' : 'Disabled'}
                  </button>
                  <button type="button" disabled={!ready} onClick={() => sidecar.send('databank.delete', { doc_id: doc.id })}>
                    Delete
                  </button>
                </div>
              </div>
            ))}
            {databankHits.map(hit => (
              <div key={`${hit.doc_id}-${hit.chunk_index}`} className="subcard-head">
                <div>
                  <strong>
                    [{hit.name} · {hit.score}]
                  </strong>
                  <p className="muted">{hit.text}</p>
                </div>
              </div>
            ))}
          </fieldset>
        </>
      )}

      {subtab === 'extensions' && (
        <>
          <fieldset>
            <legend>Image Generation</legend>
            <div className="form-grid">
              <label>
                Provider
                <select
                  disabled={!ready}
                  value={settings?.image_provider ?? 'pollinations'}
                  onChange={e =>
                    sidecar.send('settings.update', {
                      patch: { image_provider: e.target.value as 'pollinations' | 'a1111' | 'comfyui' | 'openai' },
                    })
                  }
                >
                  <option value="pollinations">Pollinations (Zero-config free)</option>
                  <option value="a1111">Automatic1111 / SD WebUI</option>
                  <option value="comfyui">ComfyUI</option>
                  <option value="openai">OpenAI Images</option>
                </select>
              </label>
              <label>
                Endpoint URL (A1111 / ComfyUI / OpenAI)
                <input
                  value={imgUrlDraft ?? settings?.image_url ?? ''}
                  onChange={e => setImgUrlDraft(e.target.value)}
                  placeholder="http://127.0.0.1:7860"
                />
              </label>
              <label>
                Model / Checkpoint
                <input
                  value={imgModelDraft ?? settings?.image_model ?? ''}
                  onChange={e => setImgModelDraft(e.target.value)}
                  placeholder="gpt-image-1 or sd_xl.safetensors"
                />
              </label>
              <label>
                Image API key (optional)
                <input
                  type="password"
                  autoComplete="new-password"
                  value={imgKeyDraft}
                  onChange={e => setImgKeyDraft(e.target.value)}
                  placeholder={settings?.image_api_key ? 'Key saved · enter to replace' : 'Optional'}
                />
              </label>
            </div>
            <div className="toolbar">
              <button
                type="button"
                disabled={!ready}
                onClick={() => {
                  const patch: SettingsPatch = {};
                  if (imgUrlDraft !== null) patch.image_url = imgUrlDraft;
                  if (imgModelDraft !== null) patch.image_model = imgModelDraft;
                  if (imgKeyDraft) patch.image_api_key = imgKeyDraft;
                  sidecar.send('settings.update', { patch });
                  setImgKeyDraft('');
                }}
              >
                Save Image Settings
              </button>
            </div>
            <label>
              Prompt (or use <code>/imagine ...</code> in chat)
              <input value={imgPrompt} onChange={e => setImgPrompt(e.target.value)} />
            </label>
            <div className="toolbar">
              <button
                type="button"
                className="primary"
                disabled={!ready || !imgPrompt.trim()}
                onClick={() => sidecar.send('image.generate', { prompt: imgPrompt.trim(), chat_id: activeChatId || null })}
              >
                Generate Image
              </button>
            </div>
            {lastImage && (
              <div style={{ marginTop: 10 }}>
                <p className="muted">
                  Generated via {lastImage.provider}: <code>{lastImage.filename}</code> ({lastImage.bytes} bytes)
                </p>
                <img
                  src={sidecar.generatedUrl(lastImage.filename)}
                  alt={lastImage.prompt}
                  style={{ maxWidth: 320, borderRadius: 10, border: '1px solid rgba(255,255,255,0.12)' }}
                />
              </div>
            )}
          </fieldset>

          <fieldset>
            <legend>Translation</legend>
            <div className="form-grid">
              <label>
                Provider
                <select
                  disabled={!ready}
                  value={settings?.translate_provider ?? 'llm'}
                  onChange={e =>
                    sidecar.send('settings.update', {
                      patch: { translate_provider: e.target.value as 'llm' | 'libretranslate' | 'deepl' },
                    })
                  }
                >
                  <option value="llm">Active LLM</option>
                  <option value="libretranslate">LibreTranslate</option>
                  <option value="deepl">DeepL</option>
                </select>
              </label>
              <label>
                Target language code
                <input
                  value={trLangDraft ?? settings?.translate_target_lang ?? 'en'}
                  onChange={e => setTrLangDraft(e.target.value)}
                  placeholder="en, vi, ja, zh, ko…"
                />
              </label>
              <label>
                Endpoint URL (LibreTranslate / custom DeepL)
                <input
                  value={trUrlDraft ?? settings?.translate_url ?? ''}
                  onChange={e => setTrUrlDraft(e.target.value)}
                  placeholder="http://127.0.0.1:5000"
                />
              </label>
              <label>
                Translation API key
                <input
                  type="password"
                  autoComplete="new-password"
                  value={trKeyDraft}
                  onChange={e => setTrKeyDraft(e.target.value)}
                  placeholder={settings?.translate_api_key ? 'Key saved · enter to replace' : 'Required for DeepL'}
                />
              </label>
            </div>
            <div className="toolbar">
              <button
                type="button"
                disabled={!ready}
                onClick={() => {
                  const patch: SettingsPatch = {};
                  if (trLangDraft !== null) patch.translate_target_lang = trLangDraft;
                  if (trUrlDraft !== null) patch.translate_url = trUrlDraft;
                  if (trKeyDraft) patch.translate_api_key = trKeyDraft;
                  sidecar.send('settings.update', { patch });
                  setTrKeyDraft('');
                }}
              >
                Save Translation Settings
              </button>
            </div>
            <label>
              Quick translation test
              <input value={trSample} onChange={e => setTrSample(e.target.value)} />
            </label>
            <div className="toolbar">
              <button
                type="button"
                className="primary"
                disabled={!ready || !trSample.trim()}
                onClick={() =>
                  sidecar.send('translate.run', {
                    text: trSample.trim(),
                    target_lang: trLangDraft ?? settings?.translate_target_lang ?? 'en',
                  })
                }
              >
                {t(lang, 'chat.translate')}
              </button>
            </div>
            {manualTranslation && (
              <p>
                <strong>
                  {t(lang, 'chat.translated')} ({manualTranslation.target_lang} · {manualTranslation.provider}):
                </strong>{' '}
                {manualTranslation.text}
              </p>
            )}
          </fieldset>
        </>
      )}
    </section>
  );
}
