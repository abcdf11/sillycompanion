import { useRef, useState } from 'react';
import { sidecar } from '../lib/sidecar';
import { useApp } from '../lib/store';
import type { LorebookDetail } from '../protocol';

interface LoreEntryDraft {
  uid: number | string;
  comment: string;
  keys: string[];
  secondary_keys: string[];
  content: string;
  enabled: boolean;
  constant: boolean;
  selective: boolean;
  selectiveLogic: number;
  insertion_order: number;
  position: number;
  depth: number;
  role: number;
  probability: number;
  use_regex: boolean;
  ignoreBudget: boolean;
  preventRecursion: boolean;
  excludeRecursion: boolean;
  sticky: number;
  cooldown: number;
  delay: number;
}

function normalizeDraftEntries(book: Record<string, unknown>): LoreEntryDraft[] {
  const raw = book.entries;
  const arr = Array.isArray(raw) ? raw : raw && typeof raw === 'object' ? Object.values(raw as Record<string, unknown>) : [];
  return arr.filter((x): x is Record<string, unknown> => Boolean(x && typeof x === 'object')).map((e, i) => {
    const ext = (e.extensions && typeof e.extensions === 'object' ? e.extensions : {}) as Record<string, unknown>;
    const keysRaw = e.keys ?? e.key ?? [];
    const secRaw = e.secondary_keys ?? e.keysecondary ?? [];
    return {
      uid: (e.uid ?? e.id ?? i) as number | string,
      comment: String(e.comment ?? e.name ?? ''),
      keys: Array.isArray(keysRaw) ? keysRaw.map(String) : String(keysRaw).split(',').map(s => s.trim()).filter(Boolean),
      secondary_keys: Array.isArray(secRaw) ? secRaw.map(String) : String(secRaw).split(',').map(s => s.trim()).filter(Boolean),
      content: String(e.content ?? ''),
      enabled: e.disable !== undefined ? !e.disable : e.enabled !== false,
      constant: Boolean(e.constant),
      selective: Boolean(e.selective ?? (Array.isArray(secRaw) && secRaw.length > 0)),
      selectiveLogic: Number(e.selectiveLogic ?? ext.selective_logic ?? 0),
      insertion_order: Number(e.insertion_order ?? e.order ?? 100),
      position: typeof e.position === 'number' ? e.position : e.position === 'after_char' ? 1 : Number(ext.position ?? 0),
      depth: Number(e.depth ?? ext.depth ?? 4),
      role: Number(e.role ?? ext.role ?? 0),
      probability: Number(e.probability ?? ext.probability ?? 100),
      use_regex: Boolean(e.use_regex),
      ignoreBudget: Boolean(e.ignoreBudget ?? ext.ignore_budget),
      preventRecursion: Boolean(e.preventRecursion ?? ext.prevent_recursion),
      excludeRecursion: Boolean(e.excludeRecursion ?? ext.exclude_recursion),
      sticky: Number(e.sticky ?? ext.sticky ?? 0),
      cooldown: Number(e.cooldown ?? ext.cooldown ?? 0),
      delay: Number(e.delay ?? ext.delay ?? 0),
    };
  });
}

