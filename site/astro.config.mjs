// @ts-check
import { defineConfig } from 'astro/config';
import starlight from '@astrojs/starlight';

// The website's domain (T108); the free Static Web Apps address redirects to it.
const SITE_URL = 'https://giu.unimcp.online';

// The card a link preview shows (WhatsApp, Telegram, X…), on every page. The landing page sets the
// same tags in its own head (pages/index.astro).
const SOCIAL_IMAGE = `${SITE_URL}/og.png`;
const SOCIAL_IMAGE_ALT = 'GIU MCP: Stop downloading PDFs. Ask your AI about your actual GIU courses.';

// https://astro.build/config
export default defineConfig({
	site: SITE_URL,
	trailingSlash: 'ignore',
	build: {
		// External files only, so the Content Security Policy needs no inline styles.
		inlineStylesheets: 'never',
	},
	vite: {
		build: {
			// Never inline our own assets as data: URLs, so font-src stays 'self'. img-src also allows
			// data: only because Starlight and Pagefind ship their icons as data: SVGs in CSS.
			assetsInlineLimit: 0,
		},
	},
	integrations: [
		starlight({
			title: 'GIU MCP',
			description:
				'Connect your AI assistant to the GIU CMS: read your courses, files and grades. An independent student project.',
			logo: {
				light: './src/assets/brand/umcp-x-giu-horizontal-light.svg',
				dark: './src/assets/brand/umcp-x-giu-horizontal-on-dark.svg',
				alt: 'University MCP × GIU',
				replacesTitle: true,
			},
			favicon: '/favicon.svg',
			head: [
				{ tag: 'link', attrs: { rel: 'icon', href: '/favicon.ico', sizes: '48x48' } },
				{ tag: 'link', attrs: { rel: 'apple-touch-icon', href: '/apple-touch-icon.png' } },
				{ tag: 'link', attrs: { rel: 'manifest', href: '/site.webmanifest' } },
				{ tag: 'meta', attrs: { name: 'theme-color', content: '#FBFBF8' } },
				{ tag: 'meta', attrs: { property: 'og:image', content: SOCIAL_IMAGE } },
				{ tag: 'meta', attrs: { property: 'og:image:width', content: '1200' } },
				{ tag: 'meta', attrs: { property: 'og:image:height', content: '630' } },
				{ tag: 'meta', attrs: { property: 'og:image:alt', content: SOCIAL_IMAGE_ALT } },
				{ tag: 'meta', attrs: { name: 'twitter:image', content: SOCIAL_IMAGE } },
				{ tag: 'meta', attrs: { name: 'twitter:image:alt', content: SOCIAL_IMAGE_ALT } },
			],
			customCss: [
				// Bricolage Grotesque, the brand face (brand guidelines, section 5).
				'@fontsource-variable/bricolage-grotesque/wght.css',
				'./src/styles/tokens.css',
				'./src/styles/starlight.css',
			],
			components: {
				Footer: './src/components/Footer.astro',
				// Preloads the brand font so the page text paints with the first frame.
				Head: './src/components/Head.astro',
				PageTitle: './src/components/PageTitle.astro',
				SocialIcons: './src/components/SocialIcons.astro',
				// Light Paper by default; Dark only when the reader picks it (design-system.md).
				ThemeProvider: './src/components/ThemeProvider.astro',
				ThemeSelect: './src/components/ThemeSelect.astro',
			},
			social: [
				{ icon: 'github', label: 'GitHub', href: 'https://github.com/pierreofficial/mcp-giu' },
			],
			sidebar: [
				{
					label: 'Get started',
					items: [
						{ label: 'Overview', link: '/get-started/' },
						{ label: 'Claude', link: '/get-started/claude/' },
						{ label: 'ChatGPT', link: '/get-started/chatgpt/' },
						{ label: 'Gemini', link: '/get-started/gemini/' },
						{ label: 'VS Code', link: '/get-started/vscode/' },
						{ label: 'Cursor', link: '/get-started/cursor/' },
						{ label: 'Claude Code', link: '/get-started/claude-code/' },
						{ label: 'Signing in', link: '/get-started/sign-in/' },
						{ label: 'Disconnect', link: '/get-started/disconnect/' },
					],
				},
				{ label: 'Example prompts', link: '/prompts/' },
				{ label: 'Tools', link: '/tools/' },
					{ label: 'Telegram notifications', link: '/notifications/' },
				{ label: 'FAQ', link: '/faq/' },
				{
					label: 'Legal',
					items: [
						{ label: 'Privacy', link: '/privacy/' },
						{ label: 'Terms of use', link: '/terms/' },
					],
				},
			],
		}),
	],
});
