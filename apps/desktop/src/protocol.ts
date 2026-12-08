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

export const liveProfileSchema = z.object({
  id: z.string(),
  name: z.string(),
  protocol: z.enum(['gemini', 'openai', 'grok', 'haru', 'speech_cpp', 'moshi']),
  model: z.string(),
  voice: z.string(),
  endpoint: z.string(),
  model_path: z.string().default(''),
  server_command: z.string().default(''),
  ref_audio_path: z.string().default(''),
  sample_rate: z.number().default(24000),
  frame_ms: z.number().default(133),
  full_duplex: z.boolean().default(true),
  has_api_key: z.boolean(),
});
export type LiveProfile = z.infer<typeof liveProfileSchema>;
export type LiveProfileDraft = {
  id?: string;
  name: string;
  protocol: LiveProfile['protocol'];
  model: string;
  voice: string;
  endpoint: string;
  api_key?: string;
  model_path?: string;
  server_command?: string;
  ref_audio_path?: string;
  sample_rate?: number;
  frame_ms?: number;
  full_duplex?: boolean;
};

export const settingsSchema = z.object({
  user_name: z.string(), persona_description: z.string(), active_character_id: z.string().nullable(),
  model: z.string(), api_base: z.string(), api_key: z.boolean(), temperature: z.number(), top_p: z.number(),
  api_mode: z.enum(['chat', 'text']).default('chat'),
  backend: z.enum(['litellm', 'koboldcpp', 'llamacpp', 'ooba_text', 'novelai', 'horde']).default('litellm'),
  instruct_template: z.string().default('chatml'),
  novelai_api_key: z.boolean().default(false),
  horde_api_key: z.boolean().default(false),
  typical_p: z.number().default(1),
  top_a: z.number().default(0),
  tfs: z.number().default(1),
  smoothing_factor: z.number().default(0),
  mirostat_mode: z.number().default(0),
  mirostat_tau: z.number().default(5),
  mirostat_eta: z.number().default(0.1),
  dry_multiplier: z.number().default(0),
  dry_base: z.number().default(1.75),
  dry_allowed_length: z.number().default(2),
  xtc_threshold: z.number().default(0.1),
  xtc_probability: z.number().default(0),
  banned_tokens: z.string().default(''),
  stop_strings: z.string().default(''),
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
  lorebook_use_group_scoring: z.boolean().default(false),
  active_preset_id: z.string().default(''),
  lorebook_vector_enabled: z.boolean().default(false),
  lorebook_vector_top_k: z.number().default(3),
  lorebook_vector_threshold: z.number().default(0.25),
  auto_summarize_enabled: z.boolean().default(false),
  auto_summarize_every: z.number().default(20),
  summary_prompt: z.string().default(''),
  main_prompt: z.string(), jailbreak_prompt: z.string(), nsfw_prompt: z.string(),
  prefer_character_prompt: z.boolean(), prefer_character_jailbreak: z.boolean(), tag_instructions: z.boolean(),
  pet_roam: z.boolean(),
  pet_perch: z.boolean().default(false),
  pet_idle_motion: z.boolean(),
  pet_reduced_motion: z.boolean().default(false),
  pet_always_on_top: z.boolean(),
  pet_blindfold: z.boolean(),
  share_active_window: z.boolean().default(false),
  avatar_pack_id: z.string().default('default-layered'),
  voice_enabled: z.boolean(),
  tts_provider: z.enum(['edge', 'kokoro', 'elevenlabs', 'gpt_sovits', 'local']).default('edge'),
  tts_voice: z.string().default('en-US-AnaNeural'),
  local_tts_model_id: z.string().default(''),
  local_tts_speed: z.number().default(1),
  kokoro_url: z.string().default('http://127.0.0.1:8880'),
  kokoro_voice: z.string().default('af_heart'),
  elevenlabs_api_key: z.boolean().default(false),
  elevenlabs_voice_id: z.string().default('21m00Tcm4TlvDq8ikWAM'),
  elevenlabs_model_id: z.string().default('eleven_flash_v2_5'),
  gpt_sovits_url: z.string().default('http://127.0.0.1:9880'),
  gpt_sovits_ref_audio: z.string().default(''),
  gpt_sovits_prompt_text: z.string().default(''),
  gpt_sovits_lang: z.string().default('en'),
  audio_input_device: z.string().default(''),
  audio_output_device: z.string().default(''),
  pc_control_enabled: z.boolean(), legacy_persona_enabled: z.boolean(),
  gemini_api_key: z.boolean(), live_model: z.string(), live_voice: z.string(),
  live_profile_id: z.string().default(''), live_profiles: z.array(liveProfileSchema).default([]),
  live_auto_start: z.boolean().default(false),
  live_continuous_screen: z.boolean().default(false),
  live_continuous_pc_audio: z.boolean().default(false),
  heartbeat_enabled: z.boolean().default(false),
  heartbeat_quiet_start: z.number().default(23),
  heartbeat_quiet_end: z.number().default(8),
  heartbeat_allow_chat: z.boolean().default(false),
  agent_tool_instructions: z.boolean().default(true),
  agent_max_steps: z.number().default(20),
  openclaw_enabled: z.boolean().default(false),
  openclaw_url: z.string().default('http://127.0.0.1:18800'),
  openclaw_token: z.boolean().default(false),
  openclaw_model: z.string().default('openclaw/default'),
  openclaw_require_approval: z.boolean().default(true),
  openclaw_timeout_sec: z.number().default(900),
  memory_enabled: z.boolean().default(false),
  memory_top_k: z.number().default(4),
  memory_embedding_model: z.string().default(''),
  databank_enabled: z.boolean().default(false),
  databank_top_k: z.number().default(4),
  image_provider: z.enum(['pollinations', 'a1111', 'comfyui', 'sd_cpp', 'openai']).default('pollinations'),
  image_url: z.string().default(''),
  image_api_key: z.boolean().default(false),
  image_model: z.string().default(''),
  image_negative_prompt: z.string().default('blurry, low quality, deformed, watermark'),
  image_prompt_prefix: z.string().default(''),
  image_prompt_suffix: z.string().default(''),
  image_width: z.number().default(768),
  image_height: z.number().default(768),
  image_steps: z.number().default(24),
  image_cfg: z.number().default(7),
  image_sampler: z.string().default(''),
  image_seed: z.number().default(-1),
  image_comfy_workflow_json: z.string().default(''),
  image_sd_cpp_args: z.string().default(''),
  image_fallback_free: z.boolean().default(true),
  vision_mode: z.enum(['auto', 'native', 'caption']).default('auto'),
  vision_model: z.string().default(''),
  vision_api_base: z.string().default(''),
  vision_api_key: z.boolean().default(false),
  vision_prompt: z.string().default(''),
  vision_max_edge: z.number().default(1024),
  vision_max_images: z.number().default(4),
  vision_fallback_free: z.boolean().default(true),
  translate_provider: z.enum(['llm', 'libretranslate', 'deepl']).default('llm'),
  translate_url: z.string().default(''),
  translate_api_key: z.boolean().default(false),
  translate_target_lang: z.string().default('en'),
  ui_language: z.string().default('en'),
  active_theme_id: z.string().default('builtin-default'),
  theme_custom_css_enabled: z.boolean().default(true),
});
export type Settings = z.infer<typeof settingsSchema>;
export type SettingsPatch = Partial<Omit<Settings, 'api_key' | 'gemini_api_key' | 'openclaw_token' | 'elevenlabs_api_key' | 'novelai_api_key' | 'horde_api_key' | 'image_api_key' | 'vision_api_key' | 'translate_api_key' | 'active_character_id' | 'live_profiles'>> & {
  api_key?: string; gemini_api_key?: string; openclaw_token?: string; elevenlabs_api_key?: string;
  novelai_api_key?: string; horde_api_key?: string; image_api_key?: string; vision_api_key?: string; translate_api_key?: string;
};
export const attachmentSchema = z.object({
  filename: z.string(),
  mime: z.string().default('image/png'),
  width: z.number().default(0),
  height: z.number().default(0),
  caption: z.string().default(''),
  kind: z.enum(['attachment', 'generated']).default('attachment'),
  prompt: z.string().default(''),
});
export type MessageAttachment = z.infer<typeof attachmentSchema>;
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
  attachments: z.array(attachmentSchema).optional(),
  speaker_id: z.string().nullable().optional(),
  speaker_name: z.string().nullable().optional(),
});
export type Message = z.infer<typeof messageSchema>;
export const chatSchema = z.object({
  id: z.string(),
  character_id: z.string(),
  title: z.string().optional(),
  parent_chat_id: z.string().nullable().optional(),
  branch_message_id: z.string().nullable().optional(),
  branch_swipe_index: z.number().nullable().optional(),
  summary: z.string().optional(),
  summary_through_ordinal: z.number().optional(),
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
  live_protocol: z.enum(['', 'chat', 'gemini', 'openai', 'grok', 'haru', 'speech_cpp', 'moshi']).default(''),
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
  active_scopes: z.array(z.object({ task_id: z.string(), scope: z.string(), expires_at: z.number() })).default([]),
  mcp_servers: z.array(mcpServerSchema).default([]),
  mcp_tools: z.array(mcpToolSchema).default([]),
  triggers: z.array(heartbeatTriggerSchema).default([]),
  tasks: z.array(agentTaskSchema).default([]),
  openclaw: openclawStateSchema.optional(),
});
export type AgentState = z.infer<typeof agentStateSchema>;

