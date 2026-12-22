// The apps on the landing page (T104): the "works with" logo row in the hero and the full list
// lower down. Only apps checked with GIU MCP are listed (docs/prd/P01-product-overview.md,
// "Supported apps"). The vendor marks are the official, unmodified files from each vendor's
// brand page (Anthropic press kit, openai.com/brand, Google's Gemini press assets,
// cursor.com/brand), shown only to say the app works with GIU MCP; only their containers move.
import { getImage } from 'astro:assets';
import type { ImageMetadata } from 'astro';
import claudeSlate from '../../assets/vendors/claude-logo-slate.svg';
import chatgptBlack from '../../assets/vendors/chatgpt-lockup-black.svg';
import geminiLogo from '../../assets/vendors/gemini-logo.png';
import cursorLockup from '../../assets/vendors/cursor-lockup-light.svg';

export type Mark = { name: string; src: string; width: number; height: number; tight?: boolean };

// Heights give the marks a similar optical size; the ChatGPT lockup carries its own clear space.
// Google ships the Gemini mark only as a large PNG, so it is served resized (2x), not altered.
export async function mark(name: string, img: ImageMetadata, height: number, tight = false): Promise<Mark> {
	const width = Math.round((img.width / img.height) * height);
	const src = img.format === 'svg' ? img.src : (await getImage({ src: img, height: height * 2, format: 'webp' })).src;
	return { name, src, width, height, tight };
}

export const logoRow: Mark[] = await Promise.all([
	mark('Claude', claudeSlate, 18),
	mark('ChatGPT', chatgptBlack, 36, true),
	mark('Gemini', geminiLogo, 21),
	mark('Cursor', cursorLockup, 22),
]);

/** Chat apps: the easy way in, on a phone or a laptop. */
export const chatApps = [
	{
		name: 'Claude',
		where: 'Web, desktop and phone. The free plan works.',
		how: 'Settings → Connectors → Add custom connector.',
		href: '/get-started/claude/',
		guide: 'Claude guide',
	},
	{
		name: 'ChatGPT',
		where: 'Web, desktop and phone. The free plan works.',
		how: 'Plugins → + → Add custom MCP server (older menus: Settings → Apps → Developer mode → Create).',
		href: '/get-started/chatgpt/',
		guide: 'ChatGPT guide',
	},
	{
		name: 'Gemini',
		where: 'Web and phone. Needs a personal Google account (not your university one), and you must be 18 or older.',
		how: 'Settings → Connected apps → Add a custom app.',
		href: '/get-started/gemini/',
		guide: 'Gemini guide',
	},
];

/** Apps for people who write code. They work too; setup takes a few more steps. */
export const codeApps = [
	{ name: 'VS Code', note: 'with GitHub Copilot', href: '/get-started/vscode/' },
	{ name: 'Cursor', note: '', href: '/get-started/cursor/' },
	{ name: 'Claude Code', note: '', href: '/get-started/claude-code/' },
	{ name: 'Gemini CLI', note: '', href: '/get-started/gemini/#gemini-cli' },
];
