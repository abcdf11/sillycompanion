/** Execute the unmodified reference parser in a module sandbox, resolving only its
 * PNG dependencies from this test workspace. No reference checkout changes/server.
 * node --experimental-vm-modules tools/sillytavern-compat/verify.mjs <reference> <card>
 */
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { createRequire } from 'node:module';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const root = path.resolve(process.argv[2] ?? '../sillytavern_ref');
const cardPath = path.resolve(process.argv[3] ?? 'sidecar/phoebe_sidecar/assets/phoebe_chubby.png');
const commit = spawnSync('git', ['-C', root, 'rev-parse', 'HEAD'], { encoding: 'utf8' });
assert.equal(commit.status, 0, 'Reference must be a git checkout');
const modules = new Map();
async function load(filename) {
  if (modules.has(filename)) return modules.get(filename);
  const module = new vm.SourceTextModule(fs.readFileSync(filename, 'utf8'), { identifier: filename });
  modules.set(filename, module);
  await module.link(async (specifier, parent) => {
    if (specifier.startsWith('.')) return load(path.resolve(path.dirname(parent.identifier), specifier));
    const value = require(specifier);
    const keys = [...new Set(['default', ...Object.keys(value)])];
    return new vm.SyntheticModule(keys, function () {
      this.setExport('default', value);
      for (const key of Object.keys(value)) if (key !== 'default') this.setExport(key, value[key]);
    });
  });
  return module;
}
const parser = await load(path.join(root, 'src', 'character-card-parser.js'));
await parser.evaluate();
const png = fs.readFileSync(cardPath);
const original = JSON.parse(parser.namespace.read(png));
assert.equal(original.spec, 'chara_card_v3');
const fixture = structuredClone(original);
fixture.data.name = 'Phoebe compatibility 🐾';
fixture.data.extensions.phoebe_test = { preserved: true };
const rewritten = parser.namespace.write(png, JSON.stringify(fixture));
assert.deepEqual(JSON.parse(parser.namespace.read(rewritten)).data.extensions.phoebe_test, { preserved: true });
const here = path.dirname(fileURLToPath(import.meta.url));
const sidecar = path.resolve(here, '../../sidecar');
const python = process.env.PHOEBE_PYTHON ?? path.join(sidecar, process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python');
const result = spawnSync(python, ['-c', 'import sys,json,base64; from phoebe_sidecar.cards import parse_card_bytes,write_png_card; raw=sys.stdin.buffer.read(); card,avatar=parse_card_bytes("reference.png",raw); assert card["data"]["extensions"]["phoebe_test"]["preserved"]; print(base64.b64encode(write_png_card(avatar,card)).decode())'], { cwd: sidecar, input: rewritten, maxBuffer: 8 * 1024 * 1024 });
assert.equal(result.status, 0, result.stderr.toString());
const returned = JSON.parse(parser.namespace.read(Buffer.from(result.stdout.toString().trim(), 'base64')));
assert.equal(returned.data.name, fixture.data.name);
assert.deepEqual(returned.data.extensions.phoebe_test, fixture.data.extensions.phoebe_test);
console.log(JSON.stringify({ reference_commit: commit.stdout.trim(), checks: ['Phoebe PNG read by reference', 'reference PNG read by Phoebe', 'Phoebe re-export read by reference', 'Unicode and unknown extensions preserved', 'V3 metadata precedence'], passed: true }, null, 2));