export const memoryEpisodeSchema = z.object({
  id: z.string(),
  character_id: z.string(),
  chat_id: z.string(),
  message_id: z.string(),
  text: z.string(),
  summary: z.string(),
  created_at: z.number(),
  score: z.number().optional(),
});
export type MemoryEpisode = z.infer<typeof memoryEpisodeSchema>;

export const providerCatalogItemSchema = z.object({
  id: z.string(),
  name: z.string(),
  backend: z.enum(['litellm', 'koboldcpp', 'llamacpp', 'ooba_text', 'novelai', 'horde']),
  api_mode: z.enum(['chat', 'text']),
  model: z.string(),
  api_base: z.string(),
  requires_key: z.boolean(),
  supports_tools: z.boolean(),
});
export type ProviderCatalogItem = z.infer<typeof providerCatalogItemSchema>;

export const modelPresetSchema = z.object({
  id: z.string(),
  name: z.string(),
  description: z.string(),
  patch: z.record(z.string(), z.unknown()),
});
export type ModelPreset = z.infer<typeof modelPresetSchema>;

export const instructTemplateSchema = z.object({
  id: z.string(),
  name: z.string(),
});

export const regexScriptSchema = z.object({
  id: z.string(),
  name: z.string(),
  enabled: z.boolean(),
  find_regex: z.string(),
  replace_string: z.string(),
  placement: z.array(z.enum(['user_input', 'ai_output', 'prompt'])),
  min_depth: z.number(),
  max_depth: z.number(),
  trim_strings: z.array(z.string()),
  sort_order: z.number().optional(),
});
export type RegexScript = z.infer<typeof regexScriptSchema>;

