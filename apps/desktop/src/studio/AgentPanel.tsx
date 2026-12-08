import { useEffect, useState } from 'react';
import { sidecar } from '../lib/sidecar';
import { useApp } from '../lib/store';
import type { SettingsPatch } from '../protocol';

const MCP_PRESETS = [
  {
    label: '+ Chrome DevTools (Open Browser :9222)',
    name: 'Chrome DevTools',
    command: 'npx',
    args: '-y chrome-devtools-mcp@latest --browserUrl http://127.0.0.1:9222',
    timeout: 60,
  },
  {
    label: '+ Playwright Browser',
    name: 'Playwright',
    command: 'npx',
    args: '-y @playwright/mcp@latest',
    timeout: 60,
  },
  {
    label: '+ Local Filesystem',
    name: 'Filesystem',
    command: 'npx',
    args: '-y @modelcontextprotocol/server-filesystem C:\\Users',
    timeout: 30,
  },
] as const;

export function AgentPanel({ ready }: { ready: boolean }) {
  const state = useApp();
  const snapshot = state.snapshot!;
  const agent = snapshot.agent;
  const activeScopes = agent.active_scopes ?? [];
  const settings = snapshot.settings;
  const openclaw = agent.openclaw;

  // Agent loop & OpenClaw computer agent form
  const [maxSteps, setMaxSteps] = useState(settings.agent_max_steps ?? 20);
  const [ocUrl, setOcUrl] = useState(settings.openclaw_url);
  const [ocModel, setOcModel] = useState(settings.openclaw_model);
  const [ocTimeout, setOcTimeout] = useState(settings.openclaw_timeout_sec ?? 900);
  const [ocToken, setOcToken] = useState('');
  const [ocGoal, setOcGoal] = useState('');
  useEffect(() => { setMaxSteps(settings.agent_max_steps ?? 20); }, [settings.agent_max_steps]);
  useEffect(() => { setOcUrl(settings.openclaw_url); }, [settings.openclaw_url]);
  useEffect(() => { setOcModel(settings.openclaw_model); }, [settings.openclaw_model]);
  useEffect(() => { setOcTimeout(settings.openclaw_timeout_sec ?? 900); }, [settings.openclaw_timeout_sec]);

  // New MCP server form
  const [mcpName, setMcpName] = useState('');
  const [mcpCmd, setMcpCmd] = useState('');
  const [mcpArgs, setMcpArgs] = useState('');
  const [mcpEnv, setMcpEnv] = useState('');
  const [mcpRequireApproval, setMcpRequireApproval] = useState(true);
  const [mcpTimeout, setMcpTimeout] = useState(20);

  // Tool runner state
  const [toolArgs, setToolArgs] = useState<Record<string, string>>({});

  // New Heartbeat trigger form
  const [trigName, setTrigName] = useState('');
  const [trigKind, setTrigKind] = useState<'interval' | 'idle' | 'app_change'>('idle');
  const [trigInterval, setTrigInterval] = useState(300);
  const [trigCooldown, setTrigCooldown] = useState(120);
  const [trigPattern, setTrigPattern] = useState('');
  const [trigAction, setTrigAction] = useState<'silent' | 'animate' | 'chat'>('animate');
  const [trigPrompt, setTrigPrompt] = useState('');

  function saveMcp(e: React.FormEvent) {
    e.preventDefault();
    if (!mcpName.trim() || !mcpCmd.trim()) return;
    const args = mcpArgs.trim() ? mcpArgs.trim().split(/\s+/) : [];
    const env: Record<string, string> = {};
    for (const line of mcpEnv.split('\n')) {
      const idx = line.indexOf('=');
      if (idx > 0) {
        env[line.slice(0, idx).trim()] = line.slice(idx + 1).trim();
      }
    }
    sidecar.send('agent.mcp_save', {
      name: mcpName.trim(),
      command: mcpCmd.trim(),
      args,
      env,
      enabled: true,
      require_approval: mcpRequireApproval,
      timeout_sec: mcpTimeout,
    });
    setMcpName('');
    setMcpCmd('');
    setMcpArgs('');
    setMcpEnv('');
  }

  function saveTrigger(e: React.FormEvent) {
    e.preventDefault();
    if (!trigName.trim()) return;
    sidecar.send('agent.trigger_save', {
      name: trigName.trim(),
      kind: trigKind,
      enabled: true,
      interval_sec: trigInterval,
      cooldown_sec: trigCooldown,
      match_pattern: trigPattern,
      action: trigAction,
      prompt: trigPrompt,
    });
    setTrigName('');
    setTrigPattern('');
    setTrigPrompt('');
  }

  function runTool(serverId: string, toolName: string) {
    const raw = toolArgs[`${serverId}:${toolName}`] || '{}';
    try {
      const parsed = JSON.parse(raw) as Record<string, unknown>;
      sidecar.send('agent.mcp_call', { server_id: serverId, tool_name: toolName, arguments: parsed });
    } catch (err) {
      state.setError(`Invalid tool JSON arguments: ${String(err)}`);
    }
  }

  function patchSetting(patch: SettingsPatch) {
    sidecar.send('settings.update', { patch });
  }

  function saveOpenClaw(e: React.FormEvent) {
    e.preventDefault();
    const clampedTimeout = Math.max(60, Math.min(3600, Math.round(ocTimeout || 900)));
    setOcTimeout(clampedTimeout);
    const patch: SettingsPatch = {
      openclaw_url: ocUrl.trim() || 'http://127.0.0.1:18800',
      openclaw_model: ocModel.trim() || 'openclaw/default',
      openclaw_timeout_sec: clampedTimeout,
    };
    if (ocToken.trim()) patch.openclaw_token = ocToken.trim();
    patchSetting(patch);
    setOcToken('');
  }

  function runOpenClaw(e: React.FormEvent) {
    e.preventDefault();
    if (!ocGoal.trim()) return;
    sidecar.send('agent.openclaw_run', { goal: ocGoal.trim(), chat_id: snapshot.active_chat?.id ?? null });
    setOcGoal('');
  }

  return (
    <section className="settings-content">
      <div className="section-heading">
        <div>
          <h2>Agent, MCP &amp; Heartbeat.</h2>
          <p className="muted">Delegate computer tasks to OpenClaw, connect stdio MCP tool servers, configure quiet-hour heartbeat triggers, and inspect every proposal and execution.</p>
        </div>
      </div>

      <fieldset>
        <legend>Fast Local PC Actions (Tier 1 · Observe / Act / Wait)</legend>
        <div className="subcard-head">
          <label className="checkbox-label">
            <input
              type="checkbox"
              disabled={!ready}
              checked={settings.pc_control_enabled}
              onChange={e => patchSetting({ pc_control_enabled: e.target.checked })}
            />
            Enable fast local PC actions (Chat &amp; Gemini Live)
          </label>
          <label style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            Max tool steps per reply
            <input
              type="number"
              min={1}
              max={50}
              disabled={!ready}
              value={maxSteps}
              onChange={e => setMaxSteps(Number(e.target.value))}
              onBlur={() => {
                const clamped = Math.max(1, Math.min(50, Math.round(maxSteps || 20)));
                setMaxSteps(clamped);
                if (clamped !== (settings.agent_max_steps ?? 20)) {
                  patchSetting({ agent_max_steps: clamped });
                }
              }}
              style={{ width: 72 }}
            />
          </label>
        </div>
        <p className="muted">
          Supports quick actions (<code>open_url</code>, <code>open_app</code>, <code>focus_window</code>, <code>click</code>, <code>type_text</code>, <code>press_keys</code>, <code>scroll</code>) plus multi-step vision-GUI loops using <code>pc_screenshot</code>, <code>pc_paste_text</code> (with <code>shift+enter</code>), and <code>pc_wait</code>. Granting <em>Allow task (10m)</em> skips repeated prompts during the current task while keeping Blindfold and sensitive-window guards enforced.
        </p>
        {activeScopes.length > 0 && (
          <div className="subcard" style={{ marginTop: 10 }}>
            <div className="subcard-head">
              <div>
                <strong>Active task grants ({activeScopes.length})</strong>{' '}
                <span className="muted">
                  {activeScopes.map(sc => `${sc.scope} (${sc.task_id.slice(0, 6)})`).join(', ')}
                </span>
              </div>
              <button type="button" disabled={!ready} onClick={() => sidecar.send('agent.revoke_scopes', {})}>Revoke all task grants</button>
            </div>
          </div>
        )}
      </fieldset>

      <fieldset>
        <legend>OpenClaw Computer Agent (Tier 2 · Large Multi-Step Tasks)</legend>
        <div className="subcard-head">
          <div>
            <strong>Local OpenClaw gateway</strong>{' '}
            <span className="emotion-label">
              {openclaw?.running ? `Working: ${openclaw.current_goal.slice(0, 32)} (${openclaw.elapsed_sec}s)` : openclaw?.reachable ? 'Gateway connected' : 'Gateway offline / untested'}
            </span>
          </div>
          <div className="toolbar">
            <button type="button" disabled={!ready} onClick={() => sidecar.send('agent.openclaw_ping', {})}>Test gateway</button>
          </div>
        </div>
        <p className="muted">
          Reserved for larger autonomous multi-step jobs (coding, research, multi-page browser workflows, shell &amp; files) through OpenClaw. Works here, via <code>/agent &lt;goal&gt;</code> in chat, or during a Gemini Live voice call. Start your gateway with <code>openclaw --profile phoebe gateway run</code>.
        </p>
        <div className="subcard-head">
          <label className="checkbox-label"><input type="checkbox" checked={settings.openclaw_enabled} onChange={e => patchSetting({ openclaw_enabled: e.target.checked })}/>Enable OpenClaw computer agent</label>
          <label className="checkbox-label"><input type="checkbox" checked={settings.openclaw_require_approval} onChange={e => patchSetting({ openclaw_require_approval: e.target.checked })}/>Require UI approval before running tasks</label>
        </div>
        {openclaw?.error && <p className="muted">Error: {openclaw.error}</p>}
        <form onSubmit={saveOpenClaw}>
          <div className="form-grid sampling">
            <label>Gateway URL<input value={ocUrl} onChange={e => setOcUrl(e.target.value)} placeholder="http://127.0.0.1:18800" required/></label>
            <label>OpenClaw model<input value={ocModel} onChange={e => setOcModel(e.target.value)} placeholder="openclaw/default" required/></label>
            <label>Timeout (sec, 60–3600)<input type="number" min={60} max={3600} value={ocTimeout} onChange={e => setOcTimeout(Number(e.target.value))} required/></label>
            <label>Gateway token<input type="password" autoComplete="new-password" value={ocToken} onChange={e => setOcToken(e.target.value)} placeholder={(settings.openclaw_token || openclaw?.has_token) ? 'Token saved / detected · enter to replace' : 'Optional (or OPENCLAW_TOKEN / .openclaw_token)'}/></label>
          </div>
          <div className="feature-buttons" style={{ marginBottom: 14 }}>
            <button type="submit" disabled={!ready}>Save OpenClaw settings</button>
            {settings.openclaw_token && <button type="button" disabled={!ready} onClick={() => patchSetting({ openclaw_token: '' })}>Clear token</button>}
          </div>
        </form>
        <form onSubmit={runOpenClaw}>
          <div className="inline-row">
            <input value={ocGoal} onChange={e => setOcGoal(e.target.value)} maxLength={4000} placeholder="Tell OpenClaw what to do on your computer (e.g. Open browser and check...)"/>
            <button type="submit" className="primary" disabled={!ready || !settings.openclaw_enabled || !!openclaw?.running || !ocGoal.trim()}>Run with OpenClaw</button>
            {openclaw?.running && <button type="button" disabled={!ready} onClick={() => sidecar.send('agent.openclaw_cancel', {})}>Cancel task</button>}
          </div>
        </form>
        {openclaw?.last_result && (
          <details open style={{ marginTop: 10 }}>
            <summary>Last OpenClaw task result ({openclaw.last_result.ok ? 'completed' : 'failed'}) — untrusted tool output</summary>
            <pre>{openclaw.last_result.output}</pre>
          </details>
        )}
      </fieldset>

      <fieldset>
        <legend>MCP servers &amp; tools ({agent.mcp_servers.length} servers · {agent.mcp_tools.length} tools)</legend>
        <div className="feature-buttons" style={{ marginBottom: 8 }}>
          {MCP_PRESETS.map(preset => (
            <button
              key={preset.name}
              type="button"
              onClick={() => {
                setMcpName(preset.name);
                setMcpCmd(preset.command);
                setMcpArgs(preset.args);
                setMcpTimeout(preset.timeout);
              }}
            >
              {preset.label}
            </button>
          ))}
        </div>
        <p className="muted">
          To attach Chrome DevTools MCP directly to your logged-in Chrome tabs (Kaggle, Colab, GitHub), start Chrome with <code>chrome.exe --remote-debugging-port=9222</code>, pick the preset above, and click <strong>Add MCP server</strong> → <strong>Connect</strong>.
        </p>
        {agent.mcp_servers.map(srv => (
          <div key={srv.id} className="subcard">
            <div className="subcard-head">
              <div>
                <strong>{srv.name}</strong>{' '}
                <span className="emotion-label">{srv.status}</span>{' '}
                <span className="muted">{srv.command} {srv.args.join(' ')}</span>
              </div>
              <div className="toolbar">
                {srv.status === 'connected' ? (
                  <button type="button" disabled={!ready} onClick={() => sidecar.send('agent.mcp_disconnect', { server_id: srv.id })}>Disconnect</button>
                ) : (
                  <button type="button" className="primary" disabled={!ready} onClick={() => sidecar.send('agent.mcp_connect', { server_id: srv.id })}>Connect</button>
                )}
                <button type="button" disabled={!ready} onClick={() => sidecar.send('agent.mcp_delete', { server_id: srv.id })}>Delete</button>
              </div>
            </div>
            {srv.error && <p className="muted">Error: {srv.error}</p>}
            <small className="muted">
              Approval: {srv.require_approval ? 'Required for all calls' : 'Read-only auto'} · Timeout: {srv.timeout_sec}s
              {srv.env_keys.length > 0 ? ` · Env keys: ${srv.env_keys.join(', ')}` : ''}
            </small>
          </div>
        ))}

        {agent.mcp_tools.length > 0 && (
          <div className="subcard">
            <strong>Connected MCP tools</strong>
            {agent.mcp_tools.map(tool => {
              const key = `${tool.server_id}:${tool.name}`;
              return (
                <div key={key} className="inline-row" style={{ marginTop: 10 }}>
                  <div style={{ flex: 1 }}>
                    <strong>{tool.qualified_name}</strong>{' '}
                    <span className="emotion-label">{tool.read_only_hint ? 'read-only' : 'privileged'}</span>
                    {tool.description && <p className="muted" style={{ marginBottom: 6 }}>{tool.description}</p>}
                    <input
                      value={toolArgs[key] ?? '{}'}
                      onChange={e => setToolArgs(prev => ({ ...prev, [key]: e.target.value }))}
                      placeholder='{"key":"value"}'
                    />
                  </div>
                  <button type="button" className="primary" disabled={!ready} onClick={() => runTool(tool.server_id, tool.name)}>Run tool</button>
                </div>
              );
            })}
          </div>
        )}

        {state.lastMcpResult && (
          <details open style={{ marginBottom: 14 }}>
            <summary>Last MCP result (untrusted tool output)</summary>
            <pre>{JSON.stringify(state.lastMcpResult, null, 2)}</pre>
          </details>
        )}

        <form onSubmit={saveMcp}>
          <div className="form-grid">
            <label>Server name<input required value={mcpName} onChange={e => setMcpName(e.target.value)} placeholder="Filesystem MCP"/></label>
            <label>Command<input required value={mcpCmd} onChange={e => setMcpCmd(e.target.value)} placeholder="npx or python"/></label>
            <label>Args (space-separated)<input value={mcpArgs} onChange={e => setMcpArgs(e.target.value)} placeholder="-y @modelcontextprotocol/server-filesystem C:\path"/></label>
            <label>Timeout (sec)<input type="number" min={1} max={120} value={mcpTimeout} onChange={e => setMcpTimeout(Number(e.target.value))}/></label>
          </div>
          <label>Environment variables (KEY=VALUE per line, redacted after save)<textarea rows={2} value={mcpEnv} onChange={e => setMcpEnv(e.target.value)} placeholder="API_TOKEN=..."/></label>
          <div className="subcard-head">
            <label className="checkbox-label"><input type="checkbox" checked={mcpRequireApproval} onChange={e => setMcpRequireApproval(e.target.checked)}/>Require UI approval before running tools</label>
            <button className="primary" type="submit" disabled={!ready || !mcpName.trim() || !mcpCmd.trim()}>Add MCP server</button>
          </div>
        </form>
      </fieldset>

      <fieldset>
        <legend>Heartbeat scheduler &amp; proactive triggers</legend>
        <div className="subcard-head">
          <label className="checkbox-label"><input type="checkbox" checked={settings.heartbeat_enabled} onChange={e => patchSetting({ heartbeat_enabled: e.target.checked })}/>Enable background heartbeat (OFF by default)</label>
          <label className="checkbox-label"><input type="checkbox" checked={settings.heartbeat_allow_chat} onChange={e => patchSetting({ heartbeat_allow_chat: e.target.checked })}/>Allow triggers to initiate chat turns</label>
          <label className="checkbox-label"><input type="checkbox" checked={settings.agent_tool_instructions} onChange={e => patchSetting({ agent_tool_instructions: e.target.checked })}/>Include connected tool list in prompts</label>
        </div>
        <div className="form-grid">
          <label>Quiet hours start (0–23)<input type="number" min={0} max={23} value={settings.heartbeat_quiet_start} onChange={e => patchSetting({ heartbeat_quiet_start: Number(e.target.value) })}/></label>
          <label>Quiet hours end (0–23)<input type="number" min={0} max={23} value={settings.heartbeat_quiet_end} onChange={e => patchSetting({ heartbeat_quiet_end: Number(e.target.value) })}/></label>
        </div>

        {agent.triggers.map(trig => (
          <div key={trig.id} className="subcard">
            <div className="subcard-head">
              <div>
                <strong>{trig.name}</strong> <span className="emotion-label">{trig.kind}</span> <span className="emotion-label">{trig.action}</span>
                <small className="muted" style={{ marginLeft: 8 }}>every {trig.interval_sec}s · cooldown {trig.cooldown_sec}s</small>
              </div>
              <div className="toolbar">
                <button type="button" disabled={!ready} onClick={() => sidecar.send('agent.trigger_save', { trigger_id: trig.id, name: trig.name, kind: trig.kind, enabled: !trig.enabled, interval_sec: trig.interval_sec, cooldown_sec: trig.cooldown_sec, match_pattern: trig.match_pattern, action: trig.action, prompt: trig.prompt })}>{trig.enabled ? 'Disable' : 'Enable'}</button>
                <button type="button" disabled={!ready} onClick={() => sidecar.send('agent.trigger_run', { trigger_id: trig.id })}>Test now</button>
                <button type="button" disabled={!ready} onClick={() => sidecar.send('agent.trigger_delete', { trigger_id: trig.id })}>Delete</button>
              </div>
            </div>
          </div>
        ))}

        <form onSubmit={saveTrigger}>
          <div className="form-grid sampling">
            <label>Trigger name<input required value={trigName} onChange={e => setTrigName(e.target.value)} placeholder="Idle stretch wave"/></label>
            <label>Kind<select value={trigKind} onChange={e => setTrigKind(e.target.value as 'interval' | 'idle' | 'app_change')}><option value="idle">User idle</option><option value="interval">Interval</option><option value="app_change">App change</option></select></label>
            <label>Action<select value={trigAction} onChange={e => setTrigAction(e.target.value as 'silent' | 'animate' | 'chat')}><option value="animate">Animate pet</option><option value="silent">Silent task</option><option value="chat">Proactive chat</option></select></label>
            <label>Interval / idle (sec)<input type="number" min={5} max={86400} value={trigInterval} onChange={e => setTrigInterval(Number(e.target.value))}/></label>
            <label>Cooldown (sec)<input type="number" min={5} max={86400} value={trigCooldown} onChange={e => setTrigCooldown(Number(e.target.value))}/></label>
            <label>App filter (optional)<input value={trigPattern} onChange={e => setTrigPattern(e.target.value)} placeholder="code, browser..."/></label>
          </div>
          {trigAction === 'chat' && (
            <label>Proactive prompt<input value={trigPrompt} onChange={e => setTrigPrompt(e.target.value)} placeholder="Brief check-in prompt"/></label>
          )}
          <button className="primary" type="submit" disabled={!ready || !trigName.trim()}>Add trigger</button>
        </form>
      </fieldset>

      <fieldset>
        <legend>Scoped screen vision (opt-in only)</legend>
        <p className="muted">No passive screenshots run by default. Each capture issues a single-use task grant that is revoked immediately afterward and blocked whenever Blindfold is active.</p>
        <div className="toolbar" style={{ marginBottom: 12 }}>
          <button type="button" disabled={!ready || settings.pet_blindfold} onClick={() => sidecar.send('agent.vision_capture', { max_width: 768 })}>
            {settings.pet_blindfold ? 'Blindfold active (vision blocked)' : 'Capture 1 bounded screenshot'}
          </button>
        </div>
        {state.lastVisionShot && (
          <div>
            <p className="muted">Captured {state.lastVisionShot.width}×{state.lastVisionShot.height} ({Math.round(state.lastVisionShot.bytes / 1024)} KiB) under task {state.lastVisionShot.task_id.slice(0, 8)} — grant revoked.</p>
            <img src={`data:${state.lastVisionShot.mime};base64,${state.lastVisionShot.data_base64}`} alt="Scoped screen capture" className="message-image" style={{ maxWidth: 360 }}/>
          </div>
        )}
      </fieldset>

      <fieldset>
        <legend>Durable task &amp; audit log ({agent.tasks.length})</legend>
        <div className="lorebook-layout">
          <div className="lorebook-list">
            {agent.tasks.map(t => (
              <button key={t.id} type="button" className={`lorebook-item lorebook-select ${state.taskEvents?.task_id === t.id ? 'selected' : ''}`} onClick={() => sidecar.send('agent.task_events', { task_id: t.id })}>
                <strong>{t.title}</strong>
                <span>{t.kind} · {t.status}{t.vision_granted ? ' · vision-grant' : ''}</span>
              </button>
            ))}
            {!agent.tasks.length && <p className="muted">No agent tasks recorded yet.</p>}
          </div>
          <div className="lorebook-detail">
            {state.taskEvents ? (
              <div className="activity-log">
                {state.taskEvents.events.map(ev => (
                  <div key={ev.id}>
                    <time>{new Date(ev.created_at * 1000).toLocaleTimeString()}</time>
                    <span className="emotion-label">{ev.kind}</span>
                    <p>{ev.tool ? `${ev.tool}: ` : ''}{JSON.stringify(ev.payload)}</p>
                  </div>
                ))}
              </div>
            ) : (
              <p className="muted">Select a task to inspect proposals vs. approvals vs. executions.</p>
            )}
          </div>
        </div>
      </fieldset>
    </section>
  );
}

export function AgentApprovalToast() {
  const approval = useApp(s => s.snapshot?.agent.approvals[0]);
  if (!approval) return null;
  return (
    <div className="approval-toast" role="alertdialog" aria-label="Approve agent tool call">
      <span className="eyebrow">AGENT TOOL APPROVAL · {approval.risk.toUpperCase()}</span>
      <h3>{approval.tool}</h3>
      {approval.reason && <p className="muted">{approval.reason}</p>}
      <pre>{JSON.stringify(approval.arguments, null, 2)}</pre>
      <p className="muted">Call {approval.call_id.slice(0, 8)} · Task {approval.task_id.slice(0, 8)} · Scope: {approval.scope}</p>
      <div className="feature-buttons">
        <button className="primary" onClick={() => sidecar.send('agent.approval_decide', { call_id: approval.call_id, allow: true })}>Allow once</button>
        <button onClick={() => sidecar.send('agent.approval_decide', { call_id: approval.call_id, allow: true, grant_scope_sec: 600 })}>Allow task (10m)</button>
        <button onClick={() => sidecar.send('agent.approval_decide', { call_id: approval.call_id, allow: false })}>Deny</button>
      </div>
    </div>
  );
}