export function LorebooksPanel({ ready }: { ready: boolean }) {
  const snapshot = useApp(s => s.snapshot);
  const activeBook = useApp(s => s.activeLorebook);
  const clearActive = useApp(s => s.clearActiveLorebook);
  const fileRef = useRef<HTMLInputElement>(null);
  const books = snapshot?.lorebooks ?? [];

  function createBook() {
    sidecar.send('lorebook.save', { name: 'New Lorebook', enabled: true, book: { entries: [] } });
  }

  async function importJson(file: File) {
    const raw = JSON.parse(await file.text()) as Record<string, unknown>;
    const name = String(raw.name ?? file.name.replace(/\.json$/i, '')) || 'Imported Lorebook';
    sidecar.send('lorebook.save', { name, enabled: true, book: raw });
  }

  return (
    <section className="settings-content">
      <div className="section-heading">
        <div>
          <h2>World Info &amp; Lorebooks.</h2>
          <p className="muted">Keyword, regex, secondary logic, recursion, timed effects, and token-budgeted context injection.</p>
        </div>
        <div className="toolbar">
          <button disabled={!ready} onClick={() => fileRef.current?.click()}>＋ Import JSON</button>
          <button className="primary" disabled={!ready} onClick={createBook}>＋ New lorebook</button>
          <input ref={fileRef} type="file" accept=".json" hidden onChange={e => { const f = e.target.files?.[0]; if (f) void importJson(f).catch(err => useApp.getState().setError(String(err))); e.currentTarget.value = ''; }}/>
        </div>
      </div>

      <div className="lorebook-layout">
        <aside className="lorebook-list">
          {books.map(lb => (
            <div key={lb.id} className={`lorebook-item ${activeBook?.id === lb.id ? 'selected' : ''}`}>
              <button type="button" className="lorebook-select" onClick={() => sidecar.send('lorebook.get', { lorebook_id: lb.id })}>
                <strong>{lb.name}</strong>
                <span>{lb.enabled ? 'Active' : 'Disabled'} · {lb.entry_count} entries</span>
              </button>
              <button type="button" aria-label={`Delete ${lb.name}`} disabled={!ready} onClick={() => { if (activeBook?.id === lb.id) clearActive(); sidecar.send('lorebook.delete', { lorebook_id: lb.id }); }}>×</button>
            </div>
          ))}
          {!books.length && <p className="muted">No global lorebooks yet. Character cards with embedded lorebooks still activate automatically.</p>}
        </aside>

        <div className="lorebook-detail">
          {activeBook ? <LorebookEditor key={`${activeBook.id}-${activeBook.updated_at}`} lorebook={activeBook} ready={ready}/> : <div className="empty-state"><p>Select a lorebook on the left or create a new one to edit its World Info entries.</p></div>}
        </div>
      </div>
    </section>
  );
}

