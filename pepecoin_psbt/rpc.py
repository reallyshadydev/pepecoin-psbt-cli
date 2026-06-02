"""Minimal JSON-RPC client for Pepecoin Core."""

from __future__ import annotations

import base64
import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any


class RpcError(RuntimeError):
    def __init__(self, code: int | None, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def default_datadir() -> Path:
    return Path(os.environ.get("PEPECOIN_DATADIR", Path.home() / ".pepecoin"))


def load_pepecoin_conf(datadir: Path) -> dict[str, str]:
    conf_path = datadir / "pepecoin.conf"
    if not conf_path.is_file():
        return {}
    out: dict[str, str] = {}
    for line in conf_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            continue
        key, _, value = line.partition("=")
        out[key.strip()] = value.strip().strip('"').strip("'")
    return out


class PepecoinRpc:
    def __init__(
        self,
        *,
        url: str | None = None,
        user: str | None = None,
        password: str | None = None,
        datadir: Path | None = None,
        timeout: int = 120,
    ):
        datadir = datadir or default_datadir()
        conf = load_pepecoin_conf(datadir)

        host = conf.get("rpcconnect", "127.0.0.1")
        port = conf.get("rpcport", "33873")
        self.user = user or conf.get("rpcuser") or os.environ.get("PEPECOIN_RPC_USER", "")
        self.password = password or conf.get("rpcpassword") or os.environ.get("PEPECOIN_RPC_PASSWORD", "")

        if url:
            self.url = url.rstrip("/")
        else:
            env_url = os.environ.get("PEPECOIN_RPC_URL")
            self.url = (env_url or f"http://{host}:{port}").rstrip("/")

        if not self.user or not self.password:
            cookie = datadir / ".cookie"
            if cookie.is_file():
                raw = cookie.read_text(encoding="utf-8").strip()
                if ":" in raw:
                    self.user, self.password = raw.split(":", 1)

        self.timeout = timeout
        self.datadir = datadir

    def call(self, method: str, params: list | None = None) -> Any:
        params = params if params is not None else []
        body = json.dumps({"jsonrpc": "1.0", "id": "pepecoin-psbt", "method": method, "params": params}).encode()
        auth = base64.b64encode(f"{self.user}:{self.password}".encode()).decode()
        req = urllib.request.Request(
            self.url + "/",
            data=body,
            headers={"Content-Type": "text/plain;", "Authorization": f"Basic {auth}"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                data = json.loads(resp.read().decode())
        except urllib.error.HTTPError as e:
            raise RpcError(e.code, f"HTTP {e.code}: {e.read().decode(errors='replace')[:500]}") from e
        except urllib.error.URLError as e:
            raise RpcError(None, f"RPC connection failed: {e}") from e

        if data.get("error"):
            err = data["error"]
            raise RpcError(err.get("code"), err.get("message", str(err)))
        return data.get("result")

def pepe_to_ribbits(amount: float | str) -> int:
    if isinstance(amount, str):
        amount = float(amount)
    return int(round(amount * 100_000_000))


def ribbits_to_pepe(ribbits: int) -> str:
    return f"{ribbits / 100_000_000:.8f}".rstrip("0").rstrip(".") or "0"


def parse_amount_pepe(s: str) -> int:
    s = s.strip()
    if re.fullmatch(r"\d+", s):
        return int(s)
    return pepe_to_ribbits(float(s))
