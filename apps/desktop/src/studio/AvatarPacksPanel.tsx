import { useEffect, useMemo, useRef, useState } from 'react';
import { AvatarRenderer, type AvatarDefinition, type AvatarMotion, type SpriteAnimationClip } from '../avatar/AvatarRenderer';
import { sidecar } from '../lib/sidecar';
import { useApp } from '../lib/store';

/** The Studio preview has no click-through window, so its hit mask is unused. */
const ignorePreviewMask = () => {};

const CLIP_KEYS = ['IDLE', 'HAPPY', 'SMUG', 'THINKING', 'CHAOTIC', 'DEADPAN', 'WALK', 'SIT', 'JUMP', 'WAVE', 'NOD'] as const;
const EMOTION_MAP_KEYS = ['HAPPY', 'SMUG', 'THINKING', 'CHAOTIC', 'DEADPAN', 'SAD', 'ANGRY', 'SHY', 'SURPRISED'] as const;
const ACTION_MAP_KEYS = ['PAT', 'POKE', 'WAVE', 'NOD', 'JUMP', 'IDLE'] as const;

const CRC_TABLE = (() => {
  const table = new Uint32Array(256);
  for (let i = 0; i < 256; i++) {
    let c = i;
    for (let k = 0; k < 8; k++) c = (c & 1) !== 0 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    table[i] = c >>> 0;
  }
  return table;
})();

