import { z } from 'zod';
import { avatarPackSchema, type AlphaMask, type AvatarPack } from './avatar/types';
export type { AlphaMask, AvatarPack };
export { avatarPackSchema };

export const promptBlockSchema = z.object({
  id: z.string(),
  identifier: z.string(),
  name: z.string().optional(),
  role: z.enum(['system', 'user', 'assistant']),
  content: z.string(),
  enabled: z.boolean(),
  origin: z.string().optional(),
});
export type PromptBlock = z.infer<typeof promptBlockSchema>;

export const settingsSchema = z.object({
  user_name: z.string(), persona_description: z.string(), active_character_id: z.string().nullable(),
  model: z.string(), api_base: z.string(), api_key: z.boolean(), temperature: z.number(), top_p: z.number(),
  max_tokens: z.number(), min_p: z.number(), top_k: z.number(), repetition_penalty: z.number(),
  frequency_penalty: z.number(), presence_penalty: z.number(), max_history_messages: z.number(),
  context_limit: z.number().default(8192),
  prompt_blocks: z.array(promptBlockSchema).default([]),
  authors_note: z.string().default(''),
  authors_note_depth: z.number().default(4),
  authors_note_role: z.enum(['system', 'user', 'assistant']).default('system'),
  lorebook_scan_depth: z.number().default(4),
  lorebook_budget_tokens: z.number().default(1024),
  lorebook_recursive: z.boolean().default(true),
  lorebook_case_sensitive: z.boolean().default(false),
  lorebook_match_whole_words: z.boolean().default(false),
  main_prompt: z.string(), jailbreak_prompt: z.string(), nsfw_prompt: z.string(),
  prefer_character_prompt: z.boolean(), prefer_character_jailbreak: z.boolean(), tag_instructions: z.boolean(),
  pet_roam: z.boolean(),
  pet_perch: z.boolean().default(false),
  pet_idle_motion: z.boolean(),
  pet_reduced_motion: z.boolean().default(false),
  pet_always_on_top: z.boolean(),
  pet_blindfold: z.boolean(),
  avatar_pack_id: z.string().default('default-layered'),
  voice_enabled: z.boolean(), pc_control_enabled: z.boolean(), legacy_persona_enabled: z.boolean(),
  gemini_api_key: z.boolean(), live_model: z.string(), live_voice: z.string(),
  heartbeat_enabled: z.boolean().default(false),
  heartbeat_quiet_start: z.number().default(23),
  heartbeat_quiet_end: z.number().default(8),
  heartbeat_allow_chat: z.boolean().default(false),
  agent_tool_instructions: z.boolean().default(true),
  openclaw_enabled: z.boolean().default(false),
  openclaw_url: z.string().default('http://127.0.0.1:18800'),
  openclaw_token: z.boolean().default(false),
  openclaw_model: z.string().default('openclaw/default'),
  openclaw_require_approval: z.boolean().default(true),
});
export type Settings = z.infer<typeof settingsSchema>;
export type SettingsPatch = Partial<Omit<Settings, 'api_key' | 'gemini_api_key' | 'openclaw_token' | 'active_character_id'>> & { api_key?: string; gemini_api_key?: string; openclaw_token?: string };
export const characterSchema = z.object({ id: z.string(), name: z.string(), creator: z.string(), tags: z.array(z.string()), has_avatar: z.boolean(), updated_at: z.number() });
export type Character = z.infer<typeof characterSchema>;
/** One tool call the model made while writing a reply (approval-gated in the sidecar). */
export const toolStepSchema = z.object({
  id: z.string(), tool: z.string(), arguments: z.string(),
  status: z.enum(['running', 'done', 'denied', 'error', 'stopped']), preview: z.string(),
});
export type ToolStep = z.infer<typeof toolStepSchema>;
export const messageSchema = z.object({
  id: z.string(), chat_id: z.string(), ordinal: z.number(), role: z.enum(['user', 'assistant', 'system']),
  text: z.string(), swipe_id: z.number(), swipe_count: z.number(), emotion: z.string().nullable(), actions: z.array(z.string()), created_at: z.number(),
  tool_steps: z.array(toolStepSchema).optional(),
});
export type Message = z.infer<typeof messageSchema>;
export const chatSchema = z.object({
  id: z.string(),
  character_id: z.string(),
  title: z.string().optional(),
  parent_chat_id: z.string().nullable().optional(),
  branch_message_id: z.string().nullable().optional(),
  branch_swipe_index: z.number().nullable().optional(),
  messages: z.array(messageSchema),
});
export type Chat = z.infer<typeof chatSchema>;
export const chatSummarySchema = z.object({
  id: z.string(),
  character_id: z.string(),
  title: z.string(),
  parent_chat_id: z.string().nullable(),
  branch_message_id: z.string().nullable(),
  branch_swipe_index: z.number().nullable(),
  message_count: z.number(),
  preview: z.string(),
  created_at: z.number(),
  updated_at: z.number(),
});
export type ChatSummary = z.infer<typeof chatSummarySchema>;
export const lorebookSummarySchema = z.object({
  id: z.string(),
  name: z.string(),
  enabled: z.boolean(),
  entry_count: z.number(),
  created_at: z.number(),
  updated_at: z.number(),
});
export type LorebookSummary = z.infer<typeof lorebookSummarySchema>;
export const lorebookDetailSchema = z.object({
  id: z.string(),
  name: z.string(),
  enabled: z.boolean(),
  book: z.record(z.string(), z.unknown()),
  created_at: z.number(),
  updated_at: z.number(),
});
export type LorebookDetail = z.infer<typeof lorebookDetailSchema>;
export const companionSchema = z.object({
  status: z.string(), subtitle: z.string(), live: z.boolean(), web: z.boolean(), voice: z.boolean(), mic: z.boolean(), speaking: z.boolean(), screen: z.boolean(), pc_audio: z.boolean(), busy: z.boolean(),
  approvals: z.array(z.object({ id: z.string(), tool: z.string(), arguments: z.record(z.string(), z.unknown()), expires_at: z.number() })),
  logs: z.array(z.object({ id: z.string(), kind: z.string(), text: z.string(), created_at: z.number() })),
});
export type CompanionState = z.infer<typeof companionSchema>;
export const agentApprovalSchema = z.object({
  call_id: z.string(),
  task_id: z.string(),
  tool: z.string(),
  arguments: z.record(z.string(), z.unknown()),
  args_hash: z.string(),
  scope: z.string(),
  risk: z.string(),
  reason: z.string(),
  created_at: z.number(),
  expires_at: z.number(),
});
export type AgentApproval = z.infer<typeof agentApprovalSchema>;

