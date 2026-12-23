// The animated app illustrations of the get-started guides (T071): for each app, the screens of
// "how to connect" and one chat that calls list_courses. They evoke each app; they are not copies
// of its interface and are captioned as illustrations. When an app renames a menu, change the
// words here and in the written steps of its guide (site/src/content/docs/get-started/).
import type { ImageMetadata } from 'astro';
import claudeLogo from '../../assets/vendors/claude-logo-slate.svg';
import chatgptLogo from '../../assets/vendors/chatgpt-lockup-black.svg';
import { CONNECTOR_NAME, MCP_URL, SERVER_NAME, SERVER_URL } from '../../config';
import { MESSAGES } from '../../data/notifications';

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

/**
 * GIU Alerts in Telegram: its first message, then one of each kind, as the bot writes them
 * (data/notifications.ts). The first message is the bot's own, without its last three paragraphs
 * (grades in the messages, how to change it, and that GIU Alerts never asks for a password), so it
 * fits the phone.
 */
const welcome = [
	'✅ GIU Alerts is linked to this Telegram account (Mariam).',
	'Notifications are on.',
	"You'll get:\n• New CMS content and announcements\n• Edited announcements\n• Attendance warnings\n• Exam seats\n• Midterm results\n• Transcript\n• Course grades",
	'Quiet hours: 00:00–07:00 (Cairo time). Messages wait until they end.',
].join('\n\n');

const alerts: [message: string, say: string][] = [
	[welcome, 'GIU Alerts says you’re linked, what it will send, and when it stays quiet.'],
	[MESSAGES.content, 'New slides or an announcement on the CMS? One short message.'],
	[MESSAGES.edited, 'An announcement was edited? You see the start of the new text.'],
	[MESSAGES.attendance, 'A new attendance warning, before it’s too late.'],
	[MESSAGES.seat, 'Your exam seat, as soon as it’s out.'],
	[MESSAGES.courseGrade, 'With grade access, it says a grade is out. Send /grades on to see the grade too.'],
	[MESSAGES.expiry, 'And a heads-up before your GIU password expires.'],
];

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
				kind: 'form',
				url: 'claude.ai/customize/connectors',
				title: 'Add custom connector',
				fields: [
					{ label: 'Name', value: CONNECTOR_NAME },
					{ label: 'Remote MCP server URL', value: MCP_URL },
				],
				button: 'Add',
				say: `Open the guide’s settings link in your phone’s browser. The Add custom connector box opens with ${CONNECTOR_NAME} filled in. Tap Add.`,
			},
			{
				kind: 'list',
				url: 'claude.ai/customize/connectors',
				title: 'Connectors',
				rows: [{ text: CONNECTOR_NAME, sub: 'Custom', icon: 'plug', action: 'Connect', tap: true }],
				say: `Tap Connect next to ${CONNECTOR_NAME}.`,
			},
			signin('claude.ai'),
			{
				kind: 'list',
				url: 'claude.ai/customize/connectors',
				title: 'Connectors',
				rows: [{ text: CONNECTOR_NAME, sub: 'Custom', icon: 'plug', badge: 'Connected' }],
				say: `Done. ${CONNECTOR_NAME} now shows up in the Claude app on your phone too.`,
			},
		],
		chat: { placeholder: 'Reply to Claude…', tool: `${CONNECTOR_NAME} · list_courses` },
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
				say: 'Open the guide’s settings link in your phone’s browser: it opens Plugins on chatgpt.com. Tap +, then Add custom MCP server.',
			},
			{
				kind: 'form',
				url: 'chatgpt.com/plugins',
				title: 'New MCP server',
				fields: [
					{ label: 'Name', value: CONNECTOR_NAME, typed: true },
					{ label: 'MCP server URL', value: MCP_URL, pasted: true },
					{ label: 'Authentication', value: 'OAuth' },
				],
				check: 'I understand and want to continue',
				button: 'Create',
				say: `Name it ${CONNECTOR_NAME}, paste the link, pick OAuth, tick the box, then tap Create.`,
			},
			signin('ChatGPT'),
			{
				kind: 'list',
				url: 'chatgpt.com/plugins',
				title: 'Plugins',
				rows: [{ text: CONNECTOR_NAME, sub: 'Custom', icon: 'plug', badge: 'Connected' }],
				say: `Done. ${CONNECTOR_NAME} now shows up in the ChatGPT app on your phone too.`,
			},
		],
		chat: { placeholder: 'Ask anything', tool: `${CONNECTOR_NAME} · list_courses` },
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
				say: 'Open the guide’s settings link in your phone’s browser: it opens Connected Apps on gemini.google.com. Tap Add a custom app.',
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
				rows: [{ text: CONNECTOR_NAME, sub: 'Custom app', icon: 'plug', toggle: true }],
				say: `Done. ${CONNECTOR_NAME} now works in the Gemini app on your phone too.`,
			},
		],
		chat: { placeholder: 'Ask Gemini', tool: `${CONNECTOR_NAME} · list_courses`, send: 'plane' },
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
				title: `${CONNECTOR_NAME} connected`,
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
				say: 'After you sign in, open GIU Alerts from the button on the page and tap Start.',
			},
			...alerts.map(([, say], at): Frame => ({
				kind: 'messages',
				title: 'GIU Alerts',
				messages: alerts.slice(0, at + 1).map(([text]) => text),
				say,
			})),
		],
	},
};
