import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { AvatarRenderer, type AvatarDefinition, type AvatarMotion } from '../avatar/AvatarRenderer';
import { configurePet, dragPet, observeActiveWindow, observePetMotion, publishHitRegions, setActiveWindowSharing, toggleStudio } from '../lib/desktop';
import { sidecar } from '../lib/sidecar';
import { canStartLive } from '../lib/liveModels';
import { useApp } from '../lib/store';
import type { AlphaMask, HitRegion } from '../protocol';

export function PetWindow() {
  const state = useApp();
  const [reply, setReply] = useState('');
  const [showReply, setShowReply] = useState(false);
  const [showCallMenu, setShowCallMenu] = useState(false);
  const [patted, setPatted] = useState(false);
  const [bubbleVisible, setBubbleVisible] = useState(true);
  const motion = useRef<AvatarMotion>({ x: 0, y: 0, walking: false, amplitude: 0, perched: false, surface: 'floor' });
  const [perched, setPerched] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const callMenuRef = useRef<HTMLDivElement>(null);
  const mask = useRef<AlphaMask | undefined>(undefined);
  const down = useRef<{ x: number; y: number; dragging: boolean } | null>(null);
  const last = state.snapshot?.active_chat?.messages.filter(m => m.role === 'assistant').at(-1);
  const character = state.snapshot?.characters.find(c => c.id === state.snapshot?.active_character_id);
  const connected = state.connection === 'connected';
  const chat = state.snapshot?.active_chat;
  const companion = state.snapshot?.companion;
  const settings = state.snapshot?.settings;
  const inCall = !!(companion?.live || companion?.live_protocol);
  const busy = !!chat && state.generating.includes(chat.id);
  const activePack = state.snapshot?.avatar_packs?.find(p => p.id === settings?.avatar_pack_id);
  const packSignature = activePack ? JSON.stringify(activePack) : '';
  const characterHasAvatar = !!character?.has_avatar;
  const isCustomPack = Boolean(activePack && !activePack.builtin);
  const useCardPortrait = !isCustomPack && !!character && character.name !== 'Phoebe Chubby' && characterHasAvatar;
  const definition = useMemo<AvatarDefinition>(() => {
    const pack = packSignature ? (JSON.parse(packSignature) as NonNullable<typeof activePack>) : undefined;
    if (useCardPortrait && character) {
      return {
        kind: 'sprite',
        source: sidecar.avatarUrl(character.id),
        columns: 1,
        rows: 1,
        animations: {},
        scale: pack?.scale,
        offsetY: pack?.offset_y,
      };
    }
    if (pack) {
      if (pack.kind === 'layered') {
        return { kind: 'layered', baseUrl: pack.source || '/rig', scale: pack.scale, offsetY: pack.offset_y };
      }
      if (pack.kind === 'sprite' && pack.source) {
        return {
          kind: 'sprite',
          source: pack.source.startsWith('/') ? pack.source : sidecar.avatarPackUrl(pack.id, pack.source),
          columns: pack.columns,
          rows: pack.rows,
          animations: pack.animations,
          scale: pack.scale,
          offsetY: pack.offset_y,
        };
      }
      if (pack.kind === 'live2d' && pack.model_url) {
        return {
          kind: 'live2d',
          modelUrl: sidecar.avatarPackUrl(pack.id, pack.model_url),
          expressions: pack.expressions,
          motions: pack.motions,
          mouthParam: pack.mouth_param,
          blinkParam: pack.blink_param,
          scale: pack.scale,
          offsetY: pack.offset_y,
        };
      }
      if (pack.kind === 'vrm' && pack.model_url) {
        return {
          kind: 'vrm',
          modelUrl: sidecar.avatarPackUrl(pack.id, pack.model_url),
          expressions: pack.expressions,
          cameraDistance: pack.camera_distance,
          cameraY: pack.camera_y,
          scale: pack.scale,
          offsetY: pack.offset_y,
        };
      }
    }
    return { kind: 'layered', baseUrl: '/rig', scale: pack?.scale, offsetY: pack?.offset_y };
  }, [packSignature, useCardPortrait, character?.id, state.info?.port]);
  const renderKey =
    definition.kind === 'layered'
      ? `layered:${definition.baseUrl}`
      : definition.kind === 'sprite'
        ? `sprite:${definition.source}`
        : definition.kind === 'live2d'
          ? `live2d:${definition.modelUrl}:${state.snapshot?.cubism_core_installed ? '1' : '0'}`
          : `vrm:${definition.modelUrl}`;
  const publish = useCallback(() => {
    const rects: HitRegion[] = [];
    root.current?.querySelectorAll<HTMLElement>('[data-hit]').forEach(element => {
      const rect = element.getBoundingClientRect();
      if (rect.width > 0 && rect.height > 0) rects.push({ x: rect.x, y: rect.y, width: rect.width, height: rect.height, ...(element.dataset.hit === 'avatar' && mask.current ? { mask: mask.current } : {}) });
    });
    void publishHitRegions(rects).catch(error => useApp.getState().setError(String(error)));
  }, []);
  const onMask = useCallback((value: AlphaMask) => { mask.current = value; publish(); }, [publish]);
  useEffect(() => {
    mask.current = undefined;
  }, [renderKey]);
  const pendingApprovalCount = (companion?.approvals.length ?? 0) + (state.snapshot?.agent?.approvals.length ?? 0);
  const agentApproval = state.snapshot?.agent?.approvals[0];
  const companionApproval = companion?.approvals[0];
  useEffect(() => {
    const observer = new ResizeObserver(publish);
    root.current?.querySelectorAll<HTMLElement>('[data-hit]').forEach(element => observer.observe(element));
    window.addEventListener('resize', publish);
    publish();
    return () => { observer.disconnect(); window.removeEventListener('resize', publish); };
  }, [publish, showReply, showCallMenu, inCall, last?.text, connected, state.error, bubbleVisible, companion?.subtitle, pendingApprovalCount, !!state.snapshot]);
  useEffect(() => {
    if (inCall) {
      setShowCallMenu(false);
      return;
    }
    if (!showCallMenu) return;
    const onPointerDown = (event: PointerEvent) => {
      if (!callMenuRef.current?.contains(event.target as Node)) {
        setShowCallMenu(false);
      }
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setShowCallMenu(false);
      }
    };
    document.addEventListener('pointerdown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('pointerdown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [showCallMenu, inCall]);
  useEffect(() => {
    let disposed = false;
    let unlisten: (() => void) | undefined;
    void observePetMotion(value => {
      Object.assign(motion.current, value);
      if (typeof value.perched === 'boolean') setPerched(value.perched);
    }).then(callback => { if (disposed) callback(); else unlisten = callback; });
    const offLevel = sidecar.onLevel((amplitude, viseme) => {
      motion.current.amplitude = amplitude;
      motion.current.viseme = viseme;
    });
    return () => { disposed = true; unlisten?.(); offLevel(); };
  }, []);
  useEffect(() => {
    if (settings) void configurePet(settings.pet_roam, settings.pet_always_on_top, settings.pet_perch, settings.pet_reduced_motion).catch(error => state.setError(String(error)));
  }, [settings?.pet_roam, settings?.pet_always_on_top, settings?.pet_perch, settings?.pet_reduced_motion]);
  const shareWindow = !!settings?.share_active_window && !settings?.pet_blindfold && connected;
  useEffect(() => {
    // Off by default: the Rust watcher only reads the foreground title while this is true.
    void setActiveWindowSharing(shareWindow).catch(error => state.setError(String(error)));
    if (!shareWindow) return;
    let disposed = false;
    let unlisten: (() => void) | undefined;
    void observeActiveWindow(title => { sidecar.send('context.active_window', { title }); })
      .then(callback => { if (disposed) callback(); else unlisten = callback; });
    return () => { disposed = true; unlisten?.(); };
  }, [shareWindow]);
  useEffect(() => {
    setBubbleVisible(true);
    if (busy || companion?.speaking) return;
    const timer = setTimeout(() => setBubbleVisible(false), 15000);
    return () => clearTimeout(timer);
  }, [last?.text, companion?.subtitle, busy, companion?.speaking]);
  useEffect(() => {
    if (!patted) return;
    const timer = setTimeout(() => setPatted(false), 1100);
    return () => clearTimeout(timer);
  }, [patted]);
  const activeApproval = agentApproval ?? companionApproval;
  const approvalGoal = activeApproval && typeof (activeApproval.arguments as Record<string, unknown>)?.goal === 'string'
    ? String((activeApproval.arguments as Record<string, unknown>).goal).slice(0, 120)
    : '';
  return <div className="pet-root" ref={root}>
    {(bubbleVisible || state.error || pendingApprovalCount > 0) && <div className="pet-bubble" data-hit>
      <div className="pet-label"><span className={`status-dot ${connected ? 'online' : ''}`}/>{character?.name ?? 'SillyCompanion'}{perched ? ' · perched' : ''} <button onClick={() => void toggleStudio()}>Studio ↗</button></div>
      <p aria-live="polite">{activeApproval ? `Approve ${activeApproval.tool}${approvalGoal ? `: ${approvalGoal}` : '?'}` : state.error ?? (companion?.subtitle || (busy && !last?.text ? 'Thinking…' : last?.text.slice(-650))) ?? 'Your little corner of company.'}</p>
      {activeApproval && (
        <div className="toolbar" style={{ marginTop: 6 }}>
          <button
            className="primary"
            onClick={() => sidecar.send(agentApproval ? 'agent.approval_decide' : 'approval.decide', { call_id: agentApproval ? agentApproval.call_id : companionApproval!.id, allow: true })}
          >
            Allow once
          </button>
          {agentApproval && (
            <button
              onClick={() => sidecar.send('agent.approval_decide', { call_id: agentApproval.call_id, allow: true, grant_scope_sec: 600 })}
            >
              Allow task (10m)
            </button>
          )}
          <button
            onClick={() => sidecar.send(agentApproval ? 'agent.approval_decide' : 'approval.decide', { call_id: agentApproval ? agentApproval.call_id : companionApproval!.id, allow: false })}
          >
            Deny
          </button>
        </div>
      )}
      {state.error && <button onClick={() => state.setError(null)}>Dismiss</button>}
    </div>}
    <div className="pet-avatar" data-hit="avatar"
      tabIndex={0}
      role="button"
      aria-label={`${character?.name ?? 'SillyCompanion'}, feeling ${state.emotion.toLowerCase()}${perched ? ', perched on active window' : ''}. Press Enter to pat and reply, S for Studio, R to roam, P to perch.`}
      onKeyDown={event => {
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault();
          setPatted(true);
          setShowReply(true);
          sidecar.send('companion.control', { action: 'poke' });
        } else if (event.key === 's' || event.key === 'S') {
          void toggleStudio();
        } else if (event.key === 'r' || event.key === 'R') {
          if (connected && settings) sidecar.send('settings.update', { patch: { pet_roam: !settings.pet_roam } });
        } else if (event.key === 'p' || event.key === 'P') {
          if (connected && settings) sidecar.send('settings.update', { patch: { pet_perch: !settings.pet_perch } });
        } else if (event.key === 'Escape') {
          setShowReply(false);
        }
      }}
      onPointerDown={event => { if (event.button === 0) down.current = { x: event.clientX, y: event.clientY, dragging: false }; }}
      onPointerMove={event => {
        const start = down.current;
        if (start && event.buttons === 1 && !start.dragging && Math.hypot(event.clientX - start.x, event.clientY - start.y) > 6) {
          start.dragging = true; sidecar.send('companion.control', { action: 'grab' }); void dragPet().catch(error => state.setError(String(error))).finally(() => { down.current = null; });
        }
      }}
      onPointerUp={event => {
        if (down.current && !down.current.dragging) {
          const rect = event.currentTarget.getBoundingClientRect();
          const relY = rect.height > 0 ? (event.clientY - rect.top) / rect.height : 0.5;
          setPatted(true);
          setShowReply(true);
          sidecar.send('companion.control', { action: relY < 0.38 ? 'pat' : 'poke' });
        }
        down.current = null;
      }}
      onDoubleClick={() => void toggleStudio()}>
      <AvatarRenderer key={renderKey} definition={definition} emotion={patted ? 'HAPPY' : state.emotion} action={state.action.name} actionSequence={state.action.sequence} blindfold={settings?.pet_blindfold} idleMotion={settings?.pet_idle_motion} reducedMotion={settings?.pet_reduced_motion} speaking={companion?.speaking} motion={motion} onMask={onMask}/>
      {patted && <span className="pet-heart" aria-hidden="true">♥</span>}
    </div>
    <div className="pet-tools" data-hit>
      <button aria-label="Toggle roaming" aria-pressed={settings?.pet_roam} disabled={!connected} onClick={() => sidecar.send('settings.update', { patch: { pet_roam: !settings?.pet_roam } })}>♧ Roam</button>
      <button aria-label="Toggle titlebar perching" aria-pressed={settings?.pet_perch} disabled={!connected} onClick={() => sidecar.send('settings.update', { patch: { pet_perch: !settings?.pet_perch } })}>⏶ Perch</button>
      <button aria-label="Toggle spoken replies" aria-pressed={settings?.voice_enabled} disabled={!connected} onClick={() => sidecar.send('settings.update', { patch: { voice_enabled: !settings?.voice_enabled } })}>{settings?.voice_enabled ? '♫' : '♪'} Voice</button>
      <button aria-label="Toggle blindfold" aria-pressed={settings?.pet_blindfold} disabled={!connected} onClick={() => sidecar.send('settings.update', { patch: { pet_blindfold: !settings?.pet_blindfold } })}>◉ Eyes</button>
      <button disabled={!connected} aria-pressed={!!companion?.mic} aria-label={companion?.mic ? 'Stop recording and send' : 'Click to talk'} onClick={() => sidecar.send('companion.control', { action: companion?.live ? (companion.mic ? 'ptt_stop' : 'ptt_start') : (companion?.mic ? 'mic_stop' : 'mic_start'), chat_id: chat?.id })}>{companion?.mic ? '● Stop' : '○ Mic'}</button>
      <div className="pet-call-wrap" ref={callMenuRef}>
        <button
          type="button"
          disabled={!connected}
          aria-pressed={inCall || showCallMenu}
          aria-haspopup="menu"
          aria-expanded={showCallMenu && !inCall}
          aria-label={inCall ? 'End voice call' : 'Choose call type'}
          onClick={() => {
            if (inCall) {
              setShowCallMenu(false);
              sidecar.send('companion.control', { action: 'stop_live', chat_id: chat?.id });
            } else {
              setShowCallMenu(open => !open);
            }
          }}
        >
          {inCall ? '■ End call' : (showCallMenu ? '◉ Call ▴' : '◉ Call ▾')}
        </button>
        {showCallMenu && !inCall && (
          <div className="pet-call-dropdown" data-hit role="menu" aria-label="Call options">
            <button
              type="button"
              role="menuitem"
              disabled={!connected || !chat || !settings || !canStartLive(settings)}
              onClick={() => {
                setShowCallMenu(false);
                sidecar.send('companion.control', { action: 'start_live', chat_id: chat?.id });
              }}
            >
              Start Live
            </button>
            <button
              type="button"
              role="menuitem"
              disabled={!connected || !settings?.gemini_api_key}
              onClick={() => {
                setShowCallMenu(false);
                sidecar.send('companion.control', { action: 'start_live_full', chat_id: chat?.id });
              }}
            >
              Start Live + Screen + Audio + OpenClaw
            </button>
          </div>
        )}
      </div>
    </div>
    {showReply ? <form className="pet-reply" data-hit onSubmit={event => { event.preventDefault(); if (reply.trim() && !busy && sidecar.send('chat.send', { chat_id: chat?.id, text: reply.trim() })) setReply(''); }}>
      <label className="sr-only" htmlFor="pet-message">Quick reply</label><input id="pet-message" maxLength={20000} value={reply} onChange={event => setReply(event.target.value)} placeholder="Say something…" autoComplete="off"/>
      <button disabled={!connected || busy || !reply.trim()}>↑</button><button type="button" aria-label="Close quick reply" onClick={() => setShowReply(false)}>×</button>
    </form> : <button className="pet-talk" data-hit onClick={() => setShowReply(true)}>Talk to {character?.name ?? 'SillyCompanion'}</button>}
  </div>;
}
