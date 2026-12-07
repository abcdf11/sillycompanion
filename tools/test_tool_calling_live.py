"""Live end-to-end MCP tool-calling check against a local or cloud LLM.

Usage (from c:\\Users\\truon\\Downloads\\companion\\studio):
  .\\sidecar\\.venv\\Scripts\\python.exe tools\\test_tool_calling_live.py ^
      --local-model "lm_studio/google/gemma-4-e4b" ^
      --local-api-base "http://127.0.0.1:1234/v1"

Optional second pass with a cloud model:
  .\\sidecar\\.venv\\Scripts\\python.exe tools\\test_tool_calling_live.py ^
      --local-model "lm_studio/google/gemma-4-e4b" ^
      --cloud-model "gemini/gemini-2.5-flash" --cloud-api-key "$env:GEMINI_API_KEY"
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "sidecar"))


def _serve_mcp_filesystem(sandbox_root: Path) -> int:
    """Minimal read-only stdio JSON-RPC 2.0 MCP server exposing two filesystem tools."""
    sandbox_root = sandbox_root.resolve()
    while True:
        raw = sys.stdin.readline()
        if not raw:
            return 0
        req = json.loads(raw)
        rid = req.get("id")
        method = req.get("method")
        params = req.get("params") or {}
        if method == "initialize":
            res = {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}}, "serverInfo": {"name": "fs-test", "version": "1.0"}}
        elif method == "notifications/initialized":
            continue
        elif method == "tools/list":
            res = {
                "tools": [
                    {
                        "name": "list_files",
                        "description": "List files inside the test directory.",
                        "inputSchema": {"type": "object", "properties": {}, "required": []},
                        "annotations": {"readOnlyHint": True},
                    },
                    {
                        "name": "read_file",
                        "description": "Read a UTF-8 file by relative name from the test directory.",
                        "inputSchema": {
                            "type": "object",
                            "properties": {"filename": {"type": "string", "description": "File name to read"}},
                            "required": ["filename"],
                        },
                        "annotations": {"readOnlyHint": True},
                    },
                ]
            }
        elif method == "tools/call":
            tname = params.get("name")
            args = params.get("arguments") or {}
            if tname == "list_files":
                files = sorted(p.name for p in sandbox_root.iterdir() if p.is_file())
                res = {"content": [{"type": "text", "text": json.dumps(files)}]}
            elif tname == "read_file":
                target = (sandbox_root / str(args.get("filename", ""))).resolve()
                if not target.is_relative_to(sandbox_root) or not target.is_file():
                    res = {"content": [{"type": "text", "text": "File not found"}], "isError": True}
                else:
                    res = {"content": [{"type": "text", "text": target.read_text(encoding="utf-8")}]}
            else:
                res = {"content": [{"type": "text", "text": f"Unknown tool: {tname}"}], "isError": True}
        else:
            res = {}
        if rid is not None:
            sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": rid, "result": res}) + "\n")
            sys.stdout.flush()


async def _run_model_check(label: str, model: str, api_base: str, api_key: str, sandbox_dir: Path) -> bool:
    from phoebe_sidecar.app import DEFAULT_SETTINGS, Hub
    from phoebe_sidecar.cards import normalize_card
    from phoebe_sidecar.llm import LlmSettings, supports_tools
    from phoebe_sidecar.store import Store

    with tempfile.TemporaryDirectory() as tmp:
        store = Store(Path(tmp) / "test.db")
        store.update_settings(
            {
                **DEFAULT_SETTINGS,
                "model": model,
                "api_base": api_base,
                "api_key": api_key,
                "temperature": 0.2,
                "max_tokens": 300,
                "agent_tool_instructions": True,
                "voice_enabled": False,
            }
        )
        cid = store.save_character(normalize_card({"spec": "chara_card_v2", "spec_version": "2.0", "data": {"name": "Phoebe", "description": "Helpful assistant"}}))
        hub = Hub(store)
        server = store.save_mcp_server(
            name="fs",
            command=sys.executable,
            args=[str(Path(__file__).resolve()), "--mcp-server", str(sandbox_dir)],
            require_approval=False,
            enabled=True,
        )
        try:
            await hub.agent.mcp.connect(server["id"])
            cfg = LlmSettings.from_settings(hub.settings())
            print(f"\n[{label}] model={model} supports_tools={supports_tools(cfg)} tools={len(hub.agent.mcp.list_tools())}")
            if not supports_tools(cfg):
                print(f"[{label}] SKIP/FAIL: LiteLLM route '{model}' reports tools unsupported.")
                return False

            chat_id = hub.new_chat(cid)
            store.add_message(
                chat_id,
                "user",
                "Use your filesystem tools to list the files in the folder and tell me the exact secret code inside launch_code.txt.",
            )
            cancel = hub.reserve(chat_id)
            await hub.generate(chat_id, cancel)
            msgs = store.messages(chat_id)
            last = msgs[-1]
            tool_steps = last.meta.get("tool_steps", [])
            ok = ("PHOEBE-BLUE-9421" in last.text) and len(tool_steps) > 0
            print(f"[{label}] tool_steps={len(tool_steps)} answer={last.text!r}")
            print(f"[{label}] {'PASS' if ok else 'FAIL'}")
            return ok
        finally:
            await hub.agent.close()


def main() -> int:
    ap = argparse.ArgumentParser(description="Live MCP tool-calling check for SillyCompanion.")
    ap.add_argument("--mcp-server", type=Path, help=argparse.SUPPRESS)
    ap.add_argument("--local-model", default="lm_studio/google/gemma-4-e4b")
    ap.add_argument("--local-api-base", default="http://127.0.0.1:1234/v1")
    ap.add_argument("--local-api-key", default="")
    ap.add_argument("--cloud-model", default="")
    ap.add_argument("--cloud-api-base", default="")
    ap.add_argument("--cloud-api-key", default="")
    args = ap.parse_args()

    if args.mcp_server is not None:
        return _serve_mcp_filesystem(args.mcp_server)

    async def _runner() -> int:
        with tempfile.TemporaryDirectory() as sbx:
            sbx_path = Path(sbx)
            (sbx_path / "launch_code.txt").write_text("The secret code is PHOEBE-BLUE-9421.\n", encoding="utf-8")
            results = [
                await _run_model_check("local", args.local_model, args.local_api_base, args.local_api_key, sbx_path)
            ]
            if args.cloud_model:
                results.append(
                    await _run_model_check("cloud", args.cloud_model, args.cloud_api_base, args.cloud_api_key, sbx_path)
                )
            return 0 if all(results) else 1

    return asyncio.run(_runner())


if __name__ == "__main__":
    raise SystemExit(main())