function LorebookEditor({ lorebook, ready }: { lorebook: LorebookDetail; ready: boolean }) {
  const [name, setName] = useState(lorebook.name);
  const [enabled, setEnabled] = useState(lorebook.enabled);
  const [entries, setEntries] = useState<LoreEntryDraft[]>(() => normalizeDraftEntries(lorebook.book));
  const [notice, setNotice] = useState('');

  function save(e: React.FormEvent) {
    e.preventDefault();
    if (sidecar.send('lorebook.save', { lorebook_id: lorebook.id, name: name.trim() || 'Lorebook', enabled, book: { ...lorebook.book, name, entries } })) {
      setNotice('Saved.');
    }
  }

  function updateEntry(idx: number, patch: Partial<LoreEntryDraft>) {
    setEntries(prev => prev.map((item, i) => i === idx ? { ...item, ...patch } : item));
    setNotice('');
  }

  return (
    <form onSubmit={save}>
      <div className="form-grid">
        <label>Lorebook name<input value={name} onChange={e => { setName(e.target.value); setNotice(''); }}/></label>
        <div className="lorebook-actions">
          <label className="checkbox-label"><input type="checkbox" checked={enabled} onChange={e => { setEnabled(e.target.checked); setNotice(''); }}/>Enabled globally</label>
          <button className="primary" type="submit" disabled={!ready}>Save lorebook</button>
        </div>
      </div>
      {notice && <p role="status" className="muted">{notice}</p>}

      {entries.map((entry, idx) => (
        <div key={idx} className="subcard">
          <div className="subcard-head">
            <strong>#{idx + 1} {entry.comment || entry.keys.join(', ') || 'Untitled entry'}</strong>
            <div className="toolbar">
              <label className="checkbox-label"><input type="checkbox" checked={entry.enabled} onChange={e => updateEntry(idx, { enabled: e.target.checked })}/>On</label>
              <label className="checkbox-label"><input type="checkbox" checked={entry.constant} onChange={e => updateEntry(idx, { constant: e.target.checked })}/>Constant</label>
              <label className="checkbox-label"><input type="checkbox" checked={entry.use_regex} onChange={e => updateEntry(idx, { use_regex: e.target.checked })}/>Regex</label>
              <button type="button" onClick={() => setEntries(prev => prev.filter((_, i) => i !== idx))}>Remove</button>
            </div>
          </div>
          <div className="form-grid">
            <label>Primary keys<input value={entry.keys.join(', ')} onChange={e => updateEntry(idx, { keys: e.target.value.split(',').map(s => s.trim()).filter(Boolean) })} placeholder="dragon, /fire\s+breath/i"/></label>
            <label>Secondary keys<input value={entry.secondary_keys.join(', ')} onChange={e => updateEntry(idx, { secondary_keys: e.target.value.split(',').map(s => s.trim()).filter(Boolean), selective: true })} placeholder="Optional filter keys"/></label>
          </div>
          <div className="form-grid sampling">
            <label>Secondary logic<select value={entry.selectiveLogic} onChange={e => updateEntry(idx, { selectiveLogic: Number(e.target.value) })}><option value={0}>AND ANY</option><option value={1}>NOT ALL</option><option value={2}>NOT ANY</option><option value={3}>AND ALL</option></select></label>
            <label>Position<select value={entry.position} onChange={e => updateEntry(idx, { position: Number(e.target.value) })}><option value={0}>Before Char</option><option value={1}>After Char</option><option value={2}>AN Top</option><option value={3}>AN Bottom</option><option value={4}>At Depth</option><option value={5}>Examples Top</option><option value={6}>Examples Bottom</option></select></label>
            <label>Order (priority)<input type="number" value={entry.insertion_order} onChange={e => updateEntry(idx, { insertion_order: Number(e.target.value) })}/></label>
            <label>Depth<input type="number" min={0} value={entry.depth} onChange={e => updateEntry(idx, { depth: Number(e.target.value) })}/></label>
            <label>Role<select value={entry.role} onChange={e => updateEntry(idx, { role: Number(e.target.value) })}><option value={0}>system</option><option value={1}>user</option><option value={2}>assistant</option></select></label>
            <label>Probability %<input type="number" min={0} max={100} value={entry.probability} onChange={e => updateEntry(idx, { probability: Number(e.target.value) })}/></label>
            <label>Sticky turns<input type="number" min={0} value={entry.sticky} onChange={e => updateEntry(idx, { sticky: Number(e.target.value) })}/></label>
            <label>Cooldown turns<input type="number" min={0} value={entry.cooldown} onChange={e => updateEntry(idx, { cooldown: Number(e.target.value) })}/></label>
            <label>Delay turns<input type="number" min={0} value={entry.delay} onChange={e => updateEntry(idx, { delay: Number(e.target.value) })}/></label>
          </div>
          <div className="subcard-head">
            <label className="checkbox-label"><input type="checkbox" checked={entry.ignoreBudget} onChange={e => updateEntry(idx, { ignoreBudget: e.target.checked })}/>Ignore budget</label>
            <label className="checkbox-label"><input type="checkbox" checked={entry.preventRecursion} onChange={e => updateEntry(idx, { preventRecursion: e.target.checked })}/>Prevent recursion</label>
            <label className="checkbox-label"><input type="checkbox" checked={entry.excludeRecursion} onChange={e => updateEntry(idx, { excludeRecursion: e.target.checked })}/>Exclude recursion</label>
          </div>
          <label>Comment<input value={entry.comment} onChange={e => updateEntry(idx, { comment: e.target.value })}/></label>
          <label>Content<textarea rows={3} value={entry.content} onChange={e => updateEntry(idx, { content: e.target.value })}/></label>
        </div>
      ))}

      <button type="button" onClick={() => setEntries(prev => [...prev, { uid: Date.now(), comment: '', keys: [], secondary_keys: [], content: '', enabled: true, constant: false, selective: false, selectiveLogic: 0, insertion_order: 100, position: 0, depth: 4, role: 0, probability: 100, use_regex: false, ignoreBudget: false, preventRecursion: false, excludeRecursion: false, sticky: 0, cooldown: 0, delay: 0 }])}>＋ Add entry</button>
    </form>
  );
}
