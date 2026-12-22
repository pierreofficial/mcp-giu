"""Opt-in Telegram notifications (M14, P13, D18): the `mcp-giu notifier` process.

Its data lives in `giu_cms_mcp.store.notifications` (T113); the keyed hashes it
stores are made by `giu_cms_mcp.notify.keys`. `giu_cms_mcp.notify.copy_key` opens
the students' notifications copies `web` writes (T114); nothing outside this package
imports it.
"""