export const quickReplySchema = z.object({
  id: z.string(),
  label: z.string(),
  command: z.string(),
  icon: z.string(),
  enabled: z.boolean(),
});
export type QuickReply = z.infer<typeof quickReplySchema>;

export const groupChatSchema = z.object({
  id: z.string(),
  name: z.string(),
  member_ids: z.array(z.string()),
  muted_ids: z.array(z.string()),
  activation_strategy: z.enum(['natural', 'list', 'pooled', 'manual']),
  allow_self_responses: z.boolean(),
  chat_id: z.string(),
});
export type GroupChat = z.infer<typeof groupChatSchema>;

export const databankDocSchema = z.object({
  id: z.string(),
  name: z.string(),
  scope: z.enum(['global', 'character', 'chat']),
  scope_id: z.string(),
  enabled: z.boolean(),
  chunk_count: z.number(),
  char_count: z.number(),
  created_at: z.number(),
});
export type DataBankDoc = z.infer<typeof databankDocSchema>;

export const databankHitSchema = z.object({
  doc_id: z.string(),
  name: z.string(),
  scope: z.string(),
  chunk_index: z.number(),
  score: z.number(),
  text: z.string(),
});
export type DataBankHit = z.infer<typeof databankHitSchema>;

export const savedPresetSchema = z.object({
  id: z.string(),
  name: z.string(),
  kind: z.string().default('chat_completion'),
  data: z.record(z.string(), z.unknown()).default({}),
  created_at: z.number(),
  updated_at: z.number(),
});
export type SavedPreset = z.infer<typeof savedPresetSchema>;

