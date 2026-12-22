// Shared, made-up demo content for the T104 redesign direction prototypes. Nothing here is real
// student data: the course code DEMO 204 and every file name are invented.
import claudeSlate from '../../assets/vendors/claude-logo-slate.svg';
import claudeIvory from '../../assets/vendors/claude-logo-ivory.svg';
import chatgptBlack from '../../assets/vendors/chatgpt-lockup-black.svg';
import chatgptWhite from '../../assets/vendors/chatgpt-lockup-white.svg';

export const course = { code: 'DEMO 204', name: 'Data Structures', label: 'DEMO 204 · Data Structures (made-up course)' };

export const files = [
	{ name: 'Lecture 7 · Hashing.pdf', meta: 'Scanned PDF · 34 pages', kind: 'PDF' },
	{ name: 'Revision slides.pptx', meta: 'PowerPoint · 52 slides', kind: 'PPT' },
	{ name: 'Lab 5 starter.zip', meta: 'ZIP · 6 files inside', kind: 'ZIP' },
	{ name: 'Sheet 4.docx', meta: 'Word · 3 pages', kind: 'DOC' },
] as const;

export const question = 'Explain open addressing like I’m cramming. Cite the slides.';

export const answer = [
	'Open addressing keeps every key inside the table. On a collision, probe for the next free slot: linear, quadratic or double hashing.',
	'Deleting? Leave a tombstone, or later searches stop too early.',
];

export const sources = ['Lecture 7, p. 12–14', 'Revision slides, slide 31'];

export const announcement = { text: 'Quiz 2 moved to Sunday 10:00', was: 'was Thursday', course: 'DEMO 204' };

export const features = [
	{
		id: 'files',
		title: 'Every file, read for you',
		body: 'Slides, scanned PDFs, Word, Excel, code, and the files inside ZIPs. Answers cite the page or slide.',
		ask: 'Summarise week 7. Every file.',
	},
	{
		id: 'news',
		title: 'Announcements, per course',
		body: 'Each course’s announcements, and exactly what changed since you last looked.',
		ask: 'Did anything change about the quiz?',
	},
	{
		id: 'exam',
		title: 'Exam prep from your lectures',
		body: 'Quizzes, flashcards and summaries from the actual slides, plus past exams students shared.',
		ask: 'Quiz me on lecture 7. Ten questions.',
	},
	{
		id: 'new',
		title: 'Catch up in one question',
		body: 'New files, notifications and announcement changes across all your courses.',
		ask: 'What’s new this week?',
	},
	{
		id: 'private',
		title: 'Read-only. No stored password.',
		body: 'It can’t post, submit or change anything. Disconnect and your data is deleted. Grades only if you allow it.',
		ask: 'Can it submit my lab? No.',
	},
	{
		id: 'phone',
		title: 'Works on your phone',
		body: 'Add it from your phone’s browser at claude.ai or chatgpt.com. It syncs to the apps.',
		ask: 'Set it up on the bus.',
	},
] as const;

export const apps = ['Claude', 'ChatGPT'];

// Official, unmodified vendor marks (Anthropic press kit, openai.com/brand), shown only as
// "works with" signals beside the not-affiliated line. Only their containers animate.
// Heights give both marks a similar optical size; the ChatGPT lockup carries its own clear space.
const mark = (name: string, src: string, w: number, h: number, height: number) => ({
	name,
	src,
	height,
	width: Math.round((w / h) * height),
});
export const vendorLogos = {
	light: [mark('Claude', claudeSlate.src, 9156, 2000, 18), mark('ChatGPT', chatgptBlack.src, 1994, 611, 36)],
	dark: [mark('Claude', claudeIvory.src, 9156, 2000, 18), mark('ChatGPT', chatgptWhite.src, 1994, 611, 36)],
};
export const notAffiliated = 'An independent student project, not affiliated with GIU, Anthropic or OpenAI.';

export const moreApps = ['VS Code', 'Cursor', 'Claude Code'];
