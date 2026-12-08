import { useRef, useState } from 'react';
import { sidecar } from '../lib/sidecar';
import { useApp } from '../lib/store';

export function SongCoverPanel({ ready, speaking }: { ready: boolean; speaking: boolean }) {
  const wb = useApp(s => s.snapshot?.workbench);
  const coverStatus = useApp(s => s.songCoverStatus);
  const audioDevices = useApp(s => s.audioDevices);
  const singAlong = wb?.sing_along;
  const models = wb?.song_cover_models ?? [];
  const tracks = wb?.song_cover_tracks ?? [];

  const [aiRvcUrl, setAiRvcUrl] = useState('http://127.0.0.1:7860');
  const [voiceName, setVoiceName] = useState('');
  const [engine, setEngine] = useState<'auto' | 'ai_rvc' | 'rvc_v2' | 'sovits_svc' | 'seed_vc' | 'rvc_api'>('ai_rvc');
  const [modelPath, setModelPath] = useState('');
  const [indexPath, setIndexPath] = useState('');
  const [cliCmd, setCliCmd] = useState('');
  const [defaultPitch, setDefaultPitch] = useState(0);
  const [f0Method, setF0Method] = useState<'rmvpe' | 'fcpe' | 'crepe' | 'harvest'>('rmvpe');

  const [selectedModelId, setSelectedModelId] = useState('');
  const [songTitle, setSongTitle] = useState('');
  const [pitchShift, setPitchShift] = useState(0);
  const [indexRate, setIndexRate] = useState(0.5);
  const [separateVocals, setSeparateVocals] = useState(true);
  const [blockSec, setBlockSec] = useState(0.2);
  const [contextSec, setContextSec] = useState(0.5);
  const [musicPassthrough, setMusicPassthrough] = useState(false);
  const [musicGain, setMusicGain] = useState(1.0);
  const [removeOriginalVocals, setRemoveOriginalVocals] = useState(true);
  const [singOutputDevice, setSingOutputDevice] = useState('');
  const [vocalGain, setVocalGain] = useState(0.85);
  const [isolateVocals, setIsolateVocals] = useState(true);
  const [echoSafe, setEchoSafe] = useState(true);
  const [liveSeparate, setLiveSeparate] = useState(false);
  const [captureDevice, setCaptureDevice] = useState('');
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState('');

  const modelFileRef = useRef<HTMLInputElement>(null);
  const songFileRef = useRef<HTMLInputElement>(null);

  const activeModelId = selectedModelId || models[0]?.id || '';

  async function handleModelUpload(files: FileList | null) {
    if (!files || files.length === 0) return;
    setBusy(true);
    setNotice('Importing song cover voice model…');
    try {
      const uploadEngine = engine === 'ai_rvc' || engine === 'rvc_api' ? 'auto' : engine;
      const id = await sidecar.importSongCoverModel(Array.from(files), {
        name: voiceName.trim() || undefined,
        engine: uploadEngine,
        apiUrl: undefined,
        commandTemplate: cliCmd.trim() || undefined,
        defaultPitch,
        f0Method,
      });
      if (id) setSelectedModelId(id);
      setNotice('Voice cover model imported.');
    } catch (err) {
      setNotice(String(err));
    } finally {
      setBusy(false);
      if (modelFileRef.current) modelFileRef.current.value = '';
    }
  }

  async function handleGenerateCover() {
    const file = songFileRef.current?.files?.[0];
    if (!file) {
      setNotice('Pick a song audio file (.mp3, .wav, .flac, .ogg) first.');
      return;
    }
    if (!activeModelId) {
      setNotice('Register or upload a voice cover model first.');
      return;
    }
    setBusy(true);
    setNotice('Converting vocals & building AI song cover… (may take 1–3 min)');
    try {
      await sidecar.generateSongCover(file, {
        modelId: activeModelId,
        title: songTitle.trim() || undefined,
        pitchShift,
        indexRate,
        f0Method,
        separateVocals,
      });
      setSongTitle('');
      if (songFileRef.current) songFileRef.current.value = '';
      setNotice('AI song cover ready! Click Sing with Pet below.');
    } catch (err) {
      setNotice(String(err));
    } finally {
      setBusy(false);
    }
  }

  async function handleImportTrackOnly() {
    const file = songFileRef.current?.files?.[0];
    if (!file) {
      setNotice('Pick an audio file (.mp3, .wav, .flac, .ogg) first.');
      return;
    }
    setBusy(true);
    setNotice('Importing track for Pet Karaoke…');
    try {
      await sidecar.importSongCoverTrack(file, { title: songTitle.trim() || undefined });
      setSongTitle('');
      if (songFileRef.current) songFileRef.current.value = '';
      setNotice('Track added to Covers Library.');
    } catch (err) {
      setNotice(String(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <fieldset>
      <legend>AI Song Cover &amp; Pet Karaoke (mason369/AI-RVC)</legend>
      <p className="muted">
        Generate AI song covers using <strong>mason369/AI-RVC</strong> (Gradio <code>http://127.0.0.1:7860</code>, local Windows/Docker or Kaggle tunnel), local RVC <code>.pth</code>/<code>.index</code> models, or Seed-VC — then make your avatar sing along live with synced mouth animation.
      </p>

      <div className="subcard" style={{ marginTop: 8 }}>
        <div className="subcard-head">
          <div>
            <strong>AI-RVC Server</strong>{' '}
            <span className="emotion-label">
              {coverStatus ? (coverStatus.reachable ? 'Connected' : 'Offline') : 'Untested'}
            </span>
          </div>
          <div className="toolbar">
            <button type="button" disabled={!ready || busy} onClick={() => sidecar.send('song_cover.ping', { api_url: aiRvcUrl.trim() || 'http://127.0.0.1:7860' })}>
              Test AI-RVC (:7860)
            </button>
          </div>
        </div>
        <div className="form-grid" style={{ marginTop: 8 }}>
          <label>
            AI-RVC URL (local or Kaggle tunnel)
            <input value={aiRvcUrl} onChange={e => setAiRvcUrl(e.target.value)} placeholder="http://127.0.0.1:7860"/>
          </label>
          <label>
            Voice name in AI-RVC / label
            <input maxLength={120} value={voiceName} onChange={e => setVoiceName(e.target.value)} placeholder="e.g. Phoebe-RVC"/>
          </label>
          <label>
            Engine
            <select value={engine} onChange={e => setEngine(e.target.value as typeof engine)}>
              <option value="ai_rvc">mason369/AI-RVC (Gradio :7860)</option>
              <option value="auto">Auto-detect (.pth / .index / .wav)</option>
              <option value="rvc_v2">Local RVC v2 (.pth + .index)</option>
              <option value="sovits_svc">So-VITS-SVC (.pth + config.json)</option>
              <option value="seed_vc">Seed-VC (zero-shot .wav clip)</option>
              <option value="rvc_api">Custom /api/cover REST API</option>
            </select>
          </label>
          <label>
            F0 pitch extractor
            <select value={f0Method} onChange={e => setF0Method(e.target.value as typeof f0Method)}>
              <option value="rmvpe">RMVPE (best quality)</option>
              <option value="fcpe">FCPE (fast)</option>
              <option value="crepe">CREPE</option>
              <option value="harvest">Harvest</option>
            </select>
          </label>
          <label>
            Local .pth / ref .wav path (optional)
            <input value={modelPath} onChange={e => setModelPath(e.target.value)} placeholder="C:\AI-RVC\models\phoebe.pth"/>
          </label>
          <label>
            Local .index path (optional)
            <input value={indexPath} onChange={e => setIndexPath(e.target.value)} placeholder="C:\AI-RVC\models\phoebe.index"/>
          </label>
          <label>
            CLI command template (optional)
            <input value={cliCmd} onChange={e => setCliCmd(e.target.value)} placeholder="python infer.py -m {model_path} -i {input_song} -o {output_song}"/>
          </label>
          <label>
            Default pitch (-12 to +12)
            <input type="number" min={-12} max={12} value={defaultPitch} onChange={e => setDefaultPitch(Number(e.target.value))}/>
          </label>
        </div>
        {coverStatus?.error && <p className="muted">{coverStatus.error}</p>}
        <div className="feature-buttons" style={{ marginTop: 8 }}>
          <button
            type="button"
            disabled={!ready || busy || (!voiceName.trim() && !modelPath.trim() && !aiRvcUrl.trim())}
            onClick={() => {
              const hasLocalModel = Boolean(modelPath.trim());
              const regEngine = hasLocalModel && engine === 'ai_rvc' ? 'rvc_v2' : engine;
              const sendApiUrl = !hasLocalModel && (regEngine === 'ai_rvc' || regEngine === 'rvc_api') ? aiRvcUrl.trim() : '';
              sidecar.send('song_cover.register_model', {
                name: voiceName.trim() || 'AI-RVC Voice',
                engine: regEngine,
                model_path: modelPath.trim(),
                index_path: indexPath.trim(),
                api_url: sendApiUrl,
                command_template: cliCmd.trim(),
                default_pitch: defaultPitch,
                f0_method: f0Method,
              });
              setVoiceName('');
              setModelPath('');
              setIndexPath('');
              setNotice('Cover voice model registered.');
            }}
          >
            Register AI-RVC Voice
          </button>
          <input
            ref={modelFileRef}
            type="file"
            accept=".zip,.pth,.pt,.onnx,.index,.json,.wav,.mp3,.flac,.ogg"
            multiple
            disabled={!ready || busy}
            style={{ display: 'none' }}
            onChange={e => void handleModelUpload(e.target.files)}
          />
          <button type="button" disabled={!ready || busy} onClick={() => modelFileRef.current?.click()}>
            Upload .zip / .pth + .index
          </button>
        </div>
        {models.length > 0 && (
          <div style={{ marginTop: 10 }}>
            {models.map(m => (
              <div key={m.id} className="subcard-head" style={{ marginTop: 4 }}>
                <div>
                  <strong>{m.name}</strong> <span className="emotion-label">{m.engine}</span>{' '}
                  <small className="muted">{m.api_url || m.model_path || m.ref_audio_path}</small>
                </div>
                <button type="button" disabled={!ready || busy} onClick={() => sidecar.send('song_cover.delete_model', { model_id: m.id })}>Remove</button>
              </div>
            ))}
          </div>
        )}
      </div>

      <div className="subcard" style={{ marginTop: 10 }}>
        <div className="subcard-head">
          <div>
            <strong>Live Background Sing-Along (RVC Karaoke)</strong>{' '}
            <span className="emotion-label">
              {singAlong?.running
                ? singAlong.state === 'singing'
                  ? '♪ Singing'
                  : singAlong.state === 'loading'
                    ? 'Loading voice…'
                    : 'Listening'
                : singAlong?.state === 'error'
                  ? 'Stopped'
                  : 'Idle'}
            </span>
            {singAlong?.running && singAlong.chunks_sung > 0 && (
              <small className="muted" style={{ marginLeft: 8 }}>
                ~{singAlong.estimated_delay_ms} ms behind the song · convert {singAlong.last_latency_ms} ms
                {singAlong.underruns > 0 ? ` · ${singAlong.underruns} dropouts` : ''}
                {singAlong.echo_safe && !singAlong.music_passthrough && singAlong.echo_locked ? ' · echo locked' : ''}
              </small>
            )}
          </div>
          <div className="toolbar">
            <button
              type="button"
              disabled={!ready || busy}
              onClick={() => sidecar.send('audio.list_devices', {})}
            >
              Refresh speakers
            </button>
            {singAlong?.running ? (
              <button
                type="button"
                className="primary"
                disabled={!ready}
                onClick={() => sidecar.send('sing_along.stop', {})}
              >
                ■ Stop Sing-Along
              </button>
            ) : (
              <button
                type="button"
                className="primary"
                disabled={!ready || busy || !activeModelId}
                onClick={() =>
                  sidecar.send('sing_along.start', {
                    model_id: activeModelId,
                    pitch_shift: pitchShift,
                    index_rate: indexRate,
                    f0_method: f0Method,
                    block_sec: blockSec,
                    context_sec: contextSec,
                    isolate_vocals: isolateVocals,
                    separate_vocals: liveSeparate,
                    echo_safe: echoSafe,
                    vocal_gain: vocalGain,
                    music_passthrough: musicPassthrough,
                    music_gain: musicGain,
                    remove_original_vocals: removeOriginalVocals,
                    capture_device: captureDevice,
                    output_device: singOutputDevice,
                  })
                }
              >
                ♪ Start Live Sing-Along
              </button>
            )}
          </div>
        </div>
        <p className="muted" style={{ marginTop: 4 }}>
          Listens to whatever song is playing on your PC (Spotify, YouTube, a media player), isolates the center vocals, and streams them through your RVC model in short blocks into one continuous output, so she sings a few hundred milliseconds behind the song. Best with a local <strong>.pth</strong> model on an NVIDIA GPU. For perfect sync, play the song into a virtual cable and turn on <strong>Music passthrough</strong>: the song is replayed delayed by the same amount, so her voice lines up exactly. For a song you know in advance, <strong>Generate Cover</strong> below has no delay at all.
        </p>
        <div className="form-grid" style={{ marginTop: 8 }}>
          <label>
            RVC voice model
            <select
              disabled={!!singAlong?.running}
              value={activeModelId}
              onChange={e => setSelectedModelId(e.target.value)}
            >
              {models.length === 0 && <option value="">Register an AI-RVC voice above first…</option>}
              {models.map(m => <option key={m.id} value={m.id}>{m.name} ({m.engine})</option>)}
            </select>
          </label>
          <label>
            Block length (seconds)
            <input
              type="number"
              min={0.1}
              max={1}
              step={0.05}
              disabled={!!singAlong?.running}
              value={blockSec}
              onChange={e => setBlockSec(Number(e.target.value) || 0.2)}
            />
            <small className="muted">Shorter = less delay, but needs a faster GPU.</small>
          </label>
          <label>
            RVC context (seconds)
            <input
              type="number"
              min={0.25}
              max={3}
              step={0.25}
              disabled={!!singAlong?.running}
              value={contextSec}
              onChange={e => setContextSec(Number(e.target.value) || 0.5)}
            />
            <small className="muted">Audio before each block the model hears; more = smoother, slower.</small>
          </label>
          <label>
            AI singing volume (gain)
            <input
              type="number"
              min={0.1}
              max={2.0}
              step={0.05}
              disabled={!!singAlong?.running}
              value={vocalGain}
              onChange={e => setVocalGain(Number(e.target.value) || 0.85)}
            />
          </label>
          <label>
            Background music speaker (loopback)
            <select
              disabled={!!singAlong?.running}
              value={captureDevice}
              onChange={e => setCaptureDevice(e.target.value)}
            >
              <option value="">Default Windows Speaker</option>
              {(audioDevices?.outputs ?? []).map(dev => (
                <option key={dev.id} value={dev.spec || dev.name}>
                  {dev.name}{dev.hostapi ? ` (${dev.hostapi})` : ''}
                </option>
              ))}
            </select>
          </label>
          <label>
            Her voice output speaker
            <select
              disabled={!!singAlong?.running}
              value={singOutputDevice}
              onChange={e => setSingOutputDevice(e.target.value)}
            >
              <option value="">Same as app voice output</option>
              {(audioDevices?.outputs ?? []).map(dev => (
                <option key={dev.id} value={dev.spec || dev.name}>
                  {dev.name}{dev.hostapi ? ` (${dev.hostapi})` : ''}
                </option>
              ))}
            </select>
          </label>
          {musicPassthrough && (
            <label>
              Music volume (passthrough)
              <input
                type="number"
                min={0}
                max={1.5}
                step={0.05}
                disabled={!!singAlong?.running}
                value={musicGain}
                onChange={e => setMusicGain(Number.isFinite(Number(e.target.value)) ? Number(e.target.value) : 1)}
              />
            </label>
          )}
        </div>
        <div style={{ display: 'grid', gap: 6, marginTop: 6 }}>
          <label className="checkbox-label">
            <input
              type="checkbox"
              disabled={!!singAlong?.running}
              checked={isolateVocals}
              onChange={e => setIsolateVocals(e.target.checked)}
            />
            Fast center-vocal filter (strips stereo instruments &amp; sub-bass before RVC)
          </label>
          <label className="checkbox-label">
            <input
              type="checkbox"
              disabled={!!singAlong?.running}
              checked={echoSafe}
              onChange={e => setEchoSafe(e.target.checked)}
            />
            Echo cancel: remove her own voice from the captured audio (needed when she and the music share a speaker)
          </label>
          <label className="checkbox-label">
            <input
              type="checkbox"
              disabled={!!singAlong?.running}
              checked={liveSeparate}
              onChange={e => setLiveSeparate(e.target.checked)}
            />
            Full UVR/MDX vocal separation per block (cleaner, adds a lot of delay; API engines only)
          </label>
          <label className="checkbox-label">
            <input
              type="checkbox"
              disabled={!!singAlong?.running}
              checked={musicPassthrough}
              onChange={e => setMusicPassthrough(e.target.checked)}
            />
            Music passthrough: replay the song in sync with her voice (capture from a virtual cable, not your speakers)
          </label>
          {musicPassthrough && (
            <label className="checkbox-label">
              <input
                type="checkbox"
                disabled={!!singAlong?.running || !isolateVocals}
                checked={removeOriginalVocals}
                onChange={e => setRemoveOriginalVocals(e.target.checked)}
              />
              Remove the original singer from the replayed music (karaoke)
            </label>
          )}
        </div>
        {singAlong?.error && <p className="warning" style={{ marginTop: 6 }}>{singAlong.error}</p>}
      </div>

      <div className="subcard" style={{ marginTop: 10 }}>
        <strong>Generate Cover or Import Karaoke Track</strong>
        <div className="form-grid" style={{ marginTop: 8 }}>
          <label>
            Voice cover model
            <select value={activeModelId} onChange={e => setSelectedModelId(e.target.value)}>
              {models.length === 0 && <option value="">Register an AI-RVC voice above first…</option>}
              {models.map(m => <option key={m.id} value={m.id}>{m.name} ({m.engine})</option>)}
            </select>
          </label>
          <label>
            Song / cover title (optional)
            <input maxLength={120} value={songTitle} onChange={e => setSongTitle(e.target.value)} placeholder="Track title"/>
          </label>
          <label>
            Pitch shift (-12 to +12 semitones)
            <input type="number" min={-12} max={12} value={pitchShift} onChange={e => setPitchShift(Number(e.target.value))}/>
          </label>
          <label>
            Index rate (0.0 – 1.0)
            <input type="number" min={0} max={1} step={0.05} value={indexRate} onChange={e => setIndexRate(Number(e.target.value))}/>
          </label>
        </div>
        <label className="checkbox-label" style={{ marginTop: 6 }}>
          <input type="checkbox" checked={separateVocals} onChange={e => setSeparateVocals(e.target.checked)}/>
          Full Song Cover (separate vocals + keep instrumental; uncheck for a-cappella vocals)
        </label>
        <div className="inline-row" style={{ marginTop: 8 }}>
          <input ref={songFileRef} type="file" accept=".wav,.mp3,.flac,.ogg" disabled={!ready || busy}/>
          <button type="button" className="primary" disabled={!ready || busy || !activeModelId} onClick={() => void handleGenerateCover()}>
            Generate Cover with AI-RVC
          </button>
          <button type="button" disabled={!ready || busy} onClick={() => void handleImportTrackOnly()}>
            Import Track (Pet Karaoke)
          </button>
        </div>
        {notice && <p role="status" className="muted" style={{ marginTop: 6 }}>{notice}</p>}
      </div>

      {tracks.length > 0 && (
        <div className="subcard" style={{ marginTop: 10 }}>
          <strong>Covers &amp; Karaoke Library ({tracks.length})</strong>
          {tracks.map(track => (
            <div key={track.id} className="subcard" style={{ marginTop: 8 }}>
              <div className="subcard-head">
                <div>
                  <strong>{track.title}</strong>{' '}
                  <span className="emotion-label">{track.model_name || 'Track'}</span>{' '}
                  <small className="muted">
                    {track.duration_sec > 0 ? `${Math.round(track.duration_sec)}s · ` : ''}{Math.round(track.bytes / 1024)} KiB
                  </small>
                </div>
                <div className="toolbar">
                  <button type="button" className="primary" disabled={!ready} onClick={() => sidecar.send('song_cover.play', { track_id: track.id })}>
                    Sing with Pet
                  </button>
                  {speaking && (
                    <button type="button" disabled={!ready} onClick={() => sidecar.send('song_cover.stop', {})}>
                      Stop
                    </button>
                  )}
                  <button type="button" disabled={!ready} onClick={() => sidecar.send('song_cover.delete_track', { track_id: track.id })}>
                    Delete
                  </button>
                </div>
              </div>
              <audio controls preload="none" src={sidecar.songCoverTrackUrl(track.filename)} style={{ width: '100%', marginTop: 6 }}/>
            </div>
          ))}
        </div>
      )}
    </fieldset>
  );
}
