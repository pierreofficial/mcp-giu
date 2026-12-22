---
id: T129
title: Phone-friendly settings links in the guides
status: In Review
milestone: M13
related_prds: [P12, P01]
related_decisions: [D17]
depends_on: [T071]
pr: "https://github.com/pierreofficial/mcp-giu/pull/317"
issue: 316
---

# T129: Phone-friendly settings links in the guides

**Related:** [P12](../prd/P12-public-website.md) R3, [P01 supported apps](../prd/P01-product-overview.md#supported-apps), [D17](../tdr/D17-static-website-on-azure-static-web-apps.md)  
**Engineering:** [design-system: website](../engineering/design-system.md#website)  
**Depends on:** [T071](T071-student-guide.md)

## What

On a phone, tapping the chatgpt.com, claude.ai or gemini.google.com link in a guide can open the app's phone app instead of the website, and a custom connector can only be added on the website. The phone flow of the Claude, ChatGPT and Gemini guides gets a "Copy the settings link" button with one line saying to paste it into the browser's address bar (an address typed or pasted there never opens an app), plus links that avoid the phone app where the app allows it. The Claude link opens the "Add custom connector" form with GIU's name and address already filled in.

## Why

- The owner, 2026-12-22: students on phones tap the ChatGPT or Gemini link and land in the native app, where they can't add GIU; the website should open on the connector settings instead, ideally on the "add connector" screen.
- [P12](../prd/P12-public-website.md) R3 and [T071](T071-student-guide.md) step 4: the phone-only flow goes through the phone's browser, with a settings link and a long-press tip.

## How

1. Whether a tapped `https` link opens a phone app is decided by the phone (iOS universal links, Android app links) from files each app's website publishes. Read them (2026-12-22):
   - `chatgpt.com/.well-known/apple-app-site-association` excludes any address with `?no_universal_links=1` or the fragment `#no_universal_links` from opening the iOS app.
   - `claude.ai/.well-known/apple-app-site-association` excludes the fragment `#no_universal_links`, and lists `/customize/connectors?modal=add-custom-connector` as an address the iOS app opens, which confirms the pre-fill address exists.
   - `gemini.google.com/.well-known/apple-app-site-association` doesn't list `/apps`, so that page stays in the browser on iOS.
   - Android app links match the host and path only, so on Android the apps can catch every link. An `intent://` link with `package=com.android.chrome` asks Android to open the address in Chrome itself, with `S.browser_fallback_url` for phones without Chrome.
2. Settings links, in `site/src/config.ts`, built from `MCP_URL`:
   - Claude: `https://claude.ai/customize/connectors?modal=add-custom-connector&connectorName=GIU&connectorUrl=<MCP_URL, encoded>#no_universal_links`. The pre-fill is not in Anthropic's docs (a third-party article and Claude's own app-link file), so the written steps still say what to do if the form opens empty.
   - ChatGPT: `https://chatgpt.com/plugins?no_universal_links=1`, the **Plugins** page the guide already uses (its app-link file lists `/plugins` as opening the iPhone app, so the marker matters). No link opens ChatGPT's form with the address filled in.
   - Gemini: `https://gemini.google.com/apps`, the Connected Apps page the guide already uses. No link opens Gemini's "Add a custom app" form.
3. A `SettingsLink` guide component, used in the phone tab of the three guides: the link and a big **Copy the settings link** button (the primary action), one line saying to paste it into the address bar of Chrome or Safari, an **Open in Chrome** button shown only on Android (the `intent://` link), an **Open** link everywhere else, and the long-press **Open in browser** tip. It keeps the copy button's live-region announcement and the sticker style.
4. Rewrite the phone steps around it: open the settings page first, then copy the GIU link from the guide (or, for Claude, check the pre-filled form). The computer tab stays as it is.
5. Update the phone screens in `demos.ts` where an address or a first step changes, and [P01 supported apps](../prd/P01-product-overview.md#supported-apps) and [T071](T071-student-guide.md) step 4, which say there is no pre-fill link.

## Acceptance criteria

- [x] The phone tab of the Claude, ChatGPT and Gemini guides starts with a **Copy the settings link** button and a one-line paste-into-the-address-bar instruction (build output review).
- [x] The Claude phone flow uses the pre-fill link built from `MCP_URL`, and its steps still work if the form opens empty.
- [x] The **Open in Chrome** `intent://` link is shown only on Android; other phones and computers see a normal `https` link (checked in a browser with an Android and an iPhone user agent).
- [x] The computer tabs are unchanged.
- [x] `npm run build`, `npm run check` and `npm run check:links` pass.
- [x] P01 and T071 no longer say there is no pre-fill link for Claude.

## Notes

- Not testable without a real phone: whether Chrome on Android keeps the `intent://` link in a Chrome tab, whether iOS honours `no_universal_links` on chatgpt.com and claude.ai, whether ChatGPT returns to the Plugins page after its sign-in page, and whether Claude's pre-fill survives a sign-in. The written steps cover each case.

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | T071 already built the phone flow with a settings link and a long-press tip. What is different here? | Answered | Coordinator, 2026-12-22, from the owner: tapped links still open the phone apps. Add a copy-the-settings-link button with paste-into-the-address-bar as the sure path, an Android link that forces the browser, and Claude's pre-fill link (marked unofficial). The computer flow stays as it is. |
| Q2 | Is there a direct link to Gemini's "Add a custom app" form? | Answered | No: Google's help gives only the menu path, so the guide links the Connected Apps page (`gemini.google.com/apps`), checked to load on 2026-12-22. |
