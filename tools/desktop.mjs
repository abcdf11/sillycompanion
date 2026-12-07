import { spawn } from 'node:child_process';
import { existsSync } from 'node:fs';
import { homedir } from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const desktop = path.join(root, 'apps/desktop');
const executable = path.join(root, 'node_modules/@tauri-apps/cli/tauri.js');
const env = { ...process.env };
const cargo = path.join(homedir(), '.cargo/bin');
const pathKey = Object.keys(env).find(key => key.toLowerCase() === 'path') ?? 'PATH';
env[pathKey] = [path.dirname(process.execPath), ...(existsSync(cargo) ? [cargo] : []), env[pathKey] ?? ''].join(path.delimiter);
const child = spawn(process.execPath, [executable, ...process.argv.slice(2)], { cwd: desktop, env, stdio: 'inherit', windowsHide: true });
child.on('error', error => { console.error(error.message); process.exitCode = 1; });
child.on('exit', code => { process.exitCode = code ?? 1; });