export const themeItemSchema = z.object({
  id: z.string(),
  name: z.string(),
  builtin: z.boolean().default(false),
  data: z.record(z.string(), z.unknown()).default({}),
  warnings: z.array(z.string()).default([]),
  created_at: z.number().default(0),
  updated_at: z.number().default(0),
});
export type ThemeItem = z.infer<typeof themeItemSchema>;

export const ttsModelSchema = z.object({
  id: z.string(),
  name: z.string(),
  engine: z.string(),
  source: z.string().default('imported'),
  voice: z.string().default(''),
  prompt_text: z.string().default(''),
  lang: z.string().default('en'),
  files: z.array(z.string()).default([]),
  model_file: z.string().default(''),
  config_file: z.string().default(''),
  voices_file: z.string().default(''),
  ref_audio_file: z.string().default(''),
  total_bytes: z.number().default(0),
  created_at: z.number().default(0),
  updated_at: z.number().default(0),
});
export type LocalTtsModel = z.infer<typeof ttsModelSchema>;

export const s2sModelSchema = z.object({
  id: z.string(),
  name: z.string(),
  engine: z.string(),
  protocol: z.enum(['haru', 'speech_cpp', 'moshi']).default('haru'),
  endpoint: z.string().default(''),
  model_path: z.string().default(''),
  server_command: z.string().default(''),
  ref_audio_path: z.string().default(''),
  sample_rate: z.number().default(24000),
  frame_ms: z.number().default(133),
  full_duplex: z.boolean().default(true),
  created_at: z.number().default(0),
  updated_at: z.number().default(0),
});
export type LocalS2sModel = z.infer<typeof s2sModelSchema>;

export const songCoverModelSchema = z.object({
  id: z.string(),
  name: z.string(),
  engine: z.string(),
  source: z.string().default('imported'),
  model_path: z.string().default(''),
  index_path: z.string().default(''),
  ref_audio_path: z.string().default(''),
  api_url: z.string().default(''),
  command_template: z.string().default(''),
  default_pitch: z.number().default(0),
  f0_method: z.string().default('rmvpe'),
  created_at: z.number().default(0),
  updated_at: z.number().default(0),
});
export type SongCoverModel = z.infer<typeof songCoverModelSchema>;

export const songCoverTrackSchema = z.object({
  id: z.string(),
  title: z.string(),
  filename: z.string(),
  model_id: z.string().default(''),
  model_name: z.string().default(''),
  pitch_shift: z.number().default(0),
  duration_sec: z.number().default(0),
  bytes: z.number().default(0),
  created_at: z.number().default(0),
});
export type SongCoverTrack = z.infer<typeof songCoverTrackSchema>;

