import { invoke, isTauri } from '@tauri-apps/api/core';
import { parseServerEvent, type Requests, type SidecarInfo } from '../protocol';
import { useApp } from './store';

const MAX_CARD_BYTES = 24 * 1024 * 1024;
const PREVIEW_STORAGE_KEY = 'sillycompanion.previewInfo';
class SidecarClient {
  private levels = new Set<(amplitude: number, viseme?: 'sil' | 'aa' | 'ih' | 'ou' | 'ee' | 'oh') => void>();
  onLevel(callback: (amplitude: number, viseme?: 'sil' | 'aa' | 'ih' | 'ou' | 'ee' | 'oh') => void) {
    this.levels.add(callback);
    return () => { this.levels.delete(callback); };
  }
  private socket: WebSocket | null = null;
  private timer: ReturnType<typeof setTimeout> | null = null;
  private stopped = false;
  private connecting = false;
  private retries = 0;
  private client: 'pet' | 'studio' = 'studio';
  private previewInfo: SidecarInfo | null = null;
  start(client: 'pet' | 'studio') {
    this.client = client;
    this.stopped = false;
    if (this.socket?.readyState === WebSocket.OPEN || this.socket?.readyState === WebSocket.CONNECTING || this.connecting) return;
    void this.connect();
  }
  stop() {
    this.stopped = true;
    if (this.timer) { clearTimeout(this.timer); this.timer = null; }
    const old = this.socket;
    this.socket = null;
    old?.close();
  }
  reconnect() {
    if (this.timer) { clearTimeout(this.timer); this.timer = null; }
    const old = this.socket;
    this.socket = null;
    old?.close();
    this.retries = 0;
    this.stopped = false;
    useApp.getState().setError(null);
    void this.connect();
  }
  private retry() {
    if (this.stopped) return;
    if (this.timer) clearTimeout(this.timer);
    this.timer = setTimeout(() => { this.timer = null; void this.connect(); }, Math.min(10000, 500 * 2 ** Math.min(this.retries++, 5)));
  }
  private async info(): Promise<SidecarInfo> {
    if (isTauri()) return invoke<SidecarInfo>('sidecar_info');
    if (this.previewInfo) return this.previewInfo;
    const hash = new URLSearchParams(location.hash.slice(1));
    const port = Number(hash.get('port'));
    const token = hash.get('token');
    if (token && Number.isInteger(port) && port >= 1 && port <= 65535) {
      history.replaceState(null, '', location.pathname + location.search);
      this.previewInfo = { port, token, ready: true, state: 'ready', error: null };
      try { sessionStorage.setItem(PREVIEW_STORAGE_KEY, JSON.stringify({ port, token })); } catch { /* ignore storage errors */ }
      return this.previewInfo;
    }
    try {
      const saved = sessionStorage.getItem(PREVIEW_STORAGE_KEY);
      if (saved) {
        const parsed = JSON.parse(saved) as { port?: unknown; token?: unknown };
        if (typeof parsed.token === 'string' && parsed.token && typeof parsed.port === 'number' && Number.isInteger(parsed.port) && parsed.port >= 1 && parsed.port <= 65535) {
          this.previewInfo = { port: parsed.port, token: parsed.token, ready: true, state: 'ready', error: null };
          return this.previewInfo;
        }
      }
    } catch { /* ignore storage errors */ }
    throw new Error('Browser preview: provide #port=<sidecar port>&token=<token>, or launch with npm run dev for the native app.');
  }
  private async connect() {
    if (this.connecting || this.stopped) return;
    this.connecting = true;
    try {
      const info = await this.info();
      if (this.stopped) return;
      useApp.getState().setConnection('connecting', info);
      if (info.state === 'crashed') throw new Error(info.error ?? 'The sidecar stopped. Restart SillyCompanion.');
      if (!info.ready) { this.retry(); return; }
      const previous = this.socket;
      this.socket = null;
      previous?.close();
      const ws = new WebSocket(`ws://127.0.0.1:${info.port}/ws?token=${encodeURIComponent(info.token)}`);
      this.socket = ws;
      ws.onopen = () => {
        if (this.socket !== ws) return;
        this.retries = 0;
        this.send('hello', { client: this.client, version: '0.1.0' });
      };
      ws.onmessage = ({ data }: MessageEvent<string>) => {
        if (this.socket !== ws) return;
        try {
          const event = parseServerEvent(data);
          if (event.type === 'avatar.viseme') { this.levels.forEach(callback => callback(event.payload.amplitude, event.payload.viseme)); return; }
          if (event.type === 'state.snapshot') { useApp.getState().setConnection('connected', info); useApp.getState().setError(null); }
          if ((event.type === 'character.exported' || event.type === 'chat.exported' || event.type === 'preset.exported' || event.type === 'theme.exported') && this.client === 'studio') this.download(event.payload.filename, event.payload.data_base64);
          useApp.getState().receive(event);
        } catch (error) { useApp.getState().setError(`Protocol error: ${String(error)}`); }
      };
      ws.onerror = () => {
        if (this.socket !== ws) return;
        useApp.getState().setError('Could not connect to the local AI sidecar.');
      };
      ws.onclose = () => {
        if (this.socket !== ws) return;
        this.socket = null;
        useApp.getState().setConnection('disconnected');
        if (!this.stopped) this.retry();
      };
    } catch (error) {
      useApp.getState().setConnection('disconnected');
      useApp.getState().setError(String(error));
      if (isTauri()) this.retry();
    } finally {
      this.connecting = false;
    }
  }
  send<K extends keyof Requests>(type: K, payload: Requests[K]) {
    if (this.socket?.readyState !== WebSocket.OPEN) { useApp.getState().setError('SillyCompanion is disconnected. Wait for the local sidecar.'); return false; }
    this.socket.send(JSON.stringify({ v: 1, type, id: crypto.randomUUID(), re: null, ts: Date.now() / 1000, payload }));
    return true;
  }
  avatarUrl(id: string): string {
    const info = useApp.getState().info;
    return info ? `http://127.0.0.1:${info.port}/avatar/${encodeURIComponent(id)}?token=${encodeURIComponent(info.token)}` : '';
  }
  avatarPackUrl(packId: string, filename: string): string {
    const info = useApp.getState().info;
    const encodedPath = filename
      .replace(/\\/g, '/')
      .replace(/^\/+/, '')
      .split('/')
      .filter(Boolean)
      .map(seg => encodeURIComponent(seg))
      .join('/');
    return info ? `http://127.0.0.1:${info.port}/avatar-pack-t/${encodeURIComponent(info.token)}/${encodeURIComponent(packId)}/${encodedPath}` : '';
  }
  cubismCoreUrl(): string {
    const info = useApp.getState().info;
    return info ? `http://127.0.0.1:${info.port}/avatar-runtime/live2dcubismcore.min.js?token=${encodeURIComponent(info.token)}` : '';
  }
  async importAvatarZip(
    zipBlob: Blob,
    opts: { name: string; kind: 'live2d' | 'vrm'; scale: number; packId?: string },
  ): Promise<void> {
    const info = useApp.getState().info;
    if (!info) throw new Error('SillyCompanion is disconnected. Wait for the local sidecar.');
    const params = new URLSearchParams({
      token: info.token,
      name: opts.name,
      kind: opts.kind,
      scale: String(opts.scale),
    });
    if (opts.packId) params.set('pack_id', opts.packId);
    const resp = await fetch(`http://127.0.0.1:${info.port}/avatar-pack/import-zip?${params.toString()}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/zip' },
      body: zipBlob,
    });
    if (!resp.ok) {
      let message = `Import failed (HTTP ${resp.status})`;
      try {
        const body = (await resp.json()) as { detail?: unknown };
        if (typeof body.detail === 'string' && body.detail) message = body.detail;
      } catch {
        /* ignore non-JSON errors */
      }
      throw new Error(message);
    }
  }
  async importTtsFiles(
    files: File[],
    opts: { name: string; engine: 'auto' | 'piper_onnx' | 'kokoro_onnx' | 'gpt_sovits_ref'; voice?: string; promptText?: string; lang?: string },
  ): Promise<string> {
    const info = useApp.getState().info;
    if (!info) throw new Error('SillyCompanion is disconnected. Wait for the local sidecar.');
    if (files.length === 0) throw new Error('Select at least one TTS model file.');
    let modelId = '';
    for (let i = 0; i < files.length; i += 1) {
      const file = files[i];
      const params = new URLSearchParams({
        token: info.token,
        filename: file.name,
        name: opts.name,
        engine: opts.engine,
        activate: String(i === files.length - 1),
      });
      if (opts.voice) params.set('voice', opts.voice);
      if (opts.promptText) params.set('prompt_text', opts.promptText);
      if (opts.lang) params.set('lang', opts.lang);
      if (modelId) params.set('model_id', modelId);
      const resp = await fetch(`http://127.0.0.1:${info.port}/tts-model/import?${params.toString()}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/octet-stream' },
        body: file,
      });
      if (!resp.ok) {
        let message = `TTS import failed (HTTP ${resp.status})`;
        try {
          const body = (await resp.json()) as { detail?: unknown };
          if (typeof body.detail === 'string' && body.detail) message = body.detail;
        } catch {
          /* ignore non-JSON errors */
        }
        throw new Error(message);
      }
      const data = (await resp.json()) as { model?: { id?: string } };
      if (!modelId && data.model?.id) modelId = data.model.id;
    }
    return modelId;
  }
  generatedUrl(pathOrName: string): string {
    const info = useApp.getState().info;
    const filename = pathOrName.replace(/^\/?generated\//, '').replace(/^\/+/, '');
    return info ? `http://127.0.0.1:${info.port}/generated/${encodeURIComponent(filename)}?token=${encodeURIComponent(info.token)}` : '';
  }
  attachmentUrl(filename: string): string {
    const info = useApp.getState().info;
    return info ? `http://127.0.0.1:${info.port}/attachments/${encodeURIComponent(filename)}?token=${encodeURIComponent(info.token)}` : '';
  }
  async uploadAttachment(file: File): Promise<import('../protocol').MessageAttachment> {
    const info = useApp.getState().info;
    if (!info) throw new Error('SillyCompanion is disconnected. Wait for the local sidecar.');
    const params = new URLSearchParams({ token: info.token, filename: file.name || 'image.png' });
    const resp = await fetch(`http://127.0.0.1:${info.port}/attachments/upload?${params.toString()}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/octet-stream' },
      body: file,
    });
    if (!resp.ok) {
      let message = `Image upload failed (HTTP ${resp.status})`;
      try {
        const body = (await resp.json()) as { detail?: unknown };
        if (typeof body.detail === 'string' && body.detail) message = body.detail;
      } catch {
        /* ignore non-JSON errors */
      }
      throw new Error(message);
    }
    const data = (await resp.json()) as { attachment: import('../protocol').MessageAttachment };
    return data.attachment;
  }
  songCoverTrackUrl(filename: string): string {
    const info = useApp.getState().info;
    return info ? `http://127.0.0.1:${info.port}/song-covers/${encodeURIComponent(filename)}?token=${encodeURIComponent(info.token)}` : '';
  }
  async importSongCoverModel(
    files: File[],
    opts: { name?: string; engine?: string; apiUrl?: string; commandTemplate?: string; defaultPitch?: number; f0Method?: string },
  ): Promise<string> {
    const info = useApp.getState().info;
    if (!info) throw new Error('SillyCompanion is disconnected. Wait for the local sidecar.');
    if (files.length === 0) throw new Error('Select a .zip, .pth, .index, or reference .wav file.');
    let modelId = '';
    for (let i = 0; i < files.length; i += 1) {
      const file = files[i];
      const params = new URLSearchParams({
        token: info.token,
        filename: file.name,
        name: opts.name || '',
        engine: opts.engine || 'auto',
      });
      if (opts.apiUrl) params.set('api_url', opts.apiUrl);
      if (opts.commandTemplate) params.set('command_template', opts.commandTemplate);
      if (opts.defaultPitch !== undefined) params.set('default_pitch', String(opts.defaultPitch));
      if (opts.f0Method) params.set('f0_method', opts.f0Method);
      if (modelId) params.set('model_id', modelId);
      const resp = await fetch(`http://127.0.0.1:${info.port}/song-cover/model/import?${params.toString()}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/octet-stream' },
        body: file,
      });
      if (!resp.ok) {
        let message = `Cover model import failed (HTTP ${resp.status})`;
        try {
          const body = (await resp.json()) as { detail?: unknown };
          if (typeof body.detail === 'string' && body.detail) message = body.detail;
        } catch {
          /* ignore non-JSON errors */
        }
        throw new Error(message);
      }
      const data = (await resp.json()) as { model?: { id?: string } };
      if (!modelId && data.model?.id) modelId = data.model.id;
    }
    return modelId;
  }
  async generateSongCover(
    file: File,
    opts: { modelId: string; title?: string; pitchShift?: number; indexRate?: number; f0Method?: string; separateVocals?: boolean },
  ): Promise<void> {
    const info = useApp.getState().info;
    if (!info) throw new Error('SillyCompanion is disconnected. Wait for the local sidecar.');
    const params = new URLSearchParams({
      token: info.token,
      model_id: opts.modelId,
      filename: file.name,
      title: opts.title || '',
      pitch_shift: String(opts.pitchShift ?? 0),
      index_rate: String(opts.indexRate ?? 0.5),
      f0_method: opts.f0Method || 'rmvpe',
      separate_vocals: String(opts.separateVocals ?? true),
    });
    const resp = await fetch(`http://127.0.0.1:${info.port}/song-cover/generate?${params.toString()}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/octet-stream' },
      body: file,
    });
    if (!resp.ok) {
      let message = `Song cover failed (HTTP ${resp.status})`;
      try {
        const body = (await resp.json()) as { detail?: unknown };
        if (typeof body.detail === 'string' && body.detail) message = body.detail;
      } catch {
        /* ignore non-JSON errors */
      }
      throw new Error(message);
    }
  }
  async importSongCoverTrack(file: File, opts: { title?: string } = {}): Promise<void> {
    const info = useApp.getState().info;
    if (!info) throw new Error('SillyCompanion is disconnected. Wait for the local sidecar.');
    const params = new URLSearchParams({
      token: info.token,
      filename: file.name,
      title: opts.title || '',
    });
    const resp = await fetch(`http://127.0.0.1:${info.port}/song-cover/track/import?${params.toString()}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/octet-stream' },
      body: file,
    });
    if (!resp.ok) {
      let message = `Track import failed (HTTP ${resp.status})`;
      try {
        const body = (await resp.json()) as { detail?: unknown };
        if (typeof body.detail === 'string' && body.detail) message = body.detail;
      } catch {
        /* ignore non-JSON errors */
      }
      throw new Error(message);
    }
  }
  async importCard(file: File) {
    if (file.size > MAX_CARD_BYTES) throw new Error('Character cards must be smaller than 24 MiB.');
    const bytes = new Uint8Array(await file.arrayBuffer());
    let binary = '';
    for (let i = 0; i < bytes.length; i += 8192) binary += String.fromCharCode(...bytes.subarray(i, i + 8192));
    this.send('character.import', { filename: file.name, data_base64: btoa(binary) });
  }
  private download(filename: string, data: string) {
    const bytes = Uint8Array.from(atob(data), c => c.charCodeAt(0));
    const url = URL.createObjectURL(new Blob([bytes], { type: filename.endsWith('.png') ? 'image/png' : filename.endsWith('.jsonl') ? 'application/x-ndjson' : 'application/json' }));
    const anchor = document.createElement('a'); anchor.href = url; anchor.download = filename; anchor.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
}
export const sidecar = new SidecarClient();
