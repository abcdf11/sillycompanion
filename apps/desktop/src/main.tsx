import { Component, type ReactNode } from 'react';
import { createRoot } from 'react-dom/client';
import { isTauri } from '@tauri-apps/api/core';
import { getCurrentWindow } from '@tauri-apps/api/window';
import { sidecar } from './lib/sidecar';
import { PetWindow } from './pet/PetWindow';
import { StudioWindow } from './studio/StudioWindow';
import './styles.css';
import './companion.css';

class ErrorBoundary extends Component<{ children: ReactNode }, { error: Error | null }> {
  override state: { error: Error | null } = { error: null };
  static getDerivedStateFromError(error: Error) { return { error }; }
  override render() {
    if (this.state.error) {
      return (
        <div className="empty-state">
          <span className="empty-star">✦</span>
          <h2>Something went wrong</h2>
          <p className="muted">{this.state.error.message}</p>
          <button className="primary" onClick={() => location.reload()}>Reload</button>
        </div>
      );
    }
    return this.props.children;
  }
}

const pet = isTauri() ? getCurrentWindow().label === 'pet' : new URLSearchParams(location.search).get('window') === 'pet';
document.documentElement.dataset.window = pet ? 'pet' : 'studio';
sidecar.start(pet ? 'pet' : 'studio');
window.addEventListener('pagehide', event => { if (!event.persisted) sidecar.stop(); });
window.addEventListener('pageshow', event => { if (event.persisted) sidecar.reconnect(); });
createRoot(document.getElementById('root')!).render(<ErrorBoundary>{pet ? <PetWindow/> : <StudioWindow/>}</ErrorBoundary>);
