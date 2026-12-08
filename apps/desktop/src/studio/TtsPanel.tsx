import { useEffect, useRef, useState } from 'react';
import { sidecar } from '../lib/sidecar';
import { useApp } from '../lib/store';
import type { Settings, SettingsPatch } from '../protocol';

const ENGINE_LABELS: Record<string, string> = {
  piper_onnx: 'Piper ONNX',
  kokoro_onnx: 'Kokoro ONNX',
  gpt_sovits_ref: 'GPT-SoVITS Ref',
};

export function TtsPanel({ settings, ready }: { settings: Settings; ready: boolean }) {
  const ttsModels = useApp(s => s.snapshot?.workbench?.tts_models) ?? [];
  const setError = useApp(s => s.setError);
  const fileRef = useRef<HTMLInputElement>(null);

  const [ttsProvider, setTtsProvider] = useState(settings.tts_provider);
  const [ttsVoice, setTtsVoice] = useState(settings.tts_voice);
  const [localModelId, setLocalModelId] = useState(settings.local_tts_model_id);
  const [localSpeed, setLocalSpeed] = useState(settings.local_tts_speed);
  const [kokoroUrl, setKokoroUrl] = useState(settings.kokoro_url);
  const [kokoroVoice, setKokoroVoice] = useState(settings.kokoro_voice);
  const [elevenKey, setElevenKey] = useState('');
  const [elevenVoiceId, setElevenVoiceId] = useState(settings.elevenlabs_voice_id);
  const [elevenModelId, setElevenModelId] = useState(settings.elevenlabs_model_id);
  const [gptUrl, setGptUrl] = useState(settings.gpt_sovits_url);
  const [gptRefAudio, setGptRefAudio] = useState(settings.gpt_sovits_ref_audio);
  const [gptPromptText, setGptPromptText] = useState(settings.gpt_sovits_prompt_text);
  const [gptLang, setGptLang] = useState(settings.gpt_sovits_lang);

  const [importName, setImportName] = useState('');
  const [importEngine, setImportEngine] = useState<'auto' | 'piper_onnx' | 'kokoro_onnx' | 'gpt_sovits_ref'>('auto');
  const [importVoice, setImportVoice] = useState('');
  const [importPrompt, setImportPrompt] = useState('');
  const [importLang, setImportLang] = useState('en');
  const [linkPath, setLinkPath] = useState('');
  const [linkConfigPath, setLinkConfigPath] = useState('');
  const [linkVoicesPath, setLinkVoicesPath] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    setTtsProvider(settings.tts_provider);
    setTtsVoice(settings.tts_voice);
    setLocalModelId(settings.local_tts_model_id);
    setLocalSpeed(settings.local_tts_speed);
    setKokoroUrl(settings.kokoro_url);
    setKokoroVoice(settings.kokoro_voice);
    setElevenVoiceId(settings.elevenlabs_voice_id);
    setElevenModelId(settings.elevenlabs_model_id);
    setGptUrl(settings.gpt_sovits_url);
    setGptRefAudio(settings.gpt_sovits_ref_audio);
    setGptPromptText(settings.gpt_sovits_prompt_text);
    setGptLang(settings.gpt_sovits_lang);
  }, [settings]);

  async function handleFileImport(files: FileList | null) {
    if (!files || files.length === 0) return;
    setBusy(true);
    try {
      const list = Array.from(files);
      const inferredName = importName.trim() || list[0].name.replace(/\.(onnx|json|zip|wav|mp3|flac|ogg)$/i, '');
      await sidecar.importTtsFiles(list, {
        name: inferredName,
        engine: importEngine,
        voice: importVoice.trim(),
        promptText: importPrompt.trim(),
        lang: importLang.trim() || 'en',
      });
      setImportName('');
    } catch (err) {
      setError(String(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <fieldset>
      <legend>Voice engine &amp; local TTS models</legend>
      <p className="muted">
        Select Edge TTS (free built-in), an imported local voice model (Piper ONNX, Kokoro ONNX, or reference audio), Kokoro server, ElevenLabs, or GPT-SoVITS.
      </p>

      <div className="toolbar" style={{ flexWrap: 'wrap', marginBottom: 12 }}>
        <label className="checkbox-label" style={{ marginBottom: 0, marginRight: 'auto' }}>
          <input
            type="checkbox"
            disabled={!ready}
            checked={settings.voice_enabled}
            onChange={() => sidecar.send('settings.update', { patch: { voice_enabled: !settings.voice_enabled } })}
          />
          Read replies aloud (TTS + avatar visemes)
        </label>
        <button type="button" disabled={!ready} onClick={() => sidecar.send('tts.test', {})}>
          Test voice
        </button>
        <button type="button" disabled={!ready} onClick={() => sidecar.send('companion.control', { action: 'stop_speaking' })}>
          Stop speaking
        </button>
      </div>

      <form
        onSubmit={event => {
          event.preventDefault();
          const patch: SettingsPatch = {
            tts_provider: ttsProvider,
            tts_voice: ttsVoice,
            local_tts_model_id: localModelId,
            local_tts_speed: Number(localSpeed) || 1,
            kokoro_url: kokoroUrl,
            kokoro_voice: kokoroVoice,
            elevenlabs_voice_id: elevenVoiceId,
            elevenlabs_model_id: elevenModelId,
            gpt_sovits_url: gptUrl,
            gpt_sovits_ref_audio: gptRefAudio,
            gpt_sovits_prompt_text: gptPromptText,
            gpt_sovits_lang: gptLang,
          };
          if (elevenKey) patch.elevenlabs_api_key = elevenKey;
          sidecar.send('settings.update', { patch });
          setElevenKey('');
        }}
      >
        <div className="form-grid">
          <label>
            TTS provider
            <select value={ttsProvider} onChange={e => setTtsProvider(e.target.value as typeof ttsProvider)}>
              <option value="edge">Edge TTS (built-in)</option>
              <option value="local">Local imported TTS model ({ttsModels.length})</option>
              <option value="kokoro">Kokoro TTS server</option>
              <option value="elevenlabs">ElevenLabs</option>
              <option value="gpt_sovits">GPT-SoVITS</option>
            </select>
          </label>

          {ttsProvider === 'edge' && (
            <label>
              Edge voice
              <input value={ttsVoice} onChange={e => setTtsVoice(e.target.value)} placeholder="en-US-AnaNeural" />
            </label>
          )}

          {ttsProvider === 'local' && (
            <>
              <label>
                Active local TTS model
                <select value={localModelId} onChange={e => setLocalModelId(e.target.value)}>
                  <option value="">{ttsModels.length ? 'Select an imported local model…' : 'Import a local model below first'}</option>
                  {ttsModels.map(m => (
                    <option key={m.id} value={m.id}>
                      {m.name} ({ENGINE_LABELS[m.engine] ?? m.engine})
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Speech speed
                <input
                  type="number"
                  min={0.5}
                  max={2}
                  step={0.05}
                  value={localSpeed}
                  onChange={e => setLocalSpeed(Number(e.target.value))}
                />
              </label>
            </>
          )}

          {ttsProvider === 'kokoro' && (
            <>
              <label>
                Kokoro API URL
                <input value={kokoroUrl} onChange={e => setKokoroUrl(e.target.value)} placeholder="http://127.0.0.1:8880" />
              </label>
              <label>
                Kokoro voice
                <input value={kokoroVoice} onChange={e => setKokoroVoice(e.target.value)} placeholder="af_heart" />
              </label>
            </>
          )}

          {ttsProvider === 'elevenlabs' && (
            <>
              <label>
                ElevenLabs API key
                <input
                  type="password"
                  autoComplete="new-password"
                  value={elevenKey}
                  onChange={e => setElevenKey(e.target.value)}
                  placeholder={settings.elevenlabs_api_key ? 'Key saved · enter to replace' : 'xi-api-key'}
                />
              </label>
              <label>
                Voice ID
                <input value={elevenVoiceId} onChange={e => setElevenVoiceId(e.target.value)} />
              </label>
              <label>
                Model ID
                <input value={elevenModelId} onChange={e => setElevenModelId(e.target.value)} />
              </label>
            </>
          )}

          {ttsProvider === 'gpt_sovits' && (
            <>
              <label>
                GPT-SoVITS API URL
                <input value={gptUrl} onChange={e => setGptUrl(e.target.value)} placeholder="http://127.0.0.1:9880" />
              </label>
              <label>
                Reference audio path
                <input value={gptRefAudio} onChange={e => setGptRefAudio(e.target.value)} placeholder="C:\path\to\ref.wav" />
              </label>
              <label>
                Prompt text
                <input value={gptPromptText} onChange={e => setGptPromptText(e.target.value)} />
              </label>
              <label>
                Language
                <input value={gptLang} onChange={e => setGptLang(e.target.value)} placeholder="en" />
              </label>
            </>
          )}
        </div>

        <div className="feature-buttons">
          <button disabled={!ready}>Save TTS settings</button>
          {ttsProvider === 'elevenlabs' && settings.elevenlabs_api_key && (
            <button type="button" onClick={() => sidecar.send('settings.update', { patch: { elevenlabs_api_key: '' } })}>
              Clear ElevenLabs key
            </button>
          )}
        </div>
      </form>

      <div className="subcard" style={{ marginTop: 14, marginBottom: 0 }}>
        <div className="subcard-head">
          <strong>Local TTS Models ({ttsModels.length})</strong>
          <div className="toolbar">
            <button type="button" className="primary" disabled={!ready || busy} onClick={() => fileRef.current?.click()}>
              {busy ? 'Importing…' : '+ Import files or .zip'}
            </button>
            <input
              ref={fileRef}
              type="file"
              multiple
              accept=".onnx,.json,.bin,.npz,.zip,.wav,.mp3,.flac,.ogg"
              hidden
              onChange={e => {
                void handleFileImport(e.target.files);
                e.currentTarget.value = '';
              }}
            />
          </div>
        </div>
        <p className="muted" style={{ fontSize: 11 }}>
          Drop in a Piper <code>.onnx</code> + <code>.onnx.json</code> pair, a Kokoro <code>.onnx</code> + <code>voices.bin</code> bundle (or <code>.zip</code>), or a reference audio file, or link a folder/file already on disk.
        </p>

        {ttsModels.length > 0 && (
          <div style={{ display: 'grid', gap: 8, marginBottom: 12 }}>
            {ttsModels.map(m => {
              const isSelected = settings.tts_provider === 'local' && settings.local_tts_model_id === m.id;
              return (
                <div key={m.id} className="lorebook-item" style={{ borderColor: isSelected ? 'var(--accent)' : undefined }}>
                  <div style={{ flex: 1 }}>
                    <strong>{m.name}</strong>{' '}
                    <span className="emotion-label">{ENGINE_LABELS[m.engine] ?? m.engine}</span>{' '}
                    <span className="muted" style={{ fontSize: 11 }}>
                      · {(m.total_bytes / (1024 * 1024)).toFixed(1)} MB · {m.files.join(', ')}
                    </span>
                  </div>
                  <div className="toolbar">
                    <button
                      type="button"
                      disabled={!ready || isSelected}
                      onClick={() => sidecar.send('settings.update', { patch: { tts_provider: 'local', local_tts_model_id: m.id } })}
                    >
                      {isSelected ? 'Active' : 'Use'}
                    </button>
                    <button
                      type="button"
                      disabled={!ready}
                      onClick={() => {
                        sidecar.send('settings.update', { patch: { tts_provider: 'local', local_tts_model_id: m.id } });
                        sidecar.send('tts.test', {});
                      }}
                    >
                      Test
                    </button>
                    <button type="button" disabled={!ready} onClick={() => sidecar.send('tts.delete', { model_id: m.id })}>
                      Delete
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        )}

        <details>
          <summary>Import metadata &amp; local disk path linker (without copying large weights)</summary>
          <div className="form-grid sampling" style={{ marginTop: 10 }}>
            <label>
              Model name (optional)
              <input value={importName} onChange={e => setImportName(e.target.value)} placeholder="Auto-detected from filename" />
            </label>
            <label>
              Engine
              <select value={importEngine} onChange={e => setImportEngine(e.target.value as typeof importEngine)}>
                <option value="auto">Auto-detect (.onnx / voices / audio)</option>
                <option value="piper_onnx">Piper ONNX (piper-tts / piper CLI)</option>
                <option value="kokoro_onnx">Kokoro ONNX (kokoro-onnx)</option>
                <option value="gpt_sovits_ref">GPT-SoVITS Reference Voice</option>
              </select>
            </label>
            <label>
              Voice ID (Kokoro)
              <input value={importVoice} onChange={e => setImportVoice(e.target.value)} placeholder="af_heart" />
            </label>
            <label>
              Language
              <input value={importLang} onChange={e => setImportLang(e.target.value)} placeholder="en" />
            </label>
          </div>
          <label>
            Reference prompt text (GPT-SoVITS only)
            <input value={importPrompt} onChange={e => setImportPrompt(e.target.value)} placeholder="Spoken transcript of reference audio" />
          </label>
          <div className="form-grid">
            <label>
              Link local model path (.onnx, .wav, or folder)
              <input value={linkPath} onChange={e => setLinkPath(e.target.value)} placeholder="C:\models\en_US-amy-medium.onnx" />
            </label>
            <label>
              Config JSON path (optional; auto-detected if sibling)
              <input value={linkConfigPath} onChange={e => setLinkConfigPath(e.target.value)} placeholder="Leave blank for <model>.onnx.json" />
            </label>
            <label>
              Voices file path (optional Kokoro .bin/.npz)
              <input value={linkVoicesPath} onChange={e => setLinkVoicesPath(e.target.value)} placeholder="Optional path to voices-v1.0.bin" />
            </label>
          </div>
          <button
            type="button"
            disabled={!ready || !linkPath.trim()}
            onClick={() => {
              sidecar.send('tts.register_path', {
                model_path: linkPath.trim(),
                name: importName.trim(),
                engine: importEngine,
                config_path: linkConfigPath.trim(),
                voices_path: linkVoicesPath.trim(),
                voice: importVoice.trim(),
                prompt_text: importPrompt.trim(),
                lang: importLang.trim() || 'en',
              });
              setLinkPath('');
              setLinkConfigPath('');
              setLinkVoicesPath('');
              setImportName('');
            }}
          >
            Link local disk path
          </button>
        </details>
      </div>
    </fieldset>
  );
}
