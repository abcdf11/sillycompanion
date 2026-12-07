import { useRef, useState } from 'react';
import { sidecar } from '../lib/sidecar';
import { useApp } from '../lib/store';
import type { PromptBlock, Settings, SettingsPatch } from '../protocol';

const DEFAULT_BLOCKS: PromptBlock[] = [
  { id: 'main', identifier: 'main', name: 'Main System Prompt', role: 'system', content: "Write {{char}}'s next reply in a fictional chat between {{charIfNotGroup}} and {{user}}.", enabled: true, origin: 'preset' },
  { id: 'worldInfoBefore', identifier: 'worldInfoBefore', name: 'World Info (Before)', role: 'system', content: '', enabled: true, origin: 'preset' },
  { id: 'personaDescription', identifier: 'personaDescription', name: 'User Persona', role: 'system', content: '', enabled: true, origin: 'preset' },
  { id: 'charDescription', identifier: 'charDescription', name: 'Character Description', role: 'system', content: '', enabled: true, origin: 'preset' },
  { id: 'charPersonality', identifier: 'charPersonality', name: 'Character Personality', role: 'system', content: '', enabled: true, origin: 'preset' },
  { id: 'scenario', identifier: 'scenario', name: 'Scenario', role: 'system', content: '', enabled: true, origin: 'preset' },
  { id: 'enhanceDefinitions', identifier: 'enhanceDefinitions', name: 'Enhance Definitions', role: 'system', content: '', enabled: true, origin: 'preset' },
  { id: 'nsfw', identifier: 'nsfw', name: 'Auxiliary / NSFW Prompt', role: 'system', content: '', enabled: true, origin: 'preset' },
  { id: 'worldInfoAfter', identifier: 'worldInfoAfter', name: 'World Info (After)', role: 'system', content: '', enabled: true, origin: 'preset' },
  { id: 'dialogueExamples', identifier: 'dialogueExamples', name: 'Dialogue Examples', role: 'system', content: '', enabled: true, origin: 'preset' },
  { id: 'chatHistory', identifier: 'chatHistory', name: 'Chat History', role: 'system', content: '', enabled: true, origin: 'preset' },
  { id: 'jailbreak', identifier: 'jailbreak', name: 'Post-History Instructions', role: 'system', content: '', enabled: true, origin: 'preset' },
];

const CONTENT_EDITABLE = new Set(['main', 'enhanceDefinitions', 'nsfw', 'jailbreak']);

export type PromptManagerValues = Pick<
  Settings,
  | 'prompt_blocks'
  | 'authors_note'
  | 'authors_note_depth'
  | 'authors_note_role'
  | 'context_limit'
  | 'lorebook_scan_depth'
  | 'lorebook_budget_tokens'
  | 'lorebook_recursive'
  | 'lorebook_case_sensitive'
  | 'lorebook_match_whole_words'
  | 'lorebook_use_group_scoring'
  | 'active_preset_id'
  | 'lorebook_vector_enabled'
  | 'lorebook_vector_top_k'
  | 'lorebook_vector_threshold'
  | 'auto_summarize_enabled'
  | 'auto_summarize_every'
  | 'summary_prompt'
>;