function crc32(bytes: Uint8Array): number {
  let c = 0xffffffff;
  for (let i = 0; i < bytes.length; i++) c = CRC_TABLE[(c ^ bytes[i]) & 0xff] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

/** Build an uncompressed STORE (.zip) archive from in-memory files for fast HTTP upload. */
function buildStoreZip(entries: Array<{ path: string; bytes: Uint8Array }>): Blob {
  const encoder = new TextEncoder();
  const prepared = entries.map(entry => {
    const nameBytes = encoder.encode(entry.path.replace(/\\/g, '/').replace(/^\/+/, ''));
    return { nameBytes, bytes: entry.bytes, crc: crc32(entry.bytes) };
  });

  let localTotal = 0;
  let cdTotal = 0;
  for (const item of prepared) {
    localTotal += 30 + item.nameBytes.length + item.bytes.length;
    cdTotal += 46 + item.nameBytes.length;
  }

  const out = new Uint8Array(new ArrayBuffer(localTotal + cdTotal + 22));
  const view = new DataView(out.buffer);
  let pos = 0;
  const offsets: number[] = [];

  for (const item of prepared) {
    offsets.push(pos);
    view.setUint32(pos, 0x04034b50, true);
    view.setUint16(pos + 4, 20, true);
    view.setUint16(pos + 6, 0x0800, true);
    view.setUint16(pos + 8, 0, true);
    view.setUint16(pos + 10, 0, true);
    view.setUint16(pos + 12, 0x5421, true);
    view.setUint32(pos + 14, item.crc, true);
    view.setUint32(pos + 18, item.bytes.length, true);
    view.setUint32(pos + 22, item.bytes.length, true);
    view.setUint16(pos + 26, item.nameBytes.length, true);
    view.setUint16(pos + 28, 0, true);
    out.set(item.nameBytes, pos + 30);
    out.set(item.bytes, pos + 30 + item.nameBytes.length);
    pos += 30 + item.nameBytes.length + item.bytes.length;
  }

  const cdOffset = pos;
  for (let i = 0; i < prepared.length; i++) {
    const item = prepared[i];
    view.setUint32(pos, 0x02014b50, true);
    view.setUint16(pos + 4, 20, true);
    view.setUint16(pos + 6, 20, true);
    view.setUint16(pos + 8, 0x0800, true);
    view.setUint16(pos + 10, 0, true);
    view.setUint16(pos + 12, 0, true);
    view.setUint16(pos + 14, 0x5421, true);
    view.setUint32(pos + 16, item.crc, true);
    view.setUint32(pos + 20, item.bytes.length, true);
    view.setUint32(pos + 24, item.bytes.length, true);
    view.setUint16(pos + 28, item.nameBytes.length, true);
    view.setUint16(pos + 30, 0, true);
    view.setUint16(pos + 32, 0, true);
    view.setUint16(pos + 34, 0, true);
    view.setUint16(pos + 36, 0, true);
    view.setUint32(pos + 38, 0, true);
    view.setUint32(pos + 42, offsets[i], true);
    out.set(item.nameBytes, pos + 46);
    pos += 46 + item.nameBytes.length;
  }

  view.setUint32(pos, 0x06054b50, true);
  view.setUint16(pos + 4, 0, true);
  view.setUint16(pos + 6, 0, true);
  view.setUint16(pos + 8, prepared.length, true);
  view.setUint16(pos + 10, prepared.length, true);
  view.setUint32(pos + 12, pos - cdOffset, true);
  view.setUint32(pos + 16, cdOffset, true);
  view.setUint16(pos + 20, 0, true);

  return new Blob([out.buffer], { type: 'application/zip' });
}

async function fileToBase64(file: File): Promise<string> {
  const bytes = new Uint8Array(await file.arrayBuffer());
  let binary = '';
  for (let i = 0; i < bytes.length; i += 8192) {
    binary += String.fromCharCode(...bytes.subarray(i, i + 8192));
  }
  return btoa(binary);
}

function isJunkRelPath(relPath: string): boolean {
  const parts = relPath.replace(/\\/g, '/').split('/').filter(Boolean);
  return parts.some(p => p === '__MACOSX' || p === '.DS_Store' || p === 'Thumbs.db' || p.startsWith('._'));
}

export function AvatarPacksPanel({ ready }: { ready: boolean }) {
  const snapshot = useApp(s => s.snapshot);
  const packs = snapshot?.avatar_packs ?? [];
  const activeId = snapshot?.settings.avatar_pack_id ?? 'default-layered';
  const cubismInstalled = Boolean(snapshot?.cubism_core_installed);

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
  const [modelKind, setModelKind] = useState<'live2d' | 'vrm'>('live2d');
  const [modelName, setModelName] = useState('');
  const [modelFile, setModelFile] = useState<File | null>(null);
  const [modelZip, setModelZip] = useState<File | null>(null);
  const [modelFolderFiles, setModelFolderFiles] = useState<File[]>([]);
  const [modelScale, setModelScale] = useState(1);
  const [importingModel, setImportingModel] = useState(false);

  // Live preview & tuning state
  const [tunePackId, setTunePackId] = useState<string>(activeId);
  const [tuneScale, setTuneScale] = useState(1);
  const [tuneOffsetY, setTuneOffsetY] = useState(0);
  const [tuneCameraDist, setTuneCameraDist] = useState(1.65);
  const [tuneCameraY, setTuneCameraY] = useState(1.15);
  const [tuneMouthParam, setTuneMouthParam] = useState('ParamMouthOpenY');
  const [tuneBlinkParam, setTuneBlinkParam] = useState('ParamEyeLOpen');
  const [tuneExpressions, setTuneExpressions] = useState<Record<string, string>>({});
  const [tuneMotions, setTuneMotions] = useState<Record<string, string>>({});
  const [testEmotion, setTestEmotion] = useState('NEUTRAL');
  const [testAction, setTestAction] = useState<{ name: string; sequence: number }>({ name: 'IDLE', sequence: 0 });
  const [testSpeaking, setTestSpeaking] = useState(false);
  const previewMotion = useRef<AvatarMotion>({ x: 0, y: 0, walking: false, amplitude: 0, perched: false, surface: 'floor' });

  const previewCanvasRef = useRef<HTMLCanvasElement>(null);
  const vrmInputRef = useRef<HTMLInputElement>(null);
  const zipInputRef = useRef<HTMLInputElement>(null);
  const folderInputRef = useRef<HTMLInputElement>(null);
  const cubismInputRef = useRef<HTMLInputElement>(null);

  const selectedTunePack = packs.find(p => p.id === tunePackId) ?? packs.find(p => p.id === activeId) ?? packs[0];

  useEffect(() => {
    if (!selectedTunePack) return;
    setTunePackId(selectedTunePack.id);
    setTuneScale(selectedTunePack.scale ?? 1);
    setTuneOffsetY(selectedTunePack.offset_y ?? 0);
    setTuneCameraDist(selectedTunePack.camera_distance ?? 1.65);
    setTuneCameraY(selectedTunePack.camera_y ?? 1.15);
    setTuneMouthParam(selectedTunePack.mouth_param || 'ParamMouthOpenY');
    setTuneBlinkParam(selectedTunePack.blink_param || 'ParamEyeLOpen');
    setTuneExpressions(selectedTunePack.expressions ?? {});
    setTuneMotions(selectedTunePack.motions ?? {});
  }, [selectedTunePack?.id]);

  useEffect(() => {
    if (!testSpeaking) {
      previewMotion.current.amplitude = 0;
      previewMotion.current.viseme = 'sil';
      return;
    }
    let phase = 0;
    const timer = setInterval(() => {
      phase += 0.35;
      const amp = 0.25 + Math.abs(Math.sin(phase)) * 0.65;
      previewMotion.current.amplitude = amp;
      previewMotion.current.viseme = amp > 0.55 ? 'aa' : 'ih';
    }, 80);
    return () => clearInterval(timer);
  }, [testSpeaking]);

  const previewDefinition = useMemo<AvatarDefinition | null>(() => {
    if (!selectedTunePack) return null;
    if (selectedTunePack.kind === 'layered') {
      return { kind: 'layered', baseUrl: selectedTunePack.source || '/rig', scale: tuneScale, offsetY: tuneOffsetY };
    }
    if (selectedTunePack.kind === 'sprite' && selectedTunePack.source) {
      return {
        kind: 'sprite',
        source: selectedTunePack.source.startsWith('/') ? selectedTunePack.source : sidecar.avatarPackUrl(selectedTunePack.id, selectedTunePack.source),
        columns: selectedTunePack.columns,
        rows: selectedTunePack.rows,
        animations: selectedTunePack.animations,
        scale: tuneScale,
        offsetY: tuneOffsetY,
      };
    }
    if (selectedTunePack.kind === 'live2d' && selectedTunePack.model_url) {
      return {
        kind: 'live2d',
        modelUrl: sidecar.avatarPackUrl(selectedTunePack.id, selectedTunePack.model_url),
        expressions: tuneExpressions,
        motions: tuneMotions,
        mouthParam: tuneMouthParam,
        blinkParam: tuneBlinkParam,
        scale: tuneScale,
        offsetY: tuneOffsetY,
      };
    }
    if (selectedTunePack.kind === 'vrm' && selectedTunePack.model_url) {
      return {
        kind: 'vrm',
        modelUrl: sidecar.avatarPackUrl(selectedTunePack.id, selectedTunePack.model_url),
        expressions: tuneExpressions,
        cameraDistance: tuneCameraDist,
        cameraY: tuneCameraY,
        scale: tuneScale,
        offsetY: tuneOffsetY,
      };
    }
    return { kind: 'layered', baseUrl: '/rig', scale: tuneScale, offsetY: tuneOffsetY };
  }, [selectedTunePack, tuneScale, tuneOffsetY, tuneCameraDist, tuneCameraY, tuneMouthParam, tuneBlinkParam, tuneExpressions, tuneMotions]);

  function saveTuning() {
    if (!selectedTunePack || selectedTunePack.builtin) return;
    const cleanExpr = Object.fromEntries(Object.entries(tuneExpressions).filter(([, v]) => v.trim()));
    const cleanMot = Object.fromEntries(Object.entries(tuneMotions).filter(([, v]) => v.trim()));
    sidecar.send('avatar.save_pack', {
      pack_id: selectedTunePack.id,
      manifest: {
        name: selectedTunePack.name,
        kind: selectedTunePack.kind,
        scale: tuneScale,
        offset_y: tuneOffsetY,
        camera_distance: tuneCameraDist,
        camera_y: tuneCameraY,
        mouth_param: tuneMouthParam.trim() || 'ParamMouthOpenY',
        blink_param: tuneBlinkParam.trim() || 'ParamEyeLOpen',
        expressions: cleanExpr,
        motions: cleanMot,
      },
    });
  }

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
    try {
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
    } catch (err) {
      useApp.getState().setError(String(err));
    }
  }

  async function uploadCubismCore(file: File) {
    try {
      const b64 = await fileToBase64(file);
      sidecar.send('avatar.upload_cubism_core', {
        filename: file.name,
        data_base64: b64,
      });
    } catch (err) {
      useApp.getState().setError(String(err));
    } finally {
      if (cubismInputRef.current) cubismInputRef.current.value = '';
    }
  }

  async function saveModelPack(e: React.FormEvent) {
    e.preventDefault();
    const cleanName = modelName.trim();
    if (!cleanName) return;

    setImportingModel(true);
    try {
      if (modelKind === 'live2d') {
        if (modelZip) {
          await sidecar.importAvatarZip(modelZip, {
            name: cleanName,
            kind: 'live2d',
            scale: modelScale,
          });
        } else if (modelFolderFiles.length > 0) {
          const filtered = modelFolderFiles.filter(
            f => !isJunkRelPath(f.webkitRelativePath || f.name),
          );
          if (filtered.length === 0) {
            throw new Error('Selected Live2D folder contains no usable files.');
          }
          const entries = await Promise.all(
            filtered.map(async file => ({
              path: (file.webkitRelativePath || file.name).replace(/\\/g, '/'),
              bytes: new Uint8Array(await file.arrayBuffer()),
            })),
          );
          const zipBlob = buildStoreZip(entries);
          await sidecar.importAvatarZip(zipBlob, {
            name: cleanName,
            kind: 'live2d',
            scale: modelScale,
          });
        } else {
          return;
        }
        setModelZip(null);
        setModelFolderFiles([]);
        if (zipInputRef.current) zipInputRef.current.value = '';
        if (folderInputRef.current) folderInputRef.current.value = '';
      } else {
        if (!modelFile) return;
        const b64 = await fileToBase64(modelFile);
        sidecar.send('avatar.save_pack', {
          manifest: {
            name: cleanName,
            kind: 'vrm',
            scale: modelScale,
          },
          asset_filename: modelFile.name,
          asset_base64: b64,
        });
        setModelFile(null);
        if (vrmInputRef.current) vrmInputRef.current.value = '';
      }
      setModelName('');
    } catch (err) {
      useApp.getState().setError(err instanceof Error ? err.message : String(err));
    } finally {
      setImportingModel(false);
    }
  }

  const canSubmitModel =
    ready &&
    !importingModel &&
    Boolean(modelName.trim()) &&
    (modelKind === 'vrm' ? Boolean(modelFile) : Boolean(modelZip) || modelFolderFiles.length > 0);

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
                    <button type="button" onClick={() => setTunePackId(pack.id)}>
                      {tunePackId === pack.id ? 'Previewing' : 'Preview / Tune'}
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
          <legend>Import Live2D (.zip / folder) or 3D VRM (.vrm / .glb)</legend>
          <p className="muted">Live2D and 3D VRM renderers are lazy-loaded only while active so text/2D idle overhead stays near zero.</p>

          <div className="subcard" style={{ marginBottom: 12 }}>
            <div className="subcard-head">
              <div>
                <strong>Live2D Cubism Core runtime</strong>{' '}
                <span className="emotion-label">
                  {cubismInstalled ? 'Cubism Core installed' : 'Cubism Core missing (required for Live2D rendering)'}
                </span>
              </div>
            </div>
            <p className="muted" style={{ marginBottom: 8 }}>
              Cubism Core (<code>live2dcubismcore.min.js</code>, from the official Live2D Cubism SDK for Web) cannot be redistributed under MIT. Upload it once here so Live2D models animate with lip-sync and blinking.
            </p>
            <label>
              Upload <code>live2dcubismcore.min.js</code>
              <input
                ref={cubismInputRef}
                type="file"
                accept=".js"
                disabled={!ready}
                onChange={e => {
                  const file = e.target.files?.[0];
                  if (file) void uploadCubismCore(file);
                }}
              />
            </label>
          </div>

          <div className="form-grid">
            <label>Pack name<input required value={modelName} onChange={e => setModelName(e.target.value)} placeholder="My Live2D / VRM model"/></label>
            <label>Renderer kind<select
              value={modelKind}
              onChange={e => {
                const next = e.target.value as 'live2d' | 'vrm';
                setModelKind(next);
                setModelFile(null);
                setModelZip(null);
                setModelFolderFiles([]);
              }}
            >
              <option value="live2d">Live2D Cubism (.zip archive or model folder)</option>
              <option value="vrm">3D VRM / GLB (WebGL2)</option>
            </select></label>
            <label>Scale<input type="number" min={0.25} max={2.5} step={0.05} value={modelScale} onChange={e => setModelScale(Number(e.target.value))}/></label>
          </div>

          {modelKind === 'live2d' ? (
            <div className="form-grid">
              <label>
                Live2D .zip archive (recommended)
                <input
                  ref={zipInputRef}
                  type="file"
                  accept=".zip"
                  onChange={e => {
                    const file = e.target.files?.[0] ?? null;
                    setModelZip(file);
                    if (file) {
                      setModelFolderFiles([]);
                      if (folderInputRef.current) folderInputRef.current.value = '';
                      if (!modelName.trim()) {
                        setModelName(file.name.replace(/\.zip$/i, ''));
                      }
                    }
                  }}
                />
              </label>
              <label>
                OR Live2D model folder ({modelFolderFiles.length > 0 ? `${modelFolderFiles.length} files selected` : 'pick extracted folder'})
                <input
                  ref={folderInputRef}
                  type="file"
                  multiple
                  {...({ webkitdirectory: '', directory: '' } as Record<string, string>)}
                  onChange={e => {
                    const picked = Array.from(e.target.files ?? []);
                    setModelFolderFiles(picked);
                    if (picked.length > 0) {
                      setModelZip(null);
                      if (zipInputRef.current) zipInputRef.current.value = '';
                      const root = (picked[0]?.webkitRelativePath || '').split('/')[0];
                      if (root && !modelName.trim()) {
                        setModelName(root);
                      }
                    }
                  }}
                />
              </label>
            </div>
          ) : (
            <div className="form-grid">
              <label>
                VRM / GLB model file
                <input
                  ref={vrmInputRef}
                  required
                  type="file"
                  accept=".vrm,.glb"
                  onChange={e => {
                    const file = e.target.files?.[0] ?? null;
                    setModelFile(file);
                    if (file && !modelName.trim()) {
                      setModelName(file.name.replace(/\.(vrm|glb)$/i, ''));
                    }
                  }}
                />
              </label>
            </div>
          )}

          <div className="modal-actions">
            <button className="primary" type="submit" disabled={!canSubmitModel}>
              {importingModel ? 'Importing…' : 'Save model pack'}
            </button>
          </div>
        </fieldset>
      </form>

      {selectedTunePack && previewDefinition && (
        <fieldset>
          <legend>Live Preview, Hit-Area &amp; Expression Tuning — {selectedTunePack.name} ({selectedTunePack.kind.toUpperCase()})</legend>
          <div className="avatar-tune-grid">
            <div className="avatar-preview-stage">
              <AvatarRenderer
                key={`preview-${selectedTunePack.id}-${cubismInstalled ? '1' : '0'}`}
                definition={previewDefinition}
                emotion={testEmotion}
                action={testAction.name}
                actionSequence={testAction.sequence}
                idleMotion={true}
                reducedMotion={false}
                speaking={testSpeaking}
                motion={previewMotion}
                onMask={ignorePreviewMask}
              />
            </div>
            <div>
              <div className="subcard-head">
                <strong>Test emotions</strong>
                <label className="checkbox-label">
                  <input type="checkbox" checked={testSpeaking} onChange={e => setTestSpeaking(e.target.checked)}/>
                  Test lip-sync
                </label>
              </div>
              <div className="toolbar" style={{ flexWrap: 'wrap', marginBottom: 12 }}>
                {(['NEUTRAL', ...EMOTION_MAP_KEYS] as const).map(em => (
                  <button key={em} type="button" className={testEmotion === em ? 'primary' : ''} onClick={() => setTestEmotion(em)}>
                    {em.toLowerCase()}
                  </button>
                ))}
              </div>
              <strong style={{ display: 'block', marginBottom: 6 }}>Test hit-areas &amp; actions</strong>
              <div className="toolbar" style={{ flexWrap: 'wrap', marginBottom: 14 }}>
                {ACTION_MAP_KEYS.map(act => (
                  <button key={act} type="button" onClick={() => setTestAction(prev => ({ name: act, sequence: prev.sequence + 1 }))}>
                    {act.toLowerCase()}
                  </button>
                ))}
              </div>

              <div className="form-grid">
                <label>Scale ({tuneScale.toFixed(2)}x)
                  <input type="range" min={0.25} max={2.5} step={0.05} value={tuneScale} onChange={e => setTuneScale(Number(e.target.value))}/>
                </label>
                <label>Vertical offset ({tuneOffsetY} px)
                  <input type="range" min={-240} max={240} step={4} value={tuneOffsetY} onChange={e => setTuneOffsetY(Number(e.target.value))}/>
                </label>
                {selectedTunePack.kind === 'vrm' && (
                  <>
                    <label>Camera distance ({tuneCameraDist.toFixed(2)})
                      <input type="range" min={0.4} max={5.0} step={0.05} value={tuneCameraDist} onChange={e => setTuneCameraDist(Number(e.target.value))}/>
                    </label>
                    <label>Camera Y ({tuneCameraY.toFixed(2)})
                      <input type="range" min={-1.0} max={2.5} step={0.05} value={tuneCameraY} onChange={e => setTuneCameraY(Number(e.target.value))}/>
                    </label>
                  </>
                )}
                {selectedTunePack.kind === 'live2d' && (
                  <>
                    <label>Mouth parameter ID
                      <input value={tuneMouthParam} onChange={e => setTuneMouthParam(e.target.value)} placeholder="ParamMouthOpenY"/>
                    </label>
                    <label>Blink parameter ID
                      <input value={tuneBlinkParam} onChange={e => setTuneBlinkParam(e.target.value)} placeholder="ParamEyeLOpen"/>
                    </label>
                  </>
                )}
              </div>

              {(selectedTunePack.kind === 'live2d' || selectedTunePack.kind === 'vrm') && (
                <details style={{ marginTop: 10 }}>
                  <summary>Expression-to-Emotion &amp; Hit-Area Motion Mapping</summary>
                  <div className="form-grid" style={{ marginTop: 10 }}>
                    {EMOTION_MAP_KEYS.map(em => (
                      <label key={em}>{em} expression
                        <input
                          value={tuneExpressions[em] ?? ''}
                          onChange={e => setTuneExpressions(prev => ({ ...prev, [em]: e.target.value }))}
                          placeholder={selectedTunePack.kind === 'vrm' ? 'happy / relaxed / surprised…' : 'f01 / happy / smile…'}
                        />
                      </label>
                    ))}
                  </div>
                  {selectedTunePack.kind === 'live2d' && (
                    <div className="form-grid" style={{ marginTop: 6 }}>
                      {ACTION_MAP_KEYS.map(act => (
                        <label key={act}>{act} hit-area / motion group
                          <input
                            value={tuneMotions[act] ?? ''}
                            onChange={e => setTuneMotions(prev => ({ ...prev, [act]: e.target.value }))}
                            placeholder="TapBody / TapHead / Idle…"
                          />
                        </label>
                      ))}
                    </div>
                  )}
                </details>
              )}

              <div className="modal-actions">
                {selectedTunePack.builtin ? (
                  <span className="muted">Built-in rig tuning is preview-only; clone or import a custom pack to save tuning.</span>
                ) : (
                  <button type="button" className="primary" disabled={!ready} onClick={saveTuning}>
                    Save pack tuning
                  </button>
                )}
              </div>
            </div>
          </div>
        </fieldset>
      )}
    </section>
  );
}
