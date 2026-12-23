# Contributing to GIU MCP

Thanks for helping. GIU MCP is a small student project that many students rely on, so changes go through a few rules.

## Report a bug or ask for a feature

Open an [issue](https://github.com/pierreofficial/mcp-giu/issues/new/choose). Say which AI app you use (Claude, ChatGPT, Gemini, ...) and what you asked.

**Never paste your password, student ID, grades, tokens or real CMS pages** into an issue, screenshot or log. Describe the page instead, or use made-up names.

Security problems go to [SECURITY.md](SECURITY.md), not to issues. Privacy or data deletion requests go to pierre.remon.raafat@gmail.com.

## Change the code

1. Read [AGENTS.md](AGENTS.md). Its rules apply to humans and AI agents alike. The most important ones:
   - **Read-only toward the CMS and portal.** Every request goes through the allow-list ([D08](docs/tdr/D08-read-only-request-allow-list.md)).
   - **Never retry a 401.** It can lock a student's university account.
   - **No personal data in the repo:** test fixtures are synthetic.
   - **Docs agree with code:** update the PRD, TDR or engineering doc in the same PR.
2. Set up your machine with [dev setup](docs/engineering/dev-setup.md).
3. Work comes from a task in [docs/tasks/](docs/tasks/README.md). For something new, open an issue first so we can agree on it and write the task.
4. Before opening a pull request, run the checks CI runs:

   ```sh
   uv run ruff check .
   uv run ruff format --check .
   uv run mypy
   uv run pytest
   ```

5. Open one pull request per task, on a `task/TXXX-short-slug` branch, with `Closes #<issue>` in the description ([open-pr](.github/skills/open-pr/SKILL.md)).

By contributing, you agree that your contribution is licensed under the [AGPL-3.0](LICENSE).
