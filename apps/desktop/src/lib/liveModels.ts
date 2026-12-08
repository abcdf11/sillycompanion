import type { Settings } from '../protocol';

export function canStartLive(settings: Settings): boolean {
  if (settings.live_profile_id === 'chat') return !!settings.model.trim();
  if (!settings.live_profile_id) return settings.gemini_api_key;
  const profile = settings.live_profiles.find(item => item.id === settings.live_profile_id);
  if (!profile) return false;
  if (profile.protocol === 'gemini') return profile.has_api_key || settings.gemini_api_key;
  if (profile.protocol === 'haru' || profile.protocol === 'speech_cpp' || profile.protocol === 'moshi') return true;
  return profile.has_api_key || !!profile.endpoint;
}