export const singAlongStateSchema = z.object({
  running: z.boolean().default(false),
  state: z.string().default('idle'),
  model_id: z.string().default(''),
  model_name: z.string().default(''),
  chunk_sec: z.number().default(0.2),
  block_sec: z.number().default(0.2),
  context_sec: z.number().default(0.5),
  crossfade_ms: z.number().default(60),
  pitch_shift: z.number().default(0),
  index_rate: z.number().default(0.5),
  f0_method: z.string().default('fcpe'),
  isolate_vocals: z.boolean().default(true),
  separate_vocals: z.boolean().default(false),
  echo_safe: z.boolean().default(true),
  vocal_gain: z.number().default(0.85),
  music_passthrough: z.boolean().default(false),
  music_gain: z.number().default(1),
  remove_original_vocals: z.boolean().default(true),
  capture_device: z.string().default(''),
  chunks_sung: z.number().default(0),
  last_latency_ms: z.number().default(0),
  estimated_delay_ms: z.number().default(0),
  underruns: z.number().default(0),
  echo_locked: z.boolean().default(false),
  error: z.string().nullable().default(null),
});
export type SingAlongState = z.infer<typeof singAlongStateSchema>;

export const workbenchStateSchema = z.object({
  providers: z.array(providerCatalogItemSchema).default([]),
  model_presets: z.array(modelPresetSchema).default([]),
  instruct_templates: z.array(instructTemplateSchema).default([]),
  regex_scripts: z.array(regexScriptSchema).default([]),
  quick_replies: z.array(quickReplySchema).default([]),
  groups: z.array(groupChatSchema).default([]),
  databank_docs: z.array(databankDocSchema).default([]),
  saved_presets: z.array(savedPresetSchema).default([]),
  themes: z.array(themeItemSchema).default([]),
  tts_models: z.array(ttsModelSchema).default([]),
  s2s_models: z.array(s2sModelSchema).default([]),
  song_cover_models: z.array(songCoverModelSchema).default([]),
  song_cover_tracks: z.array(songCoverTrackSchema).default([]),
  sing_along: singAlongStateSchema.optional(),
});
export type WorkbenchState = z.infer<typeof workbenchStateSchema>;