export const mcpServerSchema = z.object({
  id: z.string(),
  name: z.string(),
  command: z.string(),
  args: z.array(z.string()),
  env: z.record(z.string(), z.string()),
  env_keys: z.array(z.string()).default([]),
  enabled: z.boolean(),
  require_approval: z.boolean(),
  timeout_sec: z.number(),
  status: z.string().default('disconnected'),
  error: z.string().nullable().default(null),
  tool_count: z.number().default(0),
});
export type McpServer = z.infer<typeof mcpServerSchema>;

export const mcpToolSchema = z.object({
  server_id: z.string(),
  server_name: z.string(),
  name: z.string(),
  qualified_name: z.string(),
  description: z.string(),
  input_schema: z.record(z.string(), z.unknown()),
  read_only_hint: z.boolean(),
});
export type McpTool = z.infer<typeof mcpToolSchema>;

export const heartbeatTriggerSchema = z.object({
  id: z.string(),
  name: z.string(),
  kind: z.enum(['interval', 'idle', 'app_change']),
  enabled: z.boolean(),
  interval_sec: z.number(),
  cooldown_sec: z.number(),
  match_pattern: z.string(),
  action: z.enum(['silent', 'animate', 'chat']),
  prompt: z.string(),
});
export type HeartbeatTrigger = z.infer<typeof heartbeatTriggerSchema>;

export const agentTaskSchema = z.object({
  id: z.string(),
  kind: z.string(),
  title: z.string(),
  status: z.string(),
  vision_granted: z.boolean(),
  summary: z.string(),
  created_at: z.number(),
  updated_at: z.number(),
});
export type AgentTask = z.infer<typeof agentTaskSchema>;

export const agentEventSchema = z.object({
  id: z.string(),
  task_id: z.string(),
  kind: z.string(),
  tool: z.string(),
  payload: z.record(z.string(), z.unknown()),
  created_at: z.number(),
});
export type AgentEvent = z.infer<typeof agentEventSchema>;

export const openclawStateSchema = z.object({
  enabled: z.boolean(),
  url: z.string(),
  model: z.string(),
  has_token: z.boolean(),
  require_approval: z.boolean(),
  reachable: z.boolean(),
  running: z.boolean(),
  current_goal: z.string(),
  elapsed_sec: z.number(),
  error: z.string().nullable().default(null),
  last_result: z.object({
    task_id: z.string(),
    goal: z.string(),
    ok: z.boolean(),
    output: z.string(),
    finished_at: z.number(),
  }).nullable().default(null),
});

