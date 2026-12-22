// The animated app illustrations of the get-started guides (T071): for each app, the screens of
// "how to connect" and one chat that calls list_courses. They evoke each app; they are not copies
// of its interface and are captioned as illustrations. When an app renames a menu, change the
// words here and in the written steps of its guide (site/src/content/docs/get-started/).
import type { ImageMetadata } from 'astro';
import claudeLogo from '../../assets/vendors/claude-logo-slate.svg';
import chatgptLogo from '../../assets/vendors/chatgpt-lockup-black.svg';
import { MCP_URL, SERVER_NAME, SERVER_URL } from '../../config';

export type AppId =
	| 'claude'
	| 'chatgpt'
	| 'gemini'
	| 'vscode'
	| 'cursor'
	| 'claude-code'
	| 'gemini-cli'
	| 'giu'
	| 'telegram';

/** One row of a list screen. `tap` marks what the finger taps on that screen. */
export type Row = {
	text: string;
	sub?: string;
	icon?: 'plus' | 'plug' | 'search';
	/** A button at the end of the row; with `tap`, the button is what gets tapped. */
	action?: string;
	/** A status at the end of the row, such as "Connected". */
	badge?: string;
	/** A switch at the end of the row, turned on. */
	toggle?: boolean;
	tap?: boolean;
};

/** `typed` types the value in; `pasted` drops it in at once, as the guides say to paste links. */
export type Field = { label: string; value: string; typed?: boolean; pasted?: boolean };

export type Line = { text: string; kind?: 'cmd' | 'out' | 'ok' | 'pick'; typed?: boolean };

type FrameBase = {
	/** The step, in a few words; shown beside the illustration. */
	say: string;
	/** The page's address, shown in a browser bar. */
	url?: string;
};

export type Frame = FrameBase &
	(
		| { kind: 'list'; title: string; search?: string; rows: Row[] }
		| { kind: 'form'; title: string; fields: Field[]; check?: string; button: string }
		| { kind: 'signin'; client: string }
		| { kind: 'terminal'; title?: string; lines: Line[] }
		| { kind: 'note'; title: string; text: string; done?: boolean }
		/** A messaging chat with a bot: its messages, oldest first; `start` shows the Start button. */
		| { kind: 'messages'; title: string; messages: string[]; start?: boolean }
	);

export type Demo = {
	name: string;
	/** The vendor's own mark, as on the landing page; the others show their name only. */
	logo?: ImageMetadata;
	device: 'phone' | 'computer';
	/** Terminal apps show their chat as a terminal session. */
	terminal?: boolean;
	connect: Frame[];
	/** `send` is the shape of the send button's icon: an up arrow (default) or a paper plane. */
	chat?: { placeholder: string; tool: string; mode?: string; send?: SendIcon };
};

export type SendIcon = 'arrow' | 'plane';

const host = new URL(SERVER_URL).host;

/** The server's GIU sign-in page, as every app opens it (src/giu_cms_mcp/web/strings/en.json). */
const signin = (client: string): Frame => ({
	kind: 'signin',
	client,
	url: host,
	say: 'Sign in with your GIU username and password, then tap Connect.',
});

/** GIU Alerts' first message in Telegram (P13; the bot's real text is in T115). */
const welcome =
	'✅ Linked. New CMS content, announcements, attendance warnings and exam seats will come here. Quiet hours: 00:00–07:00. GIU Alerts never asks for your password or a code.';

export const QUESTION = 'What courses am I taking this semester?';
export const ANSWER = {
	intro: 'You’re taking 4 courses this semester:',
	courses: ['DEMO 201 · Data Structures', 'DEMO 214 · Digital Logic', 'DEMO 230 · Probability', 'DEMO 105 · Academic English'],
	outro: 'Want me to check their latest announcements?',
};

