import { useEffect, useRef, useState } from 'react';
import type { SpriteAnimationClip } from '../avatar/types';
import { sidecar } from '../lib/sidecar';
import { useApp } from '../lib/store';

const CLIP_KEYS = ['IDLE', 'HAPPY', 'SMUG', 'THINKING', 'CHAOTIC', 'DEADPAN', 'WALK', 'SIT', 'JUMP', 'WAVE', 'NOD'] as const;

async function fileToBase64(file: File): Promise<string> {
  const bytes = new Uint8Array(await file.arrayBuffer());
  let binary = '';
  for (let i = 0; i < bytes.length; i += 8192) {
    binary += String.fromCharCode(...bytes.subarray(i, i + 8192));
  }
  return btoa(binary);
}

export function AvatarPacksPanel({ ready }: { ready: boolean }) {
  const snapshot = useApp(s => s.snapshot);
  const packs = snapshot?.avatar_packs ?? [];
  const activeId = snapshot?.settings.avatar_pack_id ?? 'default-layered';

  // Sprite sheet builder state
  const [spriteName, setSpriteName] = useState('');
  const [columns, setColumns] = useState(4);
  const [rows, setRows] = useState(2);
  const [scale, setScale] = useState(1);
  const [spriteFile, setSpriteFile] = useState<File | null>(null);
  const [previewUrl, setPreviewUrl] = useState('');
  const [activeClip, setActiveClip] = useState<string>('IDLE');
  const [clips, setClips] = useState<Record<string, SpriteAnimationClip>>({
    IDLE: { frames: [0], fps: 4, loop: true },
  });

  // Live2D / VRM importer state
  const [modelKind, setModelKind] = useState<'live2d' | 'vrm'>('vrm');
  const [modelName, setModelName] = useState('');
  const [modelFile, setModelFile] = useState<File | null>(null);
  const [modelScale, setModelScale] = useState(1);

  const previewCanvasRef = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    if (!spriteFile) {
      setPreviewUrl('');
      return;
    }
    const url = URL.createObjectURL(spriteFile);
    setPreviewUrl(url);
    return () => URL.revokeObjectURL(url);
  }, [spriteFile]);

  // Animate the currently selected sprite clip in the preview canvas
  useEffect(() => {
    const canvas = previewCanvasRef.current;
    if (!canvas || !previewUrl) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    let disposed = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const img = new Image();
    img.onload = () => {
      if (disposed) return;
      const clip = clips[activeClip] ?? { frames: [0], fps: 4, loop: true };
      let cursor = 0;
      const draw = () => {
        if (disposed) return;
        const idx = clip.frames[cursor] ?? 0;
        const fw = img.width / Math.max(1, columns);
        const fh = img.height / Math.max(1, rows);
        const r = Math.min(120 / fw, 120 / fh);
        ctx.clearRect(0, 0, 128, 128);
        ctx.drawImage(
          img,
          (idx % columns) * fw,
          Math.floor(idx / columns) * fh,
          fw,
          fh,
          (128 - fw * r) / 2,
          (128 - fh * r) / 2,
          fw * r,
          fh * r,
        );
        cursor = (cursor + 1) % clip.frames.length;
        if (clip.frames.length > 1) {
          timer = setTimeout(draw, 1000 / Math.max(1, Math.min(24, clip.fps)));
        }
      };
      draw();
    };
    img.src = previewUrl;
    return () => {
      disposed = true;
      if (timer) clearTimeout(timer);
    };
  }, [previewUrl, columns, rows, clips, activeClip]);

  const currentClip = clips[activeClip] ?? { frames: [0], fps: 6, loop: true };

  function toggleFrame(cellIndex: number) {
    setClips(prev => {
      const cur = prev[activeClip] ?? { frames: [], fps: 6, loop: true };
      const exists = cur.frames.includes(cellIndex);
      const nextFrames = exists
        ? cur.frames.filter(f => f !== cellIndex)
        : [...cur.frames, cellIndex];
      if (nextFrames.length === 0) return prev;
      return { ...prev, [activeClip]: { ...cur, frames: nextFrames } };
    });
  }

  async function saveSpritePack(e: React.FormEvent) {
    e.preventDefault();
    if (!spriteFile || !spriteName.trim()) return;
    const b64 = await fileToBase64(spriteFile);
    sidecar.send('avatar.save_pack', {
      manifest: {
        name: spriteName.trim(),
        kind: 'sprite',
        scale,
        columns,
        rows,
        animations: clips,
      },
      asset_filename: spriteFile.name,
      asset_base64: b64,
    });
    setSpriteName('');
  }

  async function saveModelPack(e: React.FormEvent) {
    e.preventDefault();
    if (!modelFile || !modelName.trim()) return;
    const b64 = await fileToBase64(modelFile);
    sidecar.send('avatar.save_pack', {
      manifest: {
        name: modelName.trim(),
        kind: modelKind,
        scale: modelScale,
      },
      asset_filename: modelFile.name,
      asset_base64: b64,
    });
    setModelName('');
    setModelFile(null);
  }

  const totalCells = Math.max(1, Math.min(64, columns * rows));

  return (
    <section className="settings-content">
      <div className="section-heading">
        <div>
          <h2>Avatar renderers &amp; packs.</h2>
          <p className="muted">Switch between the layered rig, custom sprite sheets, or lazy-loaded Live2D and 3D VRM models.</p>
        </div>
      </div>

      <fieldset>
        <legend>Installed packs ({packs.length})</legend>
        <div className="character-grid">
          {packs.map(pack => {
            const isActive = pack.id === activeId;
            return (
              <article key={pack.id} className={`character-card ${isActive ? 'active' : ''}`}>
                <div className="character-info">
                  <span className="eyebrow">{pack.kind.toUpperCase()} {isActive ? '· ACTIVE' : ''}</span>
                  <h3>{pack.name}</h3>
                  <p className="muted">{pack.author ? `by ${pack.author} · ` : ''}scale {pack.scale}x</p>
                  <div className="character-controls">
                    <button className={isActive ? '' : 'primary'} disabled={!ready || isActive} onClick={() => sidecar.send('settings.update', { patch: { avatar_pack_id: pack.id } })}>
                      {isActive ? 'Active' : 'Use pack'}
                    </button>
                    {!pack.builtin && (
                      <button disabled={!ready} onClick={() => sidecar.send('avatar.delete_pack', { pack_id: pack.id })}>
                        Delete
                      </button>
                    )}
                  </div>
                </div>
              </article>
            );
          })}
        </div>
      </fieldset>

      <form onSubmit={e => void saveSpritePack(e)}>
        <fieldset>
          <legend>Sprite sheet pack builder &amp; frame picker</legend>
          <div className="form-grid">
            <label>Pack name<input required value={spriteName} onChange={e => setSpriteName(e.target.value)} placeholder="Cozy Chibi Sprite"/></label>
            <label>Sprite sheet image (PNG / WebP)<input required type="file" accept=".png,.webp" onChange={e => setSpriteFile(e.target.files?.[0] ?? null)}/></label>
          </div>
          <div className="form-grid sampling">
            <label>Columns<input type="number" min={1} max={16} value={columns} onChange={e => setColumns(Math.max(1, Number(e.target.value)))}/></label>
            <label>Rows<input type="number" min={1} max={16} value={rows} onChange={e => setRows(Math.max(1, Number(e.target.value)))}/></label>
            <label>Scale<input type="number" min={0.25} max={2.5} step={0.05} value={scale} onChange={e => setScale(Number(e.target.value))}/></label>
          </div>

          <div className="form-grid sampling">
            <label>Editing clip<select value={activeClip} onChange={e => setActiveClip(e.target.value)}>
              {CLIP_KEYS.map(k => <option key={k} value={k}>{k}{clips[k] ? ` (${clips[k].frames.join(',')})` : ''}</option>)}
            </select></label>
            <label>FPS<input type="number" min={1} max={24} value={currentClip.fps} onChange={e => setClips(prev => ({ ...prev, [activeClip]: { ...currentClip, fps: Number(e.target.value) } }))}/></label>
            <label className="checkbox-label"><input type="checkbox" checked={currentClip.loop} onChange={e => setClips(prev => ({ ...prev, [activeClip]: { ...currentClip, loop: e.target.checked } }))}/>Loop clip</label>
          </div>

          {previewUrl && (
            <div className="sprite-picker-wrap">
              <div className="sprite-grid" style={{ gridTemplateColumns: `repeat(${columns}, minmax(38px, 1fr))` }}>
                {Array.from({ length: totalCells }, (_, idx) => {
                  const selected = currentClip.frames.includes(idx);
                  return (
                    <button key={idx} type="button" className={`sprite-cell ${selected ? 'selected' : ''}`} onClick={() => toggleFrame(idx)}>
                      #{idx}
                    </button>
                  );
                })}
              </div>
              <canvas ref={previewCanvasRef} width={128} height={128} className="sprite-preview" aria-label="Sprite clip preview"/>
            </div>
          )}
          <div className="modal-actions">
            <button className="primary" type="submit" disabled={!ready || !spriteFile || !spriteName.trim()}>Save sprite pack</button>
          </div>
        </fieldset>
      </form>

      <form onSubmit={e => void saveModelPack(e)}>
        <fieldset>
          <legend>Import Live2D (.model3.json) or 3D VRM (.vrm / .glb)</legend>
          <p className="muted">Live2D and 3D VRM renderers are lazy-loaded only while active so text/2D idle overhead stays near zero.</p>
          <div className="form-grid">
            <label>Pack name<input required value={modelName} onChange={e => setModelName(e.target.value)} placeholder="My VRM / Live2D model"/></label>
            <label>Renderer kind<select value={modelKind} onChange={e => setModelKind(e.target.value as 'live2d' | 'vrm')}>
              <option value="vrm">3D VRM / GLB (WebGL2)</option>
              <option value="live2d">Live2D Cubism (.model3.json)</option>
            </select></label>
            <label>Model file<input required type="file" accept={modelKind === 'vrm' ? '.vrm,.glb' : '.json'} onChange={e => setModelFile(e.target.files?.[0] ?? null)}/></label>
            <label>Scale<input type="number" min={0.25} max={2.5} step={0.05} value={modelScale} onChange={e => setModelScale(Number(e.target.value))}/></label>
          </div>
          <div className="modal-actions">
            <button className="primary" type="submit" disabled={!ready || !modelFile || !modelName.trim()}>Save model pack</button>
          </div>
        </fieldset>
      </form>
    </section>
  );
}
