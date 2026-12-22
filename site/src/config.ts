/**
 * The MCP server's address, the one place the site names it (D17 decision 2.4): its own
 * domain since T068's hostname went live. It must equal the server's PUBLIC_URL, the only
 * host accepted on /mcp.
 */
export const SERVER_URL = 'https://connect.giu.unimcp.online';

/** The address students add to their AI app. */
export const MCP_URL = `${SERVER_URL}/mcp`;

/**
 * The connector's name where a student types or sees it in a chat app (Claude, ChatGPT,
 * Gemini), the same as the server's title (T131, T134).
 */
export const CONNECTOR_NAME = 'GIU MCP';

/**
 * The server's key in config files and its name in the code-app commands (T071, T134), the
 * same as the server's own name (T131). No space: the CLIs take it as one word, and the
 * ChatGPT desktop app's server names allow only letters, digits, `-` and `_`.
 */
export const SERVER_NAME = 'giu-mcp';

/** VS Code's install link: opens VS Code and asks to add the server (T071). */
export const VSCODE_INSTALL_URL = `vscode:mcp/install?${encodeURIComponent(
	JSON.stringify({ name: SERVER_NAME, type: 'http', url: MCP_URL }),
)}`;

/** Cursor's install link: opens Cursor and asks to add the server (T071). The config is base64 JSON. */
export const CURSOR_INSTALL_URL = `cursor://anysphere.cursor-deeplink/mcp/install?name=${SERVER_NAME}&config=${encodeURIComponent(
	btoa(JSON.stringify({ url: MCP_URL })),
)}`;

/**
 * The page of each chat app where a student adds GIU, for the phone steps of its guide (T129).
 * A tapped link can open the app's phone app, where GIU can't be added. Each address carries the
 * marker that the app's apple-app-site-association file excludes from opening its iPhone app
 * (`?no_universal_links=1`, `#no_universal_links`); Gemini's /apps page isn't in its file.
 * Claude's also opens the "Add custom connector" form with GIU MCP filled in. That isn't in
 * Anthropic's docs, so the guide's steps still work when the form opens empty.
 */
export const SETTINGS_LINKS = {
	claude: `https://claude.ai/customize/connectors?modal=add-custom-connector&connectorName=${encodeURIComponent(CONNECTOR_NAME)}&connectorUrl=${encodeURIComponent(MCP_URL)}#no_universal_links`,
	chatgpt: 'https://chatgpt.com/plugins?no_universal_links=1',
	gemini: 'https://gemini.google.com/apps',
};

/** Who runs the service, named on the privacy and terms pages (T070 Q1). */
export const OPERATOR = 'Pierre';

/** The "Disconnect all devices" page on the server (P07 R15). */
export const DISCONNECT_URL = `${SERVER_URL}/disconnect`;

/**
 * The one contact for privacy, data deletion and support requests (T070 Q2): the privacy,
 * terms and FAQ pages and the footer all use it.
 */
export const SUPPORT_EMAIL = 'pierre.remon.raafat@gmail.com';

/** The Telegram bot that sends notifications (P13, D18), and its display name. */
export const TELEGRAM_BOT = 'mcpuni_bot';
export const TELEGRAM_BOT_NAME = 'GIU Alerts';

/**
 * Whether students can turn Telegram notifications on yet (T125). While false, the site says
 * "coming soon" and never links to the bot. The launch sets it to true.
 */
export const NOTIFICATIONS_LIVE = false;

/** Where bugs are reported (T070 Q2). */
export const ISSUES_URL = 'https://github.com/pierreofficial/mcp-giu/issues';

/** The header's site links, on the landing page and the docs pages (T104 step 6). */
export const NAV_LINKS = [
	{ label: 'Get started', href: '/get-started/' },
	{ label: 'Prompts', href: '/prompts/' },
	{ label: 'Tools', href: '/tools/' },
	{ label: 'FAQ', href: '/faq/' },
];
