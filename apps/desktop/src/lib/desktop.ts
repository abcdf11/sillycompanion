import { invoke, isTauri } from '@tauri-apps/api/core';
import { getCurrentWindow } from '@tauri-apps/api/window';
import { listen } from '@tauri-apps/api/event';
import type { HitRegion } from '../protocol';

export async function toggleStudio() {
  if (isTauri()) await invoke('toggle_studio');
  else window.open(`${location.origin}/?window=studio`, 'sillycompanion');
}
export async function publishHitRegions(rects: HitRegion[]) { if (isTauri()) await invoke('set_hit_regions', { rects }); }
export async function configurePet(roam: boolean, alwaysOnTop: boolean, perch = false, reducedMotion = false) {
  if (isTauri()) await invoke('configure_pet', { roam, alwaysOnTop, perch, reducedMotion });
}
export async function resetPet() { if (isTauri()) await invoke('reset_pet'); }
export async function observePetMotion(
  callback: (value: { x: number; y: number; walking: boolean; perched?: boolean; surface?: string }) => void,
) {
  if (!isTauri()) return () => {};
  return listen<{ x: number; y: number; walking: boolean; perched?: boolean; surface?: string }>('pet://motion', event => callback(event.payload));
}
export async function setActiveWindowSharing(enabled: boolean) {
  if (isTauri()) await invoke('set_active_window_sharing', { enabled });
}
export async function observeActiveWindow(callback: (title: string) => void) {
  if (!isTauri()) return () => {};
  return listen<{ title: string }>('pet://active-window', event => callback(event.payload.title));
}
export async function dragPet() {
  if (!isTauri()) return;
  await invoke('set_clickthrough_enabled', { enabled: false });
  try { await getCurrentWindow().startDragging(); }
  finally { await invoke('set_clickthrough_enabled', { enabled: true }); }
}
