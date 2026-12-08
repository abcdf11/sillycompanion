import { create } from 'zustand';
import type { AgentEvent, AudioDevice, Chat, DataBankHit, LorebookDetail, MemoryEpisode, Message, Prompt, ServerEvent, SidecarInfo, Snapshot } from '../protocol';

type Connection = 'connecting' | 'connected' | 'disconnected';
interface AppState {
  connection: Connection; info: SidecarInfo | null; snapshot: Snapshot | null;
  error: string | null; prompt: Prompt | null; emotion: string; action: { name: string; sequence: number };
  generating: string[];
  editingCard: { character_id: string; card: Record<string, unknown> } | null;
  activeLorebook: LorebookDetail | null;
  taskEvents: { task_id: string; events: AgentEvent[] } | null;
  lastMcpResult: Record<string, unknown> | null;
  lastVisionShot: { task_id: string; width: number; height: number; bytes: number; mime: string; data_base64: string } | null;
  memoryList: { backend: string; count: number; episodes: MemoryEpisode[] } | null;
  memorySearch: { query: string; episodes: MemoryEpisode[] } | null;
  workbenchModels: string[];
  databankHits: DataBankHit[];
  lastScriptResult: { output: string; pipe: string; steps: Array<{ command: string; result: string }> } | null;
  lastImage: { filename: string; mime?: string; prompt: string; provider: string; requested_provider?: string; fallback_used?: boolean; fallback_reason?: string; bytes: number } | null;
  imageModels: { provider: string; models: string[]; samplers: string[]; loras: string[]; error?: string | null } | null;
  lastVisionCaption: { filename: string; caption: string; provider: string; fallback_used?: boolean; fallback_reason?: string } | null;
  translations: Record<string, { text: string; target_lang: string; provider: string }>;
  audioDevices: { inputs: AudioDevice[]; outputs: AudioDevice[]; error?: string | null } | null;
  songCoverStatus: { reachable: boolean; url: string; gradio: boolean; endpoints: string[]; error: string | null } | null;
  setConnection: (connection: Connection, info?: SidecarInfo) => void;
  setError: (error: string | null) => void;
  clearPrompt: () => void;
  clearEditingCard: () => void;
  clearActiveLorebook: () => void;
  receive: (event: ServerEvent) => void;
}
function replaceMessage(chat: Chat, message: Message): Chat {
  const found = chat.messages.some(m => m.id === message.id);
  return { ...chat, messages: (found ? chat.messages.map(m => m.id === message.id ? message : m) : [...chat.messages, message]).sort((a, b) => a.ordinal - b.ordinal) };
}
export const useApp = create<AppState>((set) => ({
  connection: 'connecting', info: null, snapshot: null, error: null, prompt: null, emotion: 'NEUTRAL', action: { name: 'IDLE', sequence: 0 }, generating: [],
  editingCard: null, activeLorebook: null, taskEvents: null, lastMcpResult: null, lastVisionShot: null, memoryList: null, memorySearch: null,
  workbenchModels: [], databankHits: [], lastScriptResult: null, lastImage: null, imageModels: null, lastVisionCaption: null, translations: {}, audioDevices: null, songCoverStatus: null,
  setConnection: (connection, info) => set(s => ({ connection, info: info ?? s.info })),
  setError: error => set({ error }), clearPrompt: () => set({ prompt: null }),
  clearEditingCard: () => set({ editingCard: null }),
  clearActiveLorebook: () => set({ activeLorebook: null }),
  receive: event => set(state => {
    const p = event.payload;
    if (event.type === 'state.snapshot') return { snapshot: event.payload, generating: event.payload.generating_chat_ids, emotion: event.payload.active_chat?.messages.filter(m => m.role === 'assistant').at(-1)?.emotion ?? 'NEUTRAL' };
    if (event.type === 'error' || event.type === 'chat.error') {
      return { error: event.payload.message, generating: event.type === 'chat.error' ? state.generating.filter(id => id !== event.payload.chat_id) : state.generating };
    }
    if (event.type === 'prompt.last') return { prompt: event.payload };
    if (event.type === 'character.detail') return { editingCard: event.payload };
    if (event.type === 'lorebook.detail') return { activeLorebook: event.payload.lorebook };
    if (event.type === 'agent.task_events') return { taskEvents: event.payload };
    if (event.type === 'agent.mcp_result') return { lastMcpResult: event.payload };
    if (event.type === 'agent.vision_result') return { lastVisionShot: event.payload };
    if (event.type === 'memory.list') return { memoryList: event.payload, snapshot: state.snapshot ? { ...state.snapshot, memory: { enabled: state.snapshot.settings.memory_enabled, backend: event.payload.backend, count: event.payload.count } } : state.snapshot };
    if (event.type === 'memory.results') return { memorySearch: event.payload };
    if (event.type === 'backend.models') return { workbenchModels: event.payload.models };
    if (event.type === 'databank.results') return { databankHits: event.payload.hits };
    if (event.type === 'script.result') return { lastScriptResult: event.payload };
    if (event.type === 'image.generated') return { lastImage: event.payload };
    if (event.type === 'image.models') return { imageModels: event.payload };
    if (event.type === 'vision.captioned') return { lastVisionCaption: event.payload };
    if (event.type === 'audio.devices') return { audioDevices: event.payload };
    if (event.type === 'song_cover.status') return { songCoverStatus: event.payload };
    if (event.type === 'translate.result') {
      const mid = event.payload.message_id || '__manual__';
      return { translations: { ...state.translations, [mid]: { text: event.payload.text, target_lang: event.payload.target_lang, provider: event.payload.provider } } };
    }
    if (event.type === 'avatar.emotion') {
      if (event.payload.chat_id && event.payload.chat_id !== state.snapshot?.active_chat?.id) return {};
      return { emotion: event.payload.emotion };
    }
    if (event.type === 'avatar.action') {
      if (event.payload.chat_id && event.payload.chat_id !== state.snapshot?.active_chat?.id) return {};
      return { action: { name: event.payload.action, sequence: state.action.sequence + 1 } };
    }
    if (!state.snapshot) return {};
    const snapshot = state.snapshot;
    if (event.type === 'companion.state') return { snapshot: { ...snapshot, companion: event.payload } };
    if (event.type === 'chat.list') return { snapshot: { ...snapshot, chats: event.payload.chats } };
    if (event.type === 'lorebook.list') return { snapshot: { ...snapshot, lorebooks: event.payload.lorebooks } };
    if (event.type === 'avatar.packs') return { snapshot: { ...snapshot, avatar_packs: event.payload.packs, cubism_core_installed: event.payload.cubism_core_installed ?? snapshot.cubism_core_installed } };
    if (event.type === 'agent.state') return { snapshot: { ...snapshot, agent: event.payload } };
    if (event.type === 'workbench.state') return { snapshot: { ...snapshot, workbench: event.payload } };
    if (event.type === 'sing_along.state') {
      if (!snapshot.workbench) return {};
      return { snapshot: { ...snapshot, workbench: { ...snapshot.workbench, sing_along: event.payload } } };
    }
    if (event.type === 'chat.opened') return { snapshot: { ...snapshot, active_character_id: event.payload.chat.character_id, active_chat: event.payload.chat }, prompt: null, emotion: event.payload.chat.messages.at(-1)?.emotion ?? 'NEUTRAL' };
    if (event.type === 'settings.changed') return { snapshot: { ...snapshot, settings: event.payload.settings } };
    if (event.type === 'character.saved') return { snapshot: { ...snapshot, characters: [...snapshot.characters.filter(c => c.id !== event.payload.character.id), event.payload.character].sort((a, b) => a.name.localeCompare(b.name)) } };
    if (!('chat_id' in p)) return {};
    let generating = state.generating;
    if (event.type === 'chat.message' && event.payload.streaming) generating = [...new Set([...generating, event.payload.chat_id])];
    if (event.type === 'chat.done') generating = generating.filter(id => id !== event.payload.chat_id);
    if (!snapshot.active_chat || p.chat_id !== snapshot.active_chat.id) return { generating };
    let chat = snapshot.active_chat;
    if (event.type === 'chat.message' || event.type === 'chat.done') chat = replaceMessage(chat, event.payload.message);
    if (event.type === 'chat.token') chat = { ...chat, messages: chat.messages.map(m => m.id === event.payload.message_id ? { ...m, text: m.text + event.payload.delta } : m) };
    if (event.type === 'chat.tool') {
      const step = event.payload.step;
      chat = { ...chat, messages: chat.messages.map(m => {
        if (m.id !== event.payload.message_id) return m;
        const steps = m.tool_steps ?? [];
        const known = steps.some(s => s.id === step.id);
        return { ...m, tool_steps: known ? steps.map(s => s.id === step.id ? step : s) : [...steps, step] };
      }) };
    }
    if (event.type === 'chat.deleted') chat = { ...chat, messages: chat.messages.filter(m => m.id !== event.payload.message_id) };
    if (event.type === 'chat.summary') chat = { ...chat, summary: event.payload.summary, summary_through_ordinal: event.payload.summary_through_ordinal };
    return { generating, snapshot: { ...snapshot, active_chat: chat } };
  }),
}));
