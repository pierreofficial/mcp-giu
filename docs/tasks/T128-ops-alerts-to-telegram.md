---
id: T128
title: Ops alerts to Telegram
status: Blocked
milestone: M8
related_prds: [P01]
related_decisions: [D11, D15]
depends_on: [T062, T126]
pr: ""
issue: 305
---

# T128: Ops alerts to Telegram

**Related:** [P01](../prd/P01-product-overview.md), [D11](../tdr/D11-hosting-region-and-provider.md), [D15](../tdr/D15-azure-container-apps-hosting.md#logs-and-monitoring)  
**Engineering:** [operations: alerts](../engineering/operations.md#alerts), [wiring the channels at deploy time](../engineering/operations.md#wiring-the-channels-at-deploy-time), [notifier alerts](../engineering/operations.md#notifier-alerts), [Telegram bot](../engineering/operations.md#telegram-bot), [launch checklist](../engineering/operations.md#launch-checklist), [infra README](../../infra/README.md)  
**Depends on:** [T062](T062-metrics-and-alerts.md), [T126](T126-notifications-monitoring-and-alerts.md)

## What

Every alert sent through the action group `ag-unimcp-prod` reaches the owner on Telegram as well as by email, both when it fires and when it resolves. These are the `event == "alert"` log rule (`alert-unimcp-prod-alert-line`), the file share size alert, the four `alert-unimcp-prod-notifier-*` rules and, if Q5 says so, the subscription budget. Email stays as it is and is the fallback whenever the Telegram path fails.

## Why

- The owner asked for it on 2026-12-22: "اعمل task يبعتها على تيليجرام" ("make a task that sends them to Telegram").
- [T062](T062-metrics-and-alerts.md) decided the alert channels are email, Telegram, SMS or phone, and WhatsApp. Only email exists ([wiring the channels](../engineering/operations.md#wiring-the-channels-at-deploy-time), infra README step 10).
- [T126](T126-notifications-monitoring-and-alerts.md) Q1 sends the notifier's alerts "to the existing Telegram ops relay", which doesn't exist yet.
- The [launch checklist](../engineering/operations.md#launch-checklist) needs "monitoring, alerts (every channel)" tested on production before launch.

## Options considered

What the design must respect, from the current docs and code:

- `unimcp-notifier` has no ingress and long-polls `@mcpuni_bot`. Any other `getUpdates` call on that bot gets a 409 and raises `notify_poll_conflict`. A webhook must never be set on it ([Telegram bot](../engineering/operations.md#telegram-bot)).
- `telegram-bot-token` is readable only by the notifier's identity. A leaked token lets the holder message every linked student ([F4](../engineering/security-review-T111.md#f4-medium-planned-a-leaked-bot-token-is-worse-than-allows-only-messaging)).
- operations.md [Alerts](../engineering/operations.md#alerts) says: "Student notifications use their own bot, separate from the ops alert channel."
- The action group uses the common alert schema. For log alerts the payload has the rule name, severity, fired or resolved and a link to the results, but not the rows. So the app's `rule` (for example `cms_layout_changed`) appears only if the rule splits by it (Q3).

| | (a) An endpoint in `unimcp-web` | (b) A Consumption Logic App (recommended) | (c) An Azure Function (Flex Consumption) |
|---|---|---|---|
| Shape | Action group webhook → a new authenticated route in `web` → Telegram `sendMessage` | Action group Logic App receiver → HTTP trigger → reads the bot token and chat ID from Key Vault with its managed identity (built-in HTTP action) → `sendMessage` | Action group webhook → a new Python function → `sendMessage` |
| Cost a month | $0 | About $0: about 4 built-in actions per alert, the first 4,000 actions a month are free, then $0.000025 each. Action group webhook notifications are free up to 100,000 a month | About $0 compute, plus its storage account (cents) |
| New moving parts | New code in the internet-facing MCP server | One Bicep resource; no code, no image | A new app, a storage account, a deploy job and a runtime to patch |
| Who can call it | Anyone who reaches `web`, so it needs a shared secret or an Entra secure webhook | Only holders of the trigger's signed URL, which Bicep reads with `listCallbackUrl()` and passes straight to the action group (never in the repo or logs), or Entra auth (Q4). The payload is checked against our subscription and rule names, so a leaked URL can't relay arbitrary text | A function key in the URL, or Entra |
| Secrets | `web` would need a bot token, widening F4 to the public app | The Logic App's identity gets Key Vault Secrets User on the two ops secrets only. Token and chat ID are hidden from run history (secure inputs and outputs) | The function's identity reads the secrets |
| When `web` or the notifier is down | Nothing on Telegram (email only) | Still delivered: it depends on neither | Still delivered |
| When the relay or Telegram fails | Email still arrives | Email still arrives (action group receivers are independent). Failed runs raise a `RunsFailed` metric alert, which arrives by email | Email still arrives |

**Recommendation:** (b), with a separate ops-only bot (Q2). It costs about $0 a month, adds one resource and no code, keeps working when `web` or the notifier is down, and doesn't give any new identity the student bot's token.

**Owner decision:** open (Q1 and Q2).

## How

Each step follows the answers to the open questions. The step numbers assume (b); with (a) or (c) the shape of steps 2 to 4 changes as decided in Q1.

1. **Bot and chat ID**, as decided in Q2.
   - With an ops-only bot: create it in BotFather (no groups, privacy on), send it `/start` from the owner's account, and read the chat ID once with `getUpdates` from the owner's machine. Nothing else polls that bot.
   - With `@mcpuni_bot`: `getUpdates` must not be called (see Options considered), so the chat ID comes from Telegram another way, as decided in Q2.
   - Store `ops-telegram-bot-token` and `ops-telegram-chat-id` (the names follow Q2) in Key Vault from the owner's machine, the same way as [`telegram-bot-token`](../../infra/README.md#notifier). They never go in the repository, the workflow, the parameter file or a log. The chat ID isn't a password, but it is personal data, so it is treated as a secret.
2. **The relay** (`infra/modules/ops-relay.bicep`): a Consumption Logic App with a system-assigned identity.
   - An HTTP request trigger with concurrency 1, so messages are sent one at a time, under Telegram's 1 message a second per chat.
   - Two Key Vault reads: the built-in HTTP action, managed identity, audience `https://vault.azure.net`, secure outputs.
   - Validation: the alert ID is in our subscription and the rule is one of ours, or the budget is `unimcp`. Anything else ends the run without sending.
   - The message (format below), then `sendMessage`: plain text, no `parse_mode`, `disable_web_page_preview`, secure inputs, and a retry policy for 429 and 5xx that honours `Retry-After`.
3. **Least privilege** (`keyvault.bicep`): the Logic App's identity gets Key Vault Secrets User on the two ops secrets only, behind `deployRoleAssignments` like the other assignments. It gets no other role.
4. **Action group** (`alerts.bicep`): add a `logicAppReceivers` entry (`useCommonAlertSchema: true`) next to the email receiver. Put it behind a switch (for example `opsTelegramReady`) so nothing is created before the secrets exist, like `notifierSecretsReady`. Add a metric alert on the Logic App's `RunsFailed` to the same action group, so a broken relay is reported by email.
5. If Q3 says so: split `alert-unimcp-prod-alert-line` by the `rule` dimension, so each app rule fires its own alert and its name appears in the message (and the email).
6. If Q5 says so: `scripts/azure-bootstrap.sh budget` adds `contactGroups: [ag-unimcp-prod]` to each of the budget's four notifications, and the relay formats the budget payload, which isn't the common schema.
7. Repeats, as decided in Q6 (see [Rate limits and repeats](#rate-limits-and-repeats)).
8. **Docs.**
   - operations.md: Telegram done in [wiring the channels](../engineering/operations.md#wiring-the-channels-at-deploy-time); a new "Ops relay" section with the message format, the failure modes table below and the runbook (rotate the ops bot token, disable the relay); the [launch checklist](../engineering/operations.md#launch-checklist) channel test.
   - infra/README: the new resource and switch, and step 10.
   - T126 Q1: done by T128.

### Message format

Short, plain text (no Markdown, so nothing in a payload can change the formatting), in English like the rest of the ops docs, at most about 1,000 characters:

```
FIRED | Sev1 | unimcp notifier down
No notify_budget line from the notifier for 10 minutes.
Runbook: https://github.com/pierreofficial/mcp-giu/blob/main/docs/engineering/operations.md#notifier-alerts
Alert: <link to the alert in the Azure portal>
2026-12-22 19:30 UTC
```

- The first line is `FIRED` or `RESOLVED`, the severity, and the rule's display name. With Q3 the alert-line rule adds the app rule, for example `unimcp alert log line: cms_layout_changed`.
- The second line is the rule's description, which already names the operations.md section.
- A budget alert: `BUDGET | unimcp: 80% of 60 USD reached (actual 48.10 USD)`, with a link to the [Hosting cost](../engineering/operations.md#hosting) section.
- The runbook link is picked from the rule name:
  - `…-alert-line`: [Alerts](../engineering/operations.md#alerts), whose table gives each rule's first action.
  - `…-file-share-size`: [File cache size](../engineering/operations.md#file-cache-size).
  - `…-notifier-down` and `…-notifier-budget-at-cap`: [Notifier alerts](../engineering/operations.md#notifier-alerts).
  - `…-notifier-unwrap-by-other` and `…-notifier-unwraps-above-expected`: [Suspected notifier compromise](../engineering/operations.md#suspected-notifier-compromise).
  - Anything else: [Incident basics](../engineering/operations.md#incident-basics).
- Alerts never carry a user, a username or CMS content ([Alerts](../engineering/operations.md#alerts) "Content"), so the message can't either.

### Rate limits and repeats

- The volume is low already:
  - Each app rule alerts at most once every 15 minutes (`DEFAULT_COOLDOWN_SECONDS`).
  - Platform rules run at most every 5 minutes.
  - The rules that describe a state (`down`, `budget-at-cap`, file share size) send one message when they fire and one when they resolve.
- Trigger concurrency 1 keeps sends under Telegram's per-chat limit, and the retry policy waits on 429. The relay keeps no state, so it doesn't dedupe by itself.
- One rule can repeat: `unwraps-above-expected` looks at 1 hour every 15 minutes without auto-resolve, so one burst can fire up to 4 times. Q6 decides whether to accept that or set `muteActionsDuration` on it. Muting also mutes the email.

### Failure modes

| What is down | Email | Telegram | How the owner finds out |
|---|---|---|---|
| `unimcp-web` or `unimcp-worker` | Yes | Yes | The alert itself, if a rule covers it |
| `unimcp-notifier` | Yes | Yes | `…-notifier-down` on both channels |
| The relay (disabled, failing, or Key Vault refuses its reads) | Yes | No | A `RunsFailed` alert by email |
| Telegram (outage, 429) | Yes | Late or no | Retries, then `RunsFailed` by email |
| The ops bot token revoked or rotated | Yes | No until the secret is updated | `RunsFailed` (401) by email |
| Azure Monitor or the action group | No | No | Neither. This risk is accepted, as for email today |

## Acceptance criteria

- [ ] The owner's answers to Q1 to Q6 are recorded, and How and these criteria follow them.
- [ ] `az bicep build --file infra/main.bicep` succeeds. An Infra what-if with the switch on shows only the relay, its role assignments, the action group's new receiver, the `RunsFailed` alert and, with Q3, the alert-line rule's dimension.
- [ ] No bot token, chat ID or trigger URL is in the repository, the workflow, the parameter file or a log line (checked with `git grep` and in the deploy logs). The Logic App's run history shows the Key Vault and Telegram steps as secured.
- [ ] The relay's identity has Key Vault Secrets User on the two ops secrets only (`az role assignment list --assignee <principal> --all`).
- [ ] Live test on production, recorded in the PR:
  - [ ] `az monitor action-group test-notifications create` with a log search alert, a metric alert and (with Q5) a budget sample: each arrives on Telegram in the format above, with the right runbook link, and by email.
  - [ ] The kill-switch end-to-end test ([wiring](../engineering/operations.md#wiring-the-channels-at-deploy-time) step 4): `kill_switch_on` arrives on Telegram and by email.
  - [ ] A file share size or notifier `down` alert that resolves sends a `RESOLVED` message.
  - [ ] With the relay disabled, a test notification still arrives by email.
  - [ ] A failed run raises the `RunsFailed` alert by email.
  - [ ] A POST to the trigger with an alert ID from another subscription sends nothing.
  - [ ] `@mcpuni_bot`'s `getWebhookInfo` is still empty, and no `notify_poll_conflict` was logged.
- [ ] operations.md (wiring, the new Ops relay section, launch checklist) and infra/README are updated. T126 Q1 points to T128.
- [ ] The monthly cost is recorded (expected about $0; plus the Q3 dimensions if chosen).

## Blockers

None. The secrets are set by the owner during implementation (How step 1).

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Which relay: (a) an endpoint in `unimcp-web`, (b) a Consumption Logic App, or (c) an Azure Function ([Options considered](#options-considered))? Recommended: (b) | Open | |
| Q2 | Which bot sends the ops alerts? Reusing `@mcpuni_bot` gives a second identity the student bot's token (wider F4), its chat ID can't be read with `getUpdates`, and it goes against "separate from the ops alert channel" in operations.md. A new ops-only bot has none of these problems. Recommended: a new ops-only bot. Its username and the two Key Vault secret names follow the answer | Open | |
| Q3 | Split the alert-line rule by `rule`, so the app rule's name is in the message and the email? It costs about $0.15 a month for each extra rule name seen (the first is included). Recommended: yes | Open | |
| Q4 | How is the relay's trigger protected: its signed URL plus payload validation, or Entra auth (an action group secure webhook, which needs an app registration)? Recommended: the signed URL plus validation | Open | |
| Q5 | Send the subscription budget alerts (50, 80, 100 % actual, 100 % forecast) to Telegram as well? Recommended: yes | Open | |
| Q6 | `unwraps-above-expected` can repeat up to 4 times for one burst: accept it, or set `muteActionsDuration` on it (which mutes the email too)? Recommended: accept | Open | |
