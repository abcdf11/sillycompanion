import { useState } from 'react';
import { sidecar } from '../lib/sidecar';
import { useApp } from '../lib/store';

interface BookEntryDraft {
  id: number | string;
  comment: string;
  keys: string[];
  secondary_keys: string[];
  content: string;
  enabled: boolean;
  constant: boolean;
  selective: boolean;
  insertion_order: number;
  position: string | number;
  use_regex: boolean;
  extensions: Record<string, unknown>;
  [key: string]: unknown;
}

export function CharacterEditor({ ready }: { ready: boolean }) {
  const editing = useApp(s => s.editingCard);
  const clearEditing = useApp(s => s.clearEditingCard);
  if (!editing) return null;
  return <CharacterEditorForm key={editing.character_id} characterId={editing.character_id} card={editing.card} ready={ready} onClose={clearEditing} />;
}

function CharacterEditorForm({ characterId, card, ready, onClose }: { characterId: string; card: Record<string, unknown>; ready: boolean; onClose: () => void }) {
  const data = (card.data ?? {}) as Record<string, unknown>;
  const ext = (data.extensions ?? {}) as Record<string, unknown>;
  const depthPrompt = (ext.depth_prompt ?? {}) as Record<string, unknown>;
  const book = data.character_book as Record<string, unknown> | undefined;

  const [name, setName] = useState(String(data.name ?? ''));
  const [creator, setCreator] = useState(String(data.creator ?? ''));
  const [version, setVersion] = useState(String(data.character_version ?? ''));
  const [tagsText, setTagsText] = useState(Array.isArray(data.tags) ? data.tags.map(String).join(', ') : '');
  const [description, setDescription] = useState(String(data.description ?? ''));
  const [personality, setPersonality] = useState(String(data.personality ?? ''));
  const [scenario, setScenario] = useState(String(data.scenario ?? ''));
  const [firstMes, setFirstMes] = useState(String(data.first_mes ?? ''));
  const [altGreetings, setAltGreetings] = useState<string[]>(Array.isArray(data.alternate_greetings) ? data.alternate_greetings.map(String) : []);
  const [mesExample, setMesExample] = useState(String(data.mes_example ?? ''));
  const [systemPrompt, setSystemPrompt] = useState(String(data.system_prompt ?? ''));
  const [postHistory, setPostHistory] = useState(String(data.post_history_instructions ?? ''));
  const [creatorNotes, setCreatorNotes] = useState(String(data.creator_notes ?? ''));
  const [dpText, setDpText] = useState(String(depthPrompt.prompt ?? ''));
  const [dpDepth, setDpDepth] = useState(Number(depthPrompt.depth ?? 4));
  const [dpRole, setDpRole] = useState(String(depthPrompt.role ?? 'system'));
  const [fav, setFav] = useState(Boolean(ext.fav));
  const [talkativeness, setTalkativeness] = useState(Number(ext.talkativeness ?? 0.5));
  const [bookName, setBookName] = useState(String(book?.name ?? ''));
  const [entries, setEntries] = useState<BookEntryDraft[]>(Array.isArray(book?.entries) ? (book.entries as BookEntryDraft[]) : []);

  function save(event: React.FormEvent) {
    event.preventDefault();
    if (!name.trim()) return;
    const patch: Record<string, unknown> = {
      name: name.trim(),
      creator,
      character_version: version,
      tags: tagsText.split(',').map(t => t.trim()).filter(Boolean),
      description,
      personality,
      scenario,
      first_mes: firstMes,
      alternate_greetings: altGreetings,
      mes_example: mesExample,
      system_prompt: systemPrompt,
      post_history_instructions: postHistory,
      creator_notes: creatorNotes,
      extensions: {
        fav,
        talkativeness,
        depth_prompt: { prompt: dpText, depth: dpDepth, role: dpRole },
      },
    };
    if (book || entries.length > 0 || bookName.trim()) {
      patch.character_book = { name: bookName, entries };
    }
    if (sidecar.send('character.update', { character_id: characterId, patch })) {
      onClose();
    }
  }

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <section className="inspector editor-modal" role="dialog" aria-modal="true" aria-label="Character editor" onClick={e => e.stopPropagation()}>
        <div className="modal-title">
          <div>
            <span className="eyebrow">SILLYTAVERN CARD V2/V3</span>
            <h2>Edit {name || 'Character'}</h2>
          </div>
          <button type="button" aria-label="Close character editor" onClick={onClose}>×</button>
        </div>
        <p className="muted">All unknown card extensions and custom fields are preserved round-trip.</p>
        <form onSubmit={save}>
          <div className="form-grid">
            <label>Name<input required value={name} onChange={e => setName(e.target.value)}/></label>
            <label>Creator<input value={creator} onChange={e => setCreator(e.target.value)}/></label>
            <label>Version<input value={version} onChange={e => setVersion(e.target.value)}/></label>
            <label>Tags (comma-separated)<input value={tagsText} onChange={e => setTagsText(e.target.value)}/></label>
          </div>
          <label>Description<textarea rows={4} value={description} onChange={e => setDescription(e.target.value)}/></label>
          <div className="form-grid">
            <label>Personality<textarea rows={3} value={personality} onChange={e => setPersonality(e.target.value)}/></label>
            <label>Scenario<textarea rows={3} value={scenario} onChange={e => setScenario(e.target.value)}/></label>
          </div>
          <label>First message<textarea rows={3} value={firstMes} onChange={e => setFirstMes(e.target.value)}/></label>

          <fieldset>
            <legend>Alternate greetings ({altGreetings.length})</legend>
            {altGreetings.map((g, i) => (
              <div key={i} className="inline-row">
                <textarea rows={2} value={g} onChange={e => setAltGreetings(prev => prev.map((v, idx) => idx === i ? e.target.value : v))}/>
                <button type="button" onClick={() => setAltGreetings(prev => prev.filter((_, idx) => idx !== i))}>Remove</button>
              </div>
            ))}
            <button type="button" onClick={() => setAltGreetings(prev => [...prev, ''])}>＋ Add greeting</button>
          </fieldset>

          <label>Example dialogue (&lt;START&gt; blocks)<textarea rows={3} value={mesExample} onChange={e => setMesExample(e.target.value)}/></label>
          <div className="form-grid">
            <label>Card system prompt override<textarea rows={2} value={systemPrompt} onChange={e => setSystemPrompt(e.target.value)} placeholder="Optional ({{original}} supported)"/></label>
            <label>Card post-history instructions<textarea rows={2} value={postHistory} onChange={e => setPostHistory(e.target.value)} placeholder="Optional ({{original}} supported)"/></label>
          </div>

          <fieldset>
            <legend>Character&apos;s Note (depth prompt) &amp; metadata</legend>
            <label>Depth prompt<textarea rows={2} value={dpText} onChange={e => setDpText(e.target.value)}/></label>
            <div className="form-grid sampling">
              <label>Depth<input type="number" min={0} max={100} value={dpDepth} onChange={e => setDpDepth(Number(e.target.value))}/></label>
              <label>Role<select value={dpRole} onChange={e => setDpRole(e.target.value)}><option value="system">system</option><option value="user">user</option><option value="assistant">assistant</option></select></label>
              <label>Talkativeness<input type="number" min={0} max={1} step={0.05} value={talkativeness} onChange={e => setTalkativeness(Number(e.target.value))}/></label>
            </div>
            <label className="checkbox-label"><input type="checkbox" checked={fav} onChange={e => setFav(e.target.checked)}/>Favorite character</label>
            <label>Creator notes<textarea rows={2} value={creatorNotes} onChange={e => setCreatorNotes(e.target.value)}/></label>
          </fieldset>

          <fieldset>
            <legend>Embedded Character Lorebook ({entries.length} entries)</legend>
            <label>Book name<input value={bookName} onChange={e => setBookName(e.target.value)} placeholder="Character lorebook"/></label>
            {entries.map((entry, idx) => (
              <div key={idx} className="subcard">
                <div className="subcard-head">
                  <label className="checkbox-label"><input type="checkbox" checked={entry.enabled !== false} onChange={e => setEntries(prev => prev.map((it, i) => i === idx ? { ...it, enabled: e.target.checked } : it))}/>Enabled</label>
                  <label className="checkbox-label"><input type="checkbox" checked={Boolean(entry.constant)} onChange={e => setEntries(prev => prev.map((it, i) => i === idx ? { ...it, constant: e.target.checked } : it))}/>Constant</label>
                  <button type="button" onClick={() => setEntries(prev => prev.filter((_, i) => i !== idx))}>Delete</button>
                </div>
                <div className="form-grid">
                  <label>Keys (comma-separated)<input value={(entry.keys ?? []).join(', ')} onChange={e => setEntries(prev => prev.map((it, i) => i === idx ? { ...it, keys: e.target.value.split(',').map(s => s.trim()).filter(Boolean) } : it))}/></label>
                  <label>Comment / Title<input value={entry.comment ?? ''} onChange={e => setEntries(prev => prev.map((it, i) => i === idx ? { ...it, comment: e.target.value } : it))}/></label>
                </div>
                <label>Content<textarea rows={2} value={entry.content ?? ''} onChange={e => setEntries(prev => prev.map((it, i) => i === idx ? { ...it, content: e.target.value } : it))}/></label>
              </div>
            ))}
            <button type="button" onClick={() => setEntries(prev => [...prev, { id: prev.length, comment: '', keys: [], secondary_keys: [], content: '', enabled: true, constant: false, selective: false, insertion_order: 100, position: 'before_char', use_regex: false, extensions: {} }])}>＋ Add character lore entry</button>
          </fieldset>

          <div className="modal-actions">
            <button type="button" onClick={onClose}>Cancel</button>
            <button className="primary" type="submit" disabled={!ready || !name.trim()}>Save character</button>
          </div>
        </form>
      </section>
    </div>
  );
}