export function PromptManager({
  value,
  onChange,
}: {
  value: PromptManagerValues;
  onChange: <K extends keyof SettingsPatch>(key: K, next: SettingsPatch[K]) => void;
}) {
  const snapshot = useApp(s => s.snapshot);
  const savedPresets = snapshot?.workbench?.saved_presets ?? [];
  const activePresetId = snapshot?.settings.active_preset_id ?? value.active_preset_id ?? '';
  const blocks = value.prompt_blocks?.length ? value.prompt_blocks : DEFAULT_BLOCKS;
  const [dragIndex, setDragIndex] = useState<number | null>(null);
  const [expanded, setExpanded] = useState<string | null>(null);
  const [presetName, setPresetName] = useState('');
  const presetInput = useRef<HTMLInputElement>(null);

  function setBlocks(next: PromptBlock[]) {
    onChange('prompt_blocks', next);
  }

  async function importPresetFile(file: File) {
    try {
      const parsed = JSON.parse(await file.text()) as Record<string, unknown>;
      sidecar.send('preset.import', { preset: parsed });
    } catch (error) {
      useApp.getState().setError(`Invalid preset JSON: ${String(error)}`);
    }
  }

  function move(from: number, to: number) {
    if (to < 0 || to >= blocks.length || from === to) return;
    const copy = [...blocks];
    const [item] = copy.splice(from, 1);
    copy.splice(to, 0, item);
    setBlocks(copy);
  }

  function addCustom() {
    const id = `custom_${Date.now()}`;
    setBlocks([...blocks, { id, identifier: id, name: 'Custom Prompt Block', role: 'system', content: '', enabled: true, origin: 'custom' }]);
    setExpanded(id);
  }

  return (
    <>
      <fieldset>
        <legend>Saved Preset Library ({savedPresets.length})</legend>
        <p className="muted">Save your current samplers, instruct template, context limit, and prompt blocks as named presets for one-click switching.</p>
        <div className="inline-row">
          <input
            value={presetName}
            onChange={e => setPresetName(e.target.value)}
            maxLength={120}
            placeholder="New preset name (e.g. Creative Roleplay, Precise Coder)…"
          />
          <button
            type="button"
            className="primary"
            disabled={!presetName.trim()}
            onClick={() => {
              sidecar.send('preset.save', { name: presetName.trim(), kind: 'chat_completion' });
              setPresetName('');
            }}
          >
            Save current
          </button>
        </div>
        {savedPresets.length > 0 && (
          <div className="lorebook-list" style={{ marginTop: 10 }}>
            {savedPresets.map(p => {
              const isActive = p.id === activePresetId;
              return (
                <div key={p.id} className={`lorebook-item ${isActive ? 'selected' : ''}`}>
                  <div className="lorebook-select">
                    <strong>{p.name} {isActive ? '· Active' : ''}</strong>
                    <span>{p.kind}</span>
                  </div>
                  <button type="button" className={isActive ? '' : 'primary'} onClick={() => sidecar.send('preset.apply', { preset_id: p.id })}>Apply</button>
                  <button type="button" onClick={() => sidecar.send('preset.save', { preset_id: p.id, name: p.name, kind: 'chat_completion' })}>Overwrite</button>
                  <button type="button" onClick={() => sidecar.send('preset.delete', { preset_id: p.id })}>Delete</button>
                </div>
              );
            })}
          </div>
        )}
      </fieldset>

      <fieldset>
        <legend>Prompt blocks (drag or use arrows to reorder)</legend>
        <div className="prompt-block-list">
          {blocks.map((block, idx) => {
            const isCustom = block.origin === 'custom';
            const canEdit = isCustom || CONTENT_EDITABLE.has(block.identifier);
            const isOpen = expanded === block.id;
            return (
              <div
                key={block.id}
                className={`prompt-block-row ${!block.enabled ? 'disabled' : ''}`}
                draggable
                onDragStart={() => setDragIndex(idx)}
                onDragOver={e => e.preventDefault()}
                onDrop={() => {
                  if (dragIndex !== null) move(dragIndex, idx);
                  setDragIndex(null);
                }}
              >
                <div className="prompt-block-head">
                  <span className="drag-handle" aria-hidden="true">⋮⋮</span>
                  <label className="checkbox-label">
                    <input type="checkbox" checked={block.enabled} onChange={e => setBlocks(blocks.map((b, i) => i === idx ? { ...b, enabled: e.target.checked } : b))}/>
                    <strong>{block.name || block.identifier}</strong>
                  </label>
                  <span className="eyebrow">{block.role}</span>
                  <div className="toolbar">
                    <button type="button" aria-label={`Move ${block.name || block.identifier} up`} disabled={idx === 0} onClick={() => move(idx, idx - 1)}>↑</button>
                    <button type="button" aria-label={`Move ${block.name || block.identifier} down`} disabled={idx === blocks.length - 1} onClick={() => move(idx, idx + 1)}>↓</button>
                    {canEdit && <button type="button" onClick={() => setExpanded(isOpen ? null : block.id)}>{isOpen ? 'Hide' : 'Edit'}</button>}
                    {isCustom && <button type="button" onClick={() => setBlocks(blocks.filter((_, i) => i !== idx))}>×</button>}
                  </div>
                </div>
                {isOpen && canEdit && (
                  <div className="prompt-block-body">
                    {isCustom && (
                      <div className="form-grid">
                        <label>Block title<input value={block.name || ''} onChange={e => setBlocks(blocks.map((b, i) => i === idx ? { ...b, name: e.target.value } : b))}/></label>
                        <label>Role<select value={block.role} onChange={e => setBlocks(blocks.map((b, i) => i === idx ? { ...b, role: e.target.value as PromptBlock['role'] } : b))}><option value="system">system</option><option value="user">user</option><option value="assistant">assistant</option></select></label>
                      </div>
                    )}
                    <label>Content<textarea rows={3} value={block.content} onChange={e => setBlocks(blocks.map((b, i) => i === idx ? { ...b, content: e.target.value } : b))}/></label>
                  </div>
                )}
              </div>
            );
          })}
        </div>
        <div className="toolbar">
          <button type="button" onClick={addCustom}>＋ Add custom block</button>
          <button type="button" onClick={() => setBlocks(DEFAULT_BLOCKS)}>Reset default order</button>
          <button type="button" onClick={() => presetInput.current?.click()}>Import ST Preset (.json)</button>
          <button type="button" onClick={() => sidecar.send('preset.export', { name: 'SillyCompanion Preset' })}>Export ST Preset (.json)</button>
          <input ref={presetInput} type="file" accept=".json" hidden onChange={event => { const file = event.target.files?.[0]; if (file) void importPresetFile(file); event.currentTarget.value = ''; }}/>
        </div>
      </fieldset>

      <fieldset>
        <legend>Author&apos;s Note &amp; token budgets</legend>
        <label>Author&apos;s Note (injected at depth inside chat history)<textarea rows={2} maxLength={20000} value={value.authors_note} onChange={e => onChange('authors_note', e.target.value)} placeholder="Optional steering note with {{macros}}"/></label>
        <div className="form-grid sampling">
          <label>Note depth<input type="number" min={0} max={200} value={value.authors_note_depth} onChange={e => onChange('authors_note_depth', Number(e.target.value))}/></label>
          <label>Note role<select value={value.authors_note_role} onChange={e => onChange('authors_note_role', e.target.value as Settings['authors_note_role'])}><option value="system">system</option><option value="user">user</option><option value="assistant">assistant</option></select></label>
          <label>Context limit (tokens, 0 = off)<input type="number" min={0} max={2000000} step={256} value={value.context_limit} onChange={e => onChange('context_limit', Number(e.target.value))}/></label>
          <label>Lorebook scan depth<input type="number" min={0} max={200} value={value.lorebook_scan_depth} onChange={e => onChange('lorebook_scan_depth', Number(e.target.value))}/></label>
          <label>Lorebook token budget<input type="number" min={0} max={500000} step={64} value={value.lorebook_budget_tokens} onChange={e => onChange('lorebook_budget_tokens', Number(e.target.value))}/></label>
        </div>
        <div className="subcard-head">
          <label className="checkbox-label"><input type="checkbox" checked={value.lorebook_recursive} onChange={e => onChange('lorebook_recursive', e.target.checked)}/>Recursive lorebook scan</label>
          <label className="checkbox-label"><input type="checkbox" checked={value.lorebook_case_sensitive} onChange={e => onChange('lorebook_case_sensitive', e.target.checked)}/>Case sensitive by default</label>
          <label className="checkbox-label"><input type="checkbox" checked={value.lorebook_match_whole_words} onChange={e => onChange('lorebook_match_whole_words', e.target.checked)}/>Match whole words by default</label>
          <label className="checkbox-label"><input type="checkbox" checked={value.lorebook_use_group_scoring} onChange={e => onChange('lorebook_use_group_scoring', e.target.checked)}/>Lorebook inclusion group scoring</label>
        </div>

        <hr className="md-hr"/>
        <div className="subcard-head">
          <label className="checkbox-label">
            <input type="checkbox" checked={value.lorebook_vector_enabled} onChange={e => onChange('lorebook_vector_enabled', e.target.checked)}/>
            Vectorized Lorebooks (embedding fallback activation)
          </label>
        </div>
        <div className="form-grid sampling">
          <label>Vector top-K entries<input type="number" min={1} max={20} value={value.lorebook_vector_top_k} onChange={e => onChange('lorebook_vector_top_k', Number(e.target.value))}/></label>
          <label>Similarity threshold<input type="number" min={0.05} max={0.99} step={0.05} value={value.lorebook_vector_threshold} onChange={e => onChange('lorebook_vector_threshold', Number(e.target.value))}/></label>
        </div>

        <hr className="md-hr"/>
        <div className="subcard-head">
          <label className="checkbox-label">
            <input type="checkbox" checked={value.auto_summarize_enabled} onChange={e => onChange('auto_summarize_enabled', e.target.checked)}/>
            Auto rolling chat summarization
          </label>
        </div>
        <div className="form-grid sampling">
          <label>Summarize every N messages<input type="number" min={4} max={200} value={value.auto_summarize_every} onChange={e => onChange('auto_summarize_every', Number(e.target.value))}/></label>
        </div>
        <label>Summarization instruction<textarea rows={2} maxLength={4000} value={value.summary_prompt} onChange={e => onChange('summary_prompt', e.target.value)}/></label>
      </fieldset>
    </>
  );
}
