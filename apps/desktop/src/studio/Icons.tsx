/** Minimal outline icon set (24px grid, 1.8px stroke). Decorative by default. */
import type { ReactElement } from 'react';

export type IconName =
  | 'chat' | 'sparkles' | 'bot' | 'wrench' | 'smile' | 'users' | 'book' | 'sliders'
  | 'send' | 'mic' | 'mic-off' | 'volume' | 'volume-off' | 'stop' | 'plus' | 'history' | 'search'
  | 'palette' | 'upload' | 'download';

const PATHS: Record<IconName, ReactElement> = {
  chat: <path d="M21 12a8 8 0 0 1-11.8 7l-4.7 1.3 1.3-4.5A8 8 0 1 1 21 12Z"/>,
  sparkles: <><path d="M12 3l1.8 4.9L19 9.7l-5.2 1.9L12 16.5l-1.8-4.9L5 9.7l5.2-1.8Z"/><path d="M19 15l.7 1.9 1.8.6-1.8.7L19 20l-.7-1.8-1.8-.7 1.8-.6Z"/></>,
  bot: <><rect x="4" y="8" width="16" height="12" rx="3"/><path d="M12 8V4"/><circle cx="12" cy="3.5" r="1"/><path d="M9 13v1.5M15 13v1.5"/><path d="M2 13v3M22 13v3"/></>,
  wrench: <path d="M14.7 6.3a4 4 0 0 0 5 5L21 13a6 6 0 0 1-7.8 1.6L6 21.8a2 2 0 0 1-2.8-2.8l7.2-7.2A6 6 0 0 1 12 4l1.7 1.3Z"/>,
  smile: <><circle cx="12" cy="12" r="9"/><path d="M8.5 14a4.5 4.5 0 0 0 7 0"/><path d="M9 9.5h.01M15 9.5h.01"/></>,
  users: <><circle cx="9" cy="8" r="3.5"/><path d="M2.5 20a6.5 6.5 0 0 1 13 0"/><path d="M16 4.6a3.5 3.5 0 0 1 0 6.8M18.5 14.4A6.5 6.5 0 0 1 21.5 20"/></>,
  book: <><path d="M4 5.5A2.5 2.5 0 0 1 6.5 3H20v15H6.5A2.5 2.5 0 0 0 4 20.5Z"/><path d="M4 20.5A2.5 2.5 0 0 0 6.5 23H20v-5"/><path d="M9 8h6"/></>,
  sliders: <><path d="M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12M20 18h0"/><circle cx="16" cy="6" r="2"/><circle cx="10" cy="12" r="2"/><circle cx="18" cy="18" r="2"/></>,
  send: <><path d="M5 12h13"/><path d="M13 6l6 6-6 6"/></>,
  mic: <><rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21"/></>,
  'mic-off': <><path d="M15 10V6a3 3 0 0 0-5.7-1.3M9 9v2a3 3 0 0 0 4.6 2.5"/><path d="M5.5 11a6.5 6.5 0 0 0 10.4 5.2M18.5 11c0 .8-.1 1.5-.4 2.2M12 17.5V21M3 3l18 18"/></>,
  volume: <><path d="M11 5 6 9H3v6h3l5 4Z"/><path d="M15.5 9a4 4 0 0 1 0 6M18.5 6.5a8 8 0 0 1 0 11"/></>,
  'volume-off': <><path d="M11 5 6 9H3v6h3l5 4Z"/><path d="M16 9.5l5 5M21 9.5l-5 5"/></>,
  stop: <rect x="6" y="6" width="12" height="12" rx="2"/>,
  plus: <path d="M12 5v14M5 12h14"/>,
  history: <><path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5"/><path d="M12 7v5l3 2"/></>,
  search: <><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></>,
  palette: <><path d="M12 3a9 9 0 1 0 0 18h1.5a1.7 1.7 0 0 0 1.3-2.8 1.4 1.4 0 0 1 1.1-2.3h2A3.1 3.1 0 0 0 21 13c0-5.5-3.9-10-9-10Z"/><path d="M7.5 12h.01M9 7.5h.01M13.5 7.5h.01M17 10.5h.01"/></>,
  upload: <><path d="M12 16V4m-4 4 4-4 4 4M4 16v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3"/></>,
  download: <><path d="M12 4v12m-4-4 4 4 4-4M4 16v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3"/></>,
};

export function Icon({ name, size, label }: { name: IconName; size?: 'sm'; label?: string }) {
  return (
    <svg
      className={size === 'sm' ? 'icon icon-sm' : 'icon'}
      viewBox="0 0 24 24"
      aria-hidden={label ? undefined : true}
      role={label ? 'img' : undefined}
      aria-label={label}
      focusable="false"
    >
      {PATHS[name]}
    </svg>
  );
}
