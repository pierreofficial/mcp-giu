/**
 * The MCP server's address, the one place the site names it (D17 decision 2.4). It is
 * production's free Container Apps address until the custom domain; T108 changes it to
 * https://connect.giu.unimcp.online once T068's hostname is live.
 */
export const SERVER_URL = 'https://unimcp-web.calmforest-8e1c99e5.switzerlandnorth.azurecontainerapps.io';

/** The address students add to their AI app. */
export const MCP_URL = `${SERVER_URL}/mcp`;

/** The server's name in apps that ask for one, and in the commands of the code-app guides (T071). */
export const SERVER_NAME = 'giu';

/** VS Code's install link: opens VS Code and asks to add the server (T071). */
export const VSCODE_INSTALL_URL = `vscode:mcp/install?${encodeURIComponent(
	JSON.stringify({ name: SERVER_NAME, type: 'http', url: MCP_URL }),
)}`;

/** Cursor's install link: opens Cursor and asks to add the server (T071). The config is base64 JSON. */
export const CURSOR_INSTALL_URL = `cursor://anysphere.cursor-deeplink/mcp/install?name=${SERVER_NAME}&config=${encodeURIComponent(
	btoa(JSON.stringify({ url: MCP_URL })),
)}`;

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