export const agentStateSchema = z.object({
  approvals: z.array(agentApprovalSchema).default([]),
  mcp_servers: z.array(mcpServerSchema).default([]),
  mcp_tools: z.array(mcpToolSchema).default([]),
  triggers: z.array(heartbeatTriggerSchema).default([]),
  tasks: z.array(agentTaskSchema).default([]),
  openclaw: openclawStateSchema.optional(),
});
export type AgentState = z.infer<typeof agentStateSchema>;

export const snapshotSchema = z.object({
  settings: settingsSchema,
  characters: z.array(characterSchema),
  active_character_id: z.string().nullable(),
  active_chat: chatSchema.nullable(),
  chats: z.array(chatSummarySchema).default([]),
  lorebooks: z.array(lorebookSummarySchema).default([]),
  avatar_packs: z.array(avatarPackSchema).default([]),
  agent: agentStateSchema.default({ approvals: [], mcp_servers: [], mcp_tools: [], triggers: [], tasks: [] }),
  generating_chat_ids: z.array(z.string()).default([]),
  companion: companionSchema,
});
export type Snapshot = z.infer<typeof snapshotSchema>;
const promptSchema = z.object({
  chat_id: z.string(),
  messages: z.array(z.object({ role: z.string(), content: z.string(), identifier: z.string() })),
  token_estimate: z.number(),
  budget: z.record(z.string(), z.unknown()).optional(),
  lorebook: z.record(z.string(), z.unknown()).optional(),
  model: z.string().optional(),
  request: z.record(z.string(), z.unknown()).optional(),
  tools: z.array(z.string()).optional(),
  tool_note: z.string().nullable().optional(),
  usage: z.object({ prompt_tokens: z.number(), completion_tokens: z.number(), total_tokens: z.number(), measured: z.literal(true) }).optional(),
});
export type Prompt = z.infer<typeof promptSchema>;
const payloads = {
  'hello.ok': z.object({ server_version: z.string(), protocol: z.literal(1) }),
  'state.snapshot': snapshotSchema,
  'chat.opened': z.object({ chat: chatSchema }),
  'chat.list': z.object({ character_id: z.string(), chats: z.array(chatSummarySchema) }),
  'chat.exported': z.object({ chat_id: z.string(), filename: z.string(), data_base64: z.string() }),
  'chat.message': z.object({ chat_id: z.string(), message: messageSchema, streaming: z.boolean().optional() }),
  'chat.token': z.object({ chat_id: z.string(), message_id: z.string(), delta: z.string() }),
  'chat.tool': z.object({ chat_id: z.string(), message_id: z.string(), step: toolStepSchema }),
  'chat.done': z.object({ chat_id: z.string(), message: messageSchema, stopped: z.boolean() }),
  'chat.deleted': z.object({ chat_id: z.string(), message_id: z.string() }),
  'chat.error': z.object({ chat_id: z.string(), message: z.string() }),
  'avatar.emotion': z.object({ emotion: z.string(), chat_id: z.string().optional() }),
  'avatar.action': z.object({ action: z.string(), chat_id: z.string().optional() }),
  'avatar.viseme': z.object({ amplitude: z.number().min(0).max(1) }),
  'companion.state': companionSchema,
  'character.saved': z.object({ character: characterSchema }),
  'character.detail': z.object({ character_id: z.string(), card: z.record(z.string(), z.unknown()) }),
  'character.exported': z.object({ character_id: z.string(), filename: z.string(), data_base64: z.string() }),
  'lorebook.list': z.object({ lorebooks: z.array(lorebookSummarySchema) }),
  'lorebook.detail': z.object({ lorebook: lorebookDetailSchema }),
  'avatar.packs': z.object({ packs: z.array(avatarPackSchema), saved: avatarPackSchema.optional() }),
  'agent.state': agentStateSchema,
  'agent.task_events': z.object({ task_id: z.string(), events: z.array(agentEventSchema) }),
  'agent.mcp_result': z.record(z.string(), z.unknown()),
  'agent.vision_result': z.object({ task_id: z.string(), width: z.number(), height: z.number(), bytes: z.number(), mime: z.string(), data_base64: z.string() }),
  'settings.changed': z.object({ settings: settingsSchema }),
  'prompt.last': promptSchema,
  error: z.object({ message: z.string() }),
};
export type ServerEvent = { [K in keyof typeof payloads]: { v: 1; type: K; id: string; re: string | null; ts: number; payload: z.infer<(typeof payloads)[K]> } }[keyof typeof payloads];
const envelopeSchema = z.object({ v: z.literal(1), type: z.string(), id: z.string(), re: z.string().nullable(), ts: z.number(), payload: z.unknown() });
export function parseServerEvent(raw: string): ServerEvent {
  const envelope = envelopeSchema.parse(JSON.parse(raw));
  if (!(envelope.type in payloads)) throw new Error(`Unsupported event: ${envelope.type}`);
  const type = envelope.type as keyof typeof payloads;
  return { ...envelope, type, payload: payloads[type].parse(envelope.payload) } as ServerEvent;
}
export interface Requests {
  hello: { client: 'pet' | 'studio'; version: string };
  'chat.send': { chat_id?: string; text: string };
  'chat.regenerate': { chat_id: string; message_id?: string };
  'chat.swipe': { chat_id: string; message_id: string; index: number };
  'chat.edit': { chat_id: string; message_id: string; text: string };
  'chat.delete': { chat_id: string; message_id: string };
  'chat.stop': { chat_id: string };
  'chat.new': { character_id: string };
  'chat.list': { character_id: string };
  'chat.open': { chat_id: string };
  'chat.branch': { chat_id: string; message_id: string; swipe_index?: number };
  'chat.rename': { chat_id: string; title: string };
  'chat.delete_chat': { chat_id: string };
  'chat.export_jsonl': { chat_id: string };
  'chat.import_jsonl': { character_id: string; filename: string; data_base64: string };
  'character.import': { filename: string; data_base64: string };
  'character.get': { character_id: string };
  'character.update': { character_id: string; patch: Record<string, unknown> };
  'character.select': { character_id: string };
  'character.export': { character_id: string; format: 'png' | 'json' };
  'lorebook.list': Record<string, never>;
  'lorebook.get': { lorebook_id: string };
  'lorebook.save': { lorebook_id?: string | null; name: string; enabled: boolean; book: Record<string, unknown> };
  'lorebook.delete': { lorebook_id: string };
  'avatar.list': Record<string, never>;
  'avatar.save_pack': { pack_id?: string | null; manifest: Record<string, unknown>; asset_filename?: string; asset_base64?: string };
  'avatar.delete_pack': { pack_id: string };
  'agent.mcp_save': { server_id?: string | null; name: string; command: string; args: string[]; env: Record<string, string>; enabled: boolean; require_approval: boolean; timeout_sec: number };
  'agent.mcp_delete': { server_id: string };
  'agent.mcp_connect': { server_id: string };
  'agent.mcp_disconnect': { server_id: string };
  'agent.mcp_call': { server_id: string; tool_name: string; arguments: Record<string, unknown> };
  'agent.approval_decide': { call_id: string; allow: boolean };
  'agent.trigger_save': { trigger_id?: string | null; name: string; kind: 'interval' | 'idle' | 'app_change'; enabled: boolean; interval_sec: number; cooldown_sec: number; match_pattern: string; action: 'silent' | 'animate' | 'chat'; prompt: string };
  'agent.trigger_delete': { trigger_id: string };
  'agent.trigger_run': { trigger_id: string };
  'agent.task_events': { task_id: string };
  'agent.vision_capture': { max_width?: number };
  'agent.openclaw_ping': Record<string, never>;
  'agent.openclaw_run': { goal: string; chat_id?: string | null };
  'settings.update': { patch: SettingsPatch };
  'prompt.inspect': { chat_id: string };
  'companion.control': { action: CompanionAction; text?: string };
  'approval.decide': { call_id: string; allow: boolean };
}
export type CompanionAction = 'start_live' | 'stop_live' | 'ptt_start' | 'ptt_stop' | 'mic_start' | 'mic_stop' | 'install_whisper' | 'check_screen' | 'share_screen' | 'listen_pc' | 'stop_screen' | 'stop_pc' | 'web_start' | 'web_login' | 'web_finish' | 'web_stop' | 'poke' | 'grab' | 'stop_speaking';
export interface SidecarInfo { port: number; token: string; ready: boolean; state: 'starting' | 'ready' | 'crashed'; error: string | null }
export interface HitRegion { x: number; y: number; width: number; height: number; mask?: AlphaMask }