export const demos: Record<AppId, Demo> = {
	claude: {
		name: 'Claude',
		logo: claudeLogo,
		device: 'phone',
		connect: [
			{
				kind: 'list',
				url: 'claude.ai/customize/connectors',
				title: 'Connectors',
				rows: [
					{ text: 'Browse connectors', icon: 'search' },
					{ text: 'Add custom connector', icon: 'plus', tap: true },
				],
				say: 'In your phone’s browser, open Connectors on claude.ai. Tap Add custom connector.',
			},
			{
				kind: 'form',
				url: 'claude.ai/customize/connectors',
				title: 'Add custom connector',
				fields: [
					{ label: 'Name', value: 'GIU', typed: true },
					{ label: 'Remote MCP server URL', value: MCP_URL, pasted: true },
				],
				button: 'Add',
				say: 'Name it GIU, paste the link, then tap Add.',
			},
			{
				kind: 'list',
				url: 'claude.ai/customize/connectors',
				title: 'Connectors',
				rows: [{ text: 'GIU', sub: 'Custom', icon: 'plug', action: 'Connect', tap: true }],
				say: 'Tap Connect next to GIU.',
			},
			signin('claude.ai'),
			{
				kind: 'list',
				url: 'claude.ai/customize/connectors',
				title: 'Connectors',
				rows: [{ text: 'GIU', sub: 'Custom', icon: 'plug', badge: 'Connected' }],
				say: 'Done. GIU now shows up in the Claude app on your phone too.',
			},
		],
		chat: { placeholder: 'Reply to Claude…', tool: 'GIU · list_courses' },
	},
	chatgpt: {
		name: 'ChatGPT',
		logo: chatgptLogo,
		device: 'phone',
		connect: [
			{
				kind: 'list',
				url: 'chatgpt.com/plugins',
				title: 'Plugins',
				rows: [{ text: 'Add custom MCP server', icon: 'plus', tap: true }],
				say: 'In your phone’s browser, open Plugins on chatgpt.com. Tap +, then Add custom MCP server.',
			},
			{
				kind: 'form',
				url: 'chatgpt.com/plugins',
				title: 'New MCP server',
				fields: [
					{ label: 'Name', value: 'GIU', typed: true },
					{ label: 'MCP server URL', value: MCP_URL, pasted: true },
					{ label: 'Authentication', value: 'OAuth' },
				],
				check: 'I understand and want to continue',
				button: 'Create',
				say: 'Name it GIU, paste the link, pick OAuth, tick the box, then tap Create.',
			},
			signin('ChatGPT'),
			{
				kind: 'list',
				url: 'chatgpt.com/plugins',
				title: 'Plugins',
				rows: [{ text: 'GIU', sub: 'Custom', icon: 'plug', badge: 'Connected' }],
				say: 'Done. GIU now shows up in the ChatGPT app on your phone too.',
			},
		],
		chat: { placeholder: 'Ask anything', tool: 'GIU · list_courses' },
	},
	gemini: {
		name: 'Gemini',
		device: 'phone',
		connect: [
			{
				kind: 'list',
				url: 'gemini.google.com/apps',
				title: 'Connected Apps',
				rows: [
					{ text: 'Custom apps', sub: 'Apps you add yourself' },
					{ text: 'Add a custom app', icon: 'plus', tap: true },
				],
				say: 'On gemini.google.com, open Connected Apps. Tap Add a custom app.',
			},
			{
				kind: 'form',
				url: 'gemini.google.com/apps',
				title: 'Add a custom app',
				fields: [{ label: 'MCP server URL', value: MCP_URL, pasted: true }],
				button: 'Next',
				say: 'Paste the link, then tap Next.',
			},
			signin('Gemini'),
			{
				kind: 'list',
				url: 'gemini.google.com/apps',
				title: 'Connected Apps',
				rows: [{ text: 'GIU', sub: 'Custom app', icon: 'plug', toggle: true }],
				say: 'Done. GIU now works in the Gemini app on your phone too.',
			},
		],
		chat: { placeholder: 'Ask Gemini', tool: 'GIU · list_courses', send: 'plane' },
	},
	vscode: {
		name: 'VS Code',
		device: 'computer',
		connect: [
			{
				kind: 'list',
				title: 'Command Palette',
				search: '>MCP: Add Server',
				rows: [{ text: 'MCP: Add Server…', tap: true }, { text: 'MCP: List Servers' }],
				say: 'Open the Command Palette and run MCP: Add Server.',
			},
			{
				kind: 'list',
				title: 'Choose the type of MCP server',
				rows: [{ text: 'Command (stdio)' }, { text: 'HTTP (HTTP or Server-Sent Events)', tap: true }],
				say: 'Pick HTTP.',
			},
			{
				kind: 'form',
				title: 'Enter Server URL',
				fields: [{ label: 'URL', value: MCP_URL, pasted: true }],
				button: 'Enter',
				say: 'Paste the link and press Enter.',
			},
			{
				kind: 'form',
				title: 'Enter Server ID',
				fields: [{ label: 'Server ID', value: SERVER_NAME, typed: true }],
				button: 'Enter',
				say: `Name it ${SERVER_NAME} and press Enter.`,
			},
			{
				kind: 'list',
				title: 'Where should it be saved?',
				rows: [{ text: 'Global', sub: 'All your workspaces', tap: true }, { text: 'Workspace' }],
				say: 'Pick Global.',
			},
			{
				kind: 'list',
				title: `“${SERVER_NAME}” wants to sign in`,
				rows: [{ text: 'Allow', tap: true }, { text: 'Cancel' }],
				say: 'Allow the sign-in.',
			},
			signin('Visual Studio Code'),
			{
				kind: 'list',
				title: 'MCP Servers',
				rows: [{ text: SERVER_NAME, sub: 'HTTP', icon: 'plug', badge: 'Running' }],
				say: `Done. ${SERVER_NAME} is running.`,
			},
		],
		chat: { placeholder: 'Ask Copilot', tool: `Ran list_courses · ${SERVER_NAME} (MCP Server)`, mode: 'Agent', send: 'plane' },
	},
	cursor: {
		name: 'Cursor',
		device: 'computer',
		connect: [
			{
				kind: 'list',
				title: 'Cursor Settings',
				rows: [{ text: 'General' }, { text: 'Agents' }, { text: 'Tools & MCP', tap: true }],
				say: 'Open Cursor Settings → Tools & MCP.',
			},
			{
				kind: 'list',
				title: 'Tools & MCP',
				rows: [{ text: 'New MCP Server', icon: 'plus', tap: true }],
				say: 'Click New MCP Server.',
			},
			{
				kind: 'terminal',
				title: 'mcp.json',
				lines: [
					{ text: '{', kind: 'out' },
					{ text: '  "mcpServers": {', kind: 'out' },
					{ text: `    "${SERVER_NAME}": { "url": "${MCP_URL}" }`, kind: 'cmd', typed: true },
					{ text: '  }', kind: 'out' },
					{ text: '}', kind: 'out' },
				],
				say: 'Add the server to mcp.json and save.',
			},
			{
				kind: 'list',
				title: 'Tools & MCP',
				rows: [{ text: SERVER_NAME, sub: 'Needs sign-in', icon: 'plug', action: 'Connect', tap: true }],
				say: `Click Connect next to ${SERVER_NAME}.`,
			},
			signin('Cursor'),
			{
				kind: 'list',
				title: 'Tools & MCP',
				rows: [{ text: SERVER_NAME, sub: 'Tools enabled', icon: 'plug', toggle: true }],
				say: `Done. ${SERVER_NAME} is on.`,
			},
		],
		chat: { placeholder: 'Plan, search, build anything', tool: 'Called MCP tool list_courses', mode: 'Agent' },
	},
	'claude-code': {
		name: 'Claude Code',
		device: 'computer',
		terminal: true,
		connect: [
			{
				kind: 'terminal',
				lines: [
					{ text: `claude mcp add --transport http ${SERVER_NAME} ${MCP_URL}`, kind: 'cmd', typed: true },
					{ text: `Added HTTP MCP server ${SERVER_NAME}`, kind: 'out' },
				],
				say: 'Add the server with one command.',
			},
			{
				kind: 'terminal',
				lines: [
					{ text: 'claude', kind: 'cmd' },
					{ text: '/mcp', kind: 'cmd', typed: true },
					{ text: `${SERVER_NAME} · needs authentication`, kind: 'out' },
					{ text: '❯ Authenticate', kind: 'pick' },
				],
				say: `Start claude, type /mcp, pick ${SERVER_NAME}, then Authenticate.`,
			},
			signin('Claude Code'),
			{
				kind: 'terminal',
				lines: [
					{ text: '/mcp', kind: 'cmd' },
					{ text: `✔ ${SERVER_NAME} · connected`, kind: 'ok' },
				],
				say: `Done. ${SERVER_NAME} is connected.`,
			},
		],
		chat: { placeholder: '', tool: `${SERVER_NAME} - list_courses (MCP)` },
	},
	'gemini-cli': {
		name: 'Gemini CLI',
		device: 'computer',
		terminal: true,
		connect: [
			{
				kind: 'terminal',
				lines: [
					{ text: `gemini mcp add --scope user --transport http ${SERVER_NAME} ${MCP_URL}`, kind: 'cmd', typed: true },
					{ text: `MCP server "${SERVER_NAME}" added to user settings.`, kind: 'out' },
				],
				say: 'Add the server with one command.',
			},
			{
				kind: 'terminal',
				lines: [
					{ text: 'gemini', kind: 'cmd' },
					{ text: `/mcp auth ${SERVER_NAME}`, kind: 'cmd', typed: true },
					{ text: 'Opening your browser to sign in…', kind: 'out' },
				],
				say: `Start gemini and type /mcp auth ${SERVER_NAME}.`,
			},
			signin('Gemini CLI'),
			{
				kind: 'terminal',
				lines: [
					{ text: '/mcp list', kind: 'cmd', typed: true },
					{ text: `● ${SERVER_NAME} · Ready`, kind: 'ok' },
				],
				say: `Done. /mcp list shows ${SERVER_NAME} as ready.`,
			},
		],
		chat: { placeholder: '', tool: `list_courses (${SERVER_NAME} MCP Server)` },
	},
	giu: {
		name: 'GIU sign-in',
		device: 'phone',
		connect: [
			signin('your AI app'),
			{
				kind: 'note',
				url: host,
				title: 'Checking…',
				text: 'The server asks the GIU CMS whether your username and password are right.',
				say: 'The page checks your sign-in with the CMS. This takes a few seconds.',
			},
			{
				kind: 'note',
				title: 'GIU connected',
				text: 'You’re back in your AI app. Ask it about your courses.',
				done: true,
				say: 'You’re sent back to your AI app, connected.',
			},
		],
	},
	telegram: {
		name: 'GIU Alerts',
		device: 'phone',
		connect: [
			{
				kind: 'messages',
				title: 'GIU Alerts',
				messages: [],
				start: true,
				say: 'Open the link your AI app gives you. GIU Alerts opens in Telegram: tap Start.',
			},
			{
				kind: 'messages',
				title: 'GIU Alerts',
				messages: [welcome],
				say: 'GIU Alerts says you’re linked, what it will send, and when it stays quiet.',
			},
			{
				kind: 'messages',
				title: 'GIU Alerts',
				messages: [welcome, '📢 DEMO 201: new content: Lecture 7 slides'],
				say: 'New slides on the CMS? You get one short message.',
			},
			{
				kind: 'messages',
				title: 'GIU Alerts',
				messages: [welcome, '📢 DEMO 201: new content: Lecture 7 slides', '🪑 Exam seats: DEMO 230 final, Mon 13 Jan, 09:00, hall B3, seat 42'],
				say: 'Your exam seat, as soon as it’s out.',
			},
			{
				kind: 'messages',
				title: 'GIU Alerts',
				messages: [
					welcome,
					'📢 DEMO 201: new content: Lecture 7 slides',
					'🪑 Exam seats: DEMO 230 final, Mon 13 Jan, 09:00, hall B3, seat 42',
					'📝 DEMO 214: new grade: Quiz 3',
				],
				say: 'With grade access, it says a grade is out. Never the grade itself.',
			},
		],
	},
};