export const snapshotSchema = z.object({
  settings: settingsSchema,
  characters: z.array(characterSchema),
  active_character_id: z.string().nullable(),
  active_chat: chatSchema.nullable(),
  chats: z.array(chatSummarySchema).default([]),
  lorebooks: z.array(lorebookSummarySchema).default([]),
  avatar_packs: z.array(avatarPackSchema).default([]),
  cubism_core_installed: z.boolean().default(false),
  agent: agentStateSchema.default({ approvals: [], active_scopes: [], mcp_servers: [], mcp_tools: [], triggers: [], tasks: [] }),
  generating_chat_ids: z.array(z.string()).default([]),
  companion: companionSchema,
  memory: z.object({ enabled: z.boolean(), backend: z.string(), count: z.number() }).optional(),
  workbench: workbenchStateSchema.optional(),
});
export type Snapshot = z.infer<typeof snapshotSchema>;
const promptSchema = z.object({
  chat_id: z.string(),
  messages: z.array(z.object({ role: z.string(), content: z.string(), identifier: z.string() })),
  token_estimate: z.number(),
  budget: z.record(z.string(), z.unknown()).optional(),
  lorebook: z.record(z.string(), z.unknown()).optional(),
  memory: z.array(memoryEpisodeSchema).optional(),
  databank: z.array(databankHitSchema).optional(),
  model: z.string().optional(),
  request: z.record(z.string(), z.unknown()).optional(),
  tools: z.array(z.string()).optional(),
  tool_note: z.string().nullable().optional(),
  usage: z.object({ prompt_tokens: z.number(), completion_tokens: z.number(), total_tokens: z.number(), measured: z.literal(true) }).optional(),
});
export type Prompt = z.infer<typeof promptSchema>;
export const audioDeviceSchema = z.object({
  id: z.string(),
  spec: z.string().default(''),
  name: z.string(),
  hostapi: z.string().default(''),
  is_default: z.boolean().default(false),
});
export type AudioDevice = z.infer<typeof audioDeviceSchema>;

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
  'chat.summary': z.object({ chat_id: z.string(), summary: z.string(), summary_through_ordinal: z.number().default(0) }),
  'avatar.emotion': z.object({ emotion: z.string(), chat_id: z.string().optional() }),
  'avatar.action': z.object({ action: z.string(), chat_id: z.string().optional() }),
  'avatar.viseme': z.object({ amplitude: z.number().min(0).max(1), viseme: z.enum(['sil', 'aa', 'ih', 'ou', 'ee', 'oh']).optional() }),
  'companion.state': companionSchema,
  'audio.devices': z.object({ inputs: z.array(audioDeviceSchema), outputs: z.array(audioDeviceSchema), error: z.string().nullable().optional() }),
  'character.saved': z.object({ character: characterSchema }),
  'character.detail': z.object({ character_id: z.string(), card: z.record(z.string(), z.unknown()) }),
  'character.exported': z.object({ character_id: z.string(), filename: z.string(), data_base64: z.string() }),
  'lorebook.list': z.object({ lorebooks: z.array(lorebookSummarySchema) }),
  'lorebook.detail': z.object({ lorebook: lorebookDetailSchema }),
  'avatar.packs': z.object({ packs: z.array(avatarPackSchema), saved: avatarPackSchema.optional(), cubism_core_installed: z.boolean().optional() }),
  'agent.state': agentStateSchema,
  'agent.task_events': z.object({ task_id: z.string(), events: z.array(agentEventSchema) }),
  'agent.mcp_result': z.record(z.string(), z.unknown()),
  'agent.vision_result': z.object({ task_id: z.string(), width: z.number(), height: z.number(), bytes: z.number(), mime: z.string(), data_base64: z.string() }),
  'preset.exported': z.object({ filename: z.string(), data_base64: z.string() }),
  'theme.exported': z.object({ filename: z.string(), data_base64: z.string() }),
  'memory.list': z.object({ backend: z.string(), count: z.number(), episodes: z.array(memoryEpisodeSchema) }),
  'memory.results': z.object({ query: z.string(), episodes: z.array(memoryEpisodeSchema) }),
  'backend.models': z.object({ models: z.array(z.string()) }),
  'song_cover.status': z.object({ reachable: z.boolean(), url: z.string(), gradio: z.boolean(), endpoints: z.array(z.string()).default([]), error: z.string().nullable().default(null) }),
  'sing_along.state': singAlongStateSchema,
  'workbench.state': workbenchStateSchema,
  'image.generated': z.object({
    filename: z.string(),
    mime: z.string().optional(),
    prompt: z.string(),
    provider: z.string(),
    requested_provider: z.string().optional(),
    fallback_used: z.boolean().optional(),
    fallback_reason: z.string().optional(),
    bytes: z.number(),
  }),
  'image.models': z.object({
    provider: z.string(),
    models: z.array(z.string()).default([]),
    samplers: z.array(z.string()).default([]),
    loras: z.array(z.string()).default([]),
    error: z.string().nullable().default(null),
  }),
  'vision.captioned': z.object({
    filename: z.string(),
    caption: z.string(),
    provider: z.string(),
    fallback_used: z.boolean().optional(),
    fallback_reason: z.string().optional(),
  }),
  'translate.result': z.object({ text: z.string(), target_lang: z.string(), provider: z.string(), message_id: z.string().optional() }),
  'script.result': z.object({ output: z.string(), pipe: z.string(), steps: z.array(z.object({ command: z.string(), result: z.string() })) }),
  'databank.results': z.object({ query: z.string(), hits: z.array(databankHitSchema) }),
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
  'chat.send': { chat_id?: string; text: string; attachments?: MessageAttachment[] };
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
  'avatar.save_pack': { pack_id?: string | null; manifest: Record<string, unknown>; asset_filename?: string; asset_base64?: string; assets?: Array<{ path: string; data_base64: string }> };
  'avatar.upload_cubism_core': { filename: string; data_base64: string };
  'avatar.delete_pack': { pack_id: string };
  'agent.mcp_save': { server_id?: string | null; name: string; command: string; args: string[]; env: Record<string, string>; enabled: boolean; require_approval: boolean; timeout_sec: number };
  'agent.mcp_delete': { server_id: string };
  'agent.mcp_connect': { server_id: string };
  'agent.mcp_disconnect': { server_id: string };
  'agent.mcp_call': { server_id: string; tool_name: string; arguments: Record<string, unknown> };
  'agent.approval_decide': { call_id: string; allow: boolean; grant_scope_sec?: number };
  'agent.revoke_scopes': Record<string, never>;
  'agent.trigger_save': { trigger_id?: string | null; name: string; kind: 'interval' | 'idle' | 'app_change'; enabled: boolean; interval_sec: number; cooldown_sec: number; match_pattern: string; action: 'silent' | 'animate' | 'chat'; prompt: string };
  'agent.trigger_delete': { trigger_id: string };
  'agent.trigger_run': { trigger_id: string };
  'agent.task_events': { task_id: string };
  'agent.vision_capture': { max_width?: number };
  'agent.openclaw_ping': Record<string, never>;
  'agent.openclaw_run': { goal: string; chat_id?: string | null };
  'agent.openclaw_cancel': Record<string, never>;
  'preset.import': { preset: Record<string, unknown> };
  'preset.export': { name?: string };
  'preset.save': { preset_id?: string | null; name: string; kind?: 'chat_completion' | 'instruct' | 'sampler' | 'full'; data?: Record<string, unknown> };
  'preset.apply': { preset_id: string };
  'preset.delete': { preset_id: string };
  'theme.import': { theme: Record<string, unknown>; filename?: string };
  'theme.save': { theme_id?: string | null; name: string; data: Record<string, unknown> };
  'theme.apply': { theme_id: string };
  'theme.delete': { theme_id: string };
  'theme.reset': Record<string, never>;
  'theme.export': { theme_id?: string | null };
  'chat.summarize': { chat_id: string };
  'chat.set_summary': { chat_id: string; summary: string };
  'memory.list': { character_id?: string | null; limit?: number };
  'memory.search': { query: string; character_id?: string | null; limit?: number };
  'memory.delete': { memory_id: string };
  'memory.clear': { character_id?: string | null };
  'memory.reindex': { character_id?: string | null; limit?: number };
  'backend.list_models': { backend?: string; api_base?: string; api_key?: string };
  'preset.apply_family': { preset_id: string };
  'regex.save': { script_id?: string | null; name: string; enabled?: boolean; find_regex: string; replace_string?: string; placement?: Array<'user_input' | 'ai_output' | 'prompt'>; min_depth?: number; max_depth?: number; trim_strings?: string[] };
  'regex.delete': { script_id: string };
  'quickreply.save': { reply_id?: string | null; label: string; command: string; icon?: string; enabled?: boolean };
  'quickreply.delete': { reply_id: string };
  'script.run': { script: string; chat_id?: string | null };
  'group.save': { group_id?: string | null; name: string; member_ids: string[]; muted_ids?: string[]; activation_strategy?: 'natural' | 'list' | 'pooled' | 'manual'; allow_self_responses?: boolean };
  'group.delete': { group_id: string };
  'group.open': { group_id: string };
  'group.trigger': { group_id: string; character_id?: string | null };
  'databank.upload': { name: string; content: string; scope?: 'global' | 'character' | 'chat'; scope_id?: string };
  'databank.toggle': { doc_id: string; enabled?: boolean };
  'databank.delete': { doc_id: string };
  'databank.search': { query: string; character_id?: string | null; chat_id?: string | null; limit?: number };
  'image.generate': { prompt: string; chat_id?: string | null; mode?: 'prompt' | 'scene' | 'you' | 'me' | 'background' | 'last' };
  'image.list_models': { provider?: 'pollinations' | 'a1111' | 'comfyui' | 'sd_cpp' | 'openai'; url?: string; model?: string };
  'vision.caption': { filename: string; kind?: 'attachment' | 'generated'; prompt?: string };
  'translate.run': { text: string; target_lang?: string; message_id?: string | null };
  'tts.register_path': { model_path: string; name?: string; engine?: 'auto' | 'piper_onnx' | 'kokoro_onnx' | 'gpt_sovits_ref'; config_path?: string; voices_path?: string; voice?: string; prompt_text?: string; lang?: string };
  'tts.delete': { model_id: string };
  'tts.test': { text?: string };
  's2s.register': { model_path?: string; name?: string; engine?: 'auto' | 'haru_gguf' | 'haru_hf' | 'moshi_local' | 'custom_s2s'; server_command?: string; ref_audio_path?: string; endpoint?: string; sample_rate?: number; frame_ms?: number; full_duplex?: boolean; create_live_profile?: boolean };
  's2s.delete': { model_id: string };
  'song_cover.ping': { api_url?: string };
  'song_cover.register_model': { model_path?: string; index_path?: string; ref_audio_path?: string; name?: string; engine?: 'auto' | 'ai_rvc' | 'rvc_v2' | 'sovits_svc' | 'seed_vc' | 'rvc_api'; api_url?: string; command_template?: string; default_pitch?: number; f0_method?: 'rmvpe' | 'fcpe' | 'crepe' | 'harvest' };
  'song_cover.delete_model': { model_id: string };
  'song_cover.play': { track_id: string };
  'song_cover.stop': Record<string, never>;
  'song_cover.delete_track': { track_id: string };
  'sing_along.start': {
    model_id: string;
    pitch_shift?: number;
    index_rate?: number;
    f0_method?: 'rmvpe' | 'fcpe' | 'crepe' | 'harvest';
    block_sec?: number;
    context_sec?: number;
    crossfade_ms?: number;
    isolate_vocals?: boolean;
    separate_vocals?: boolean;
    echo_safe?: boolean;
    vocal_gain?: number;
    music_passthrough?: boolean;
    music_gain?: number;
    remove_original_vocals?: boolean;
    capture_device?: string;
    output_device?: string;
  };
  'sing_along.stop': Record<string, never>;
  'settings.update': { patch: SettingsPatch };
  'context.active_window': { title: string };
  'prompt.inspect': { chat_id: string };
  'companion.control': { action: CompanionAction; text?: string; chat_id?: string };
  'live.profile.save': LiveProfileDraft;
  'live.profile.delete': { id: string };
  'audio.list_devices': Record<string, never>;
  'approval.decide': { call_id: string; allow: boolean };
}
export type CompanionAction = 'start_live' | 'start_gemini' | 'start_live_full' | 'stop_live' | 'ptt_start' | 'ptt_stop' | 'mic_start' | 'mic_stop' | 'install_whisper' | 'check_screen' | 'share_screen' | 'listen_pc' | 'stop_screen' | 'stop_pc' | 'web_start' | 'web_login' | 'web_finish' | 'web_stop' | 'pat' | 'poke' | 'grab' | 'stop_speaking';
export interface SidecarInfo { port: number; token: string; ready: boolean; state: 'starting' | 'ready' | 'crashed'; error: string | null }
export interface HitRegion { x: number; y: number; width: number; height: number; mask?: AlphaMask }
