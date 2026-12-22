// Each guide's app mark, shown as a sticker next to the page title (PageTitle.astro) and on the
// app cards of Get started (AppCard.astro). The vendor files are the official, unmodified marks
// from each vendor's brand page, as on the landing page (landing/apps.ts); they sit on a light
// sticker in both themes, so their own colours stay legible in Dark. VS Code is the "stable" icon
// from code.visualstudio.com/brand, which allows it in tutorials, alone and unaltered. Claude Code
// is Anthropic's, so it shows the Claude mark.
import { mark, type Mark } from '../landing/apps';
import claudeSlate from '../../assets/vendors/claude-logo-slate.svg';
import chatgptBlack from '../../assets/vendors/chatgpt-lockup-black.svg';
import geminiLogo from '../../assets/vendors/gemini-logo.png';
import cursorLockup from '../../assets/vendors/cursor-lockup-light.svg';
import vscodeIcon from '../../assets/vendors/vscode-icon.svg';

export type GuideApp = 'claude' | 'chatgpt' | 'gemini' | 'vscode' | 'cursor' | 'claude-code';

const claude = await mark('Claude', claudeSlate, 18);

export const appMarks: Record<GuideApp, Mark> = {
	claude,
	chatgpt: await mark('ChatGPT', chatgptBlack, 36, true),
	gemini: await mark('Gemini', geminiLogo, 21),
	vscode: await mark('VS Code', vscodeIcon, 24),
	cursor: await mark('Cursor', cursorLockup, 22),
	'claude-code': { ...claude, name: 'Claude Code' },
};
