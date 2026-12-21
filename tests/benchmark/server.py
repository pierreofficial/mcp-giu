"""Server mode: read named files on a running server, cold then warm, numbers only.

It connects as an MCP client to a local `mcp-giu stdio` (launched here, with a
worker) or a hosted URL (logged in by the MCP SDK's OAuth flow in the browser; the
token stays in memory). It prints no file text, titles, course names or
credentials, and writes nothing.
"""

import asyncio
import contextlib
import os
import sys
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Any, TextIO

from benchmark.measure import FileRead, Tokenizer, read_fully
from benchmark.report import milliseconds, seconds, table, tokens
from mcp.client import Client
from mcp.client.stdio import StdioServerParameters, stdio_client

RUNS = ("cold", "warm")
CLIENT_NAME = "mcp-giu reading benchmark"


@dataclass
class ServerRead:
    label: str
    run: str
    read: FileRead


async def measure(
    client: Client,
    course: int,
    season: int,
    contents: Sequence[int],
    labels: Sequence[str],
    tokenizer: Tokenizer,
    sleep: Callable[[float], Awaitable[None]] | None = asyncio.sleep,
) -> list[ServerRead]:
    """Read each file fully twice: the first run is cold, the second warm."""
    reads = []
    for index, content in enumerate(contents):
        label = labels[index] if index < len(labels) else f"file {index + 1}"
        arguments: dict[str, Any] = {
            "course": course,
            "season": season,
            "contentId": content,
        }
        for run in RUNS:
            read = await read_fully(client.call_tool, arguments, tokenizer, sleep)
            reads.append(ServerRead(label, run, read))
    return reads


SERVER_HEADER = (
    "File",
    "Run",
    "Pages",
    "Calls",
    "Waits",
    "First call tokens",
    "Total tokens",
    "First call (s)",
    "Later calls (ms, mean)",
    "Wall time (s)",
    "Error",
)


def server_rows(reads: Sequence[ServerRead]) -> list[list[str]]:
    """One row per read. *Waits* are `still_processing` answers, retried after a
    pause; *calls* are the rest."""
    rows = []
    for entry in reads:
        read = entry.read
        answered = [call for call in read.calls if call.error is None]
        waits = sum(call.error == "still_processing" for call in read.calls)
        first = answered[0] if answered else None
        rows.append(
            [
                entry.label,
                entry.run,
                str(read.pages_total),
                str(len(answered)),
                str(waits),
                tokens(first.tokens, first.real_tokens) if first else "-",
                tokens(
                    sum(call.tokens for call in answered),
                    None
                    if any(call.real_tokens is None for call in answered)
                    else sum(call.real_tokens or 0 for call in answered),
                ),
                seconds(first.seconds) if first else "-",
                milliseconds([call.seconds for call in answered[1:]]),
                seconds(read.elapsed),
                read.error or "",
            ]
        )
    return rows


def server_report(reads: Sequence[ServerRead]) -> str:
    return table(SERVER_HEADER, server_rows(reads))


def _discard() -> TextIO:
    return open(os.devnull, "w", encoding="utf-8")


@contextlib.asynccontextmanager
async def stdio_server(start_worker: bool = True) -> AsyncIterator[Client]:
    """Launch `mcp-giu stdio` (and `mcp-giu worker`) from this environment, with
    their output discarded so no file name or title reaches the terminal."""
    environment = dict(os.environ)
    worker = None
    if start_worker:
        worker = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "giu_cms_mcp",
            "worker",
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
            env=environment,
        )
    discard = _discard()
    try:
        parameters = StdioServerParameters(
            command=sys.executable,
            args=["-m", "giu_cms_mcp", "stdio"],
            env=environment,
        )
        async with Client(
            stdio_client(parameters, errlog=discard), cache=None
        ) as client:
            yield client
    finally:
        discard.close()
        if worker is not None:
            worker.terminate()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(worker.wait(), timeout=10)


@contextlib.asynccontextmanager
async def hosted_server(url: str) -> AsyncIterator[Client]:
    """Connect to a hosted server, logging in through the browser."""
    from mcp.client.oauth import BrowserAuth

    async with Client(url, auth=BrowserAuth(CLIENT_NAME), cache=None) as client:
        yield client
