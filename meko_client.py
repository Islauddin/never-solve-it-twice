"""Minimal synchronous client for the Meko MCP server (JSON-RPC over streamable HTTP).

    from meko_client import Meko
    meko = Meko(agent_id="resolver", datapack_id="<datapack uuid>")
    conv = meko.call("conversation_create", title="T-042")
    hits = meko.call("context_search", query="...", conversation_id=conv["id"])

`datapack_id` and `agent_id` are filled in on every call whose tool accepts them. `datapack_id` has no
default: a tool called without one falls back to the account's default datapack, so every client names
its datapack (None only for account-level tools such as datapack_create).
Any Meko error, including an `{"error": ...}` result, raises MekoError.
"""
import itertools
import json
import os

import httpx
from dotenv import load_dotenv

URL = "https://mcp.mekodata.ai/mcp"


class MekoError(RuntimeError):
    pass


class Meko:
    def __init__(self, agent_id=None, *, datapack_id, api_key=None, url=URL, timeout=60):
        load_dotenv()
        self.url = url
        self.defaults = {"datapack_id": datapack_id, "agent_id": agent_id}
        self._ids = itertools.count(1)
        self._http = httpx.Client(timeout=timeout, headers={
            "Authorization": f"Bearer {api_key or os.environ['MEKO_API_KEY']}",
            "User-Agent": "never-solve-it-twice/0.1",
            "Accept": "application/json, text/event-stream",
        })
        init = self._rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                        "clientInfo": {"name": "never-solve-it-twice", "version": "0.1"}})
        self._http.headers["MCP-Protocol-Version"] = init["protocolVersion"]
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})
        # Tool name -> parameter names, so defaults only go to tools that take them.
        self.params = {t["name"]: set(t["inputSchema"]["properties"]) for t in self._rpc("tools/list")["tools"]}

    def _post(self, msg):
        r = self._http.post(self.url, json=msg)
        r.raise_for_status()
        if sid := r.headers.get("mcp-session-id"):
            self._http.headers["Mcp-Session-Id"] = sid
        return r

    def _rpc(self, method, params=None):
        msg_id = next(self._ids)
        r = self._post({"jsonrpc": "2.0", "id": msg_id, "method": method, "params": params or {}})
        if r.headers.get("content-type", "").startswith("text/event-stream"):
            events = (json.loads(line[5:]) for line in r.text.splitlines() if line.startswith("data:"))
            msg = next(m for m in events if m.get("id") == msg_id)
        else:
            msg = r.json()
        if "error" in msg:
            raise MekoError(f"{method}: {msg['error']}")
        return msg["result"]

    def call(self, tool, **args):
        """Call a Meko tool and return its parsed JSON result."""
        args = {**{k: v for k, v in self.defaults.items() if v is not None and k in self.params[tool]}, **args}
        result = self._rpc("tools/call", {"name": tool, "arguments": args})
        text = "".join(c.get("text", "") for c in result.get("content", []))
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            data = text
        if result.get("isError") or (isinstance(data, dict) and data.get("error")):
            raise MekoError(f"{tool}: {data}")
        return data


if __name__ == "__main__":
    import uuid

    meko = Meko(agent_id="smoke_test", datapack_id=None)
    packs = meko.call("datapack_list", conversation_id=uuid.uuid4().hex)
    print(f"connected: {len(meko.params)} tools | {len(packs)} datapack(s): {', '.join(p['datapack_name'] for p in packs)}")
