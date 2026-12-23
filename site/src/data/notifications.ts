// What GIU Alerts sends on Telegram (T117-T123), for the notifications page (NotifyGrid.astro), its
// Telegram demo (guide/demos.ts) and the landing page. Each example is the bot's own wording
// (src/giu_cms_mcp/notify/messages.py) with made-up courses, so keep them in step when it changes.
import type { IconName } from '../components/guide/icons';

export type Tone = 'postit' | 'sky' | 'pink' | 'apricot';

export interface NotifyKind {
	icon: IconName;
	tone: Tone;
	title: string;
	/** When it's sent, in one plain sentence. */
	when: string;
	/** An example message, as the bot writes it. A line break is a new line in the message. */
	example: string;
	/** How often GIU MCP checks for it. */
	often: string;
	/** Only for students who also connected their grades. */
	grades?: boolean;
}

export interface NotifyGroup {
	id: string;
	title: string;
	intro: string;
	kinds: NotifyKind[];
}

export const MESSAGES = {
	/** The first two paragraphs of the bot's reply to Start (messages.welcome). */
	linked: '✅ GIU Alerts is linked to this Telegram account.\nNotifications are on.',
	content: '📢 New content\n📚 Data Structures (DEMO 201)\n📄 Lecture 7 slides',
	edited:
		'✏️ Announcement changed\n📚 Data Structures (DEMO 201)\n\nThe quiz moved to Thursday, same time and room.\n\nAsk your AI app for the full announcement.',
	attendance:
		'⚠️ Attendance warning: level 2\n📚 Probability (DEMO 230)\n\nAt level 3 the course is dropped. Check with your faculty.',
	seat: '🪑 Exam seat\n📚 Data Structures\n📝 Final\n📅 Sun 10 Jan, 09:00\n📍 Hall B1, seat 42',
	/** With /grades off (the default), grade messages end with the hint line (messages.GRADE_VALUES_HINT). */
	courseGrade:
		'📝 New grade\n📚 Digital Logic (DEMO 214)\n✏️ Quiz 3\n\n💡 Send /grades on to see your grades right here.',
	midterm:
		'📝 Midterm grade is out\n📚 Digital Logic (DEMO 214)\n\n💡 Send /grades on to see your grades right here.',
	transcript: '🎓 Your transcript was updated.',
	locked: '🔒 Your transcript is locked until you finish 2 evaluations',
	stopped:
		'🔒 Your GIU password stopped working (it probably expired). Change it from a university PC, then reconnect GIU MCP in your AI app.',
	expiry:
		'⏳ Your GIU password probably expires in about 7 days (around 21 Jan). Change it from a university PC before then.',
	disconnect:
		"⌛ GIU MCP will disconnect in about 7 days because you haven't used it. Ask your AI app anything about GIU before then to stay connected; Telegram notifications stop too if it disconnects.",
	backOn: '✅ Notifications are back on.',
} as const;

export const NOTIFY_GROUPS: NotifyGroup[] = [
	{
		id: 'courses',
		title: 'Your courses',
		intro: 'For everyone who turns notifications on.',
		kinds: [
			{
				icon: 'slides',
				tone: 'postit',
				title: 'New on a course page',
				when: 'New slides or files, a new announcement, or a new week on CMS.',
				example: MESSAGES.content,
				often: 'Checked every 15 minutes',
			},
			{
				icon: 'edit',
				tone: 'sky',
				title: 'An announcement changed',
				when: 'An announcement you already saw was edited. You get the start of the new text.',
				example: MESSAGES.edited,
				often: 'Checked every 15 minutes',
			},
			{
				icon: 'warning',
				tone: 'pink',
				title: 'Attendance warning',
				when: 'The portal gives you a new attendance warning in a course.',
				example: MESSAGES.attendance,
				often: 'Checked every hour',
			},
			{
				icon: 'seat',
				tone: 'apricot',
				title: 'Exam seat',
				when: 'Your exam seat is out, or it changed (the message says "changed").',
				example: MESSAGES.seat,
				often: 'Checked every hour, and every 15 minutes for 3 days after a new seat',
			},
		],
	},
	{
		id: 'grades',
		title: 'Your grades',
		intro:
			'Only if you also connected your grades. The message says a grade is out. Want to see the grade itself? Send /grades on to the bot: new midterm, quiz and assignment grades then show in the message, hidden until you tap them.',
		kinds: [
			{
				icon: 'grade',
				tone: 'sky',
				title: 'A course grade is out',
				when: 'A new grade (a quiz, an assignment, a project) shows up in a course.',
				example: MESSAGES.courseGrade,
				often: 'Checked every 6 hours',
				grades: true,
			},
			{
				icon: 'grade',
				tone: 'postit',
				title: 'Midterm result',
				when: 'Your midterm grade for a course is out.',
				example: MESSAGES.midterm,
				often: 'Checked every hour',
				grades: true,
			},
			{
				icon: 'transcript',
				tone: 'apricot',
				title: 'Transcript updated',
				when: 'Something on your transcript changed, like final grades at the end of term.',
				example: MESSAGES.transcript,
				often: 'Checked once a day, and every 2 hours for 3 days after a change',
				grades: true,
			},
			{
				icon: 'lock',
				tone: 'pink',
				title: 'Transcript locked',
				when: 'Your transcript is locked until you fill in your course evaluations.',
				example: MESSAGES.locked,
				often: 'Once each time it locks',
				grades: true,
			},
		],
	},
	{
		id: 'account',
		title: 'Your account',
		intro: "So GIU MCP doesn't stop working without you knowing. You can't turn these off one by one.",
		kinds: [
			{
				icon: 'key-off',
				tone: 'pink',
				title: 'Your password stopped working',
				when: 'GIU stopped accepting your password, usually because it expired.',
				example: MESSAGES.stopped,
				often: 'Once, as soon as it happens',
			},
			{
				icon: 'hourglass',
				tone: 'apricot',
				title: 'Password expiring soon',
				when: 'About 7, 3 and 1 days before your GIU password probably expires.',
				example: MESSAGES.expiry,
				often: 'Only after GIU MCP saw you change your password once',
			},
			{
				icon: 'clock',
				tone: 'sky',
				title: 'About to disconnect',
				when: "About 7 days and 1 day before GIU MCP disconnects because you haven't used it.",
				example: MESSAGES.disconnect,
				often: 'Twice at most',
			},
			{
				icon: 'bell',
				tone: 'postit',
				title: 'Back on',
				when: 'After you fix your password or reconnect, with a short summary of what you missed.',
				example: MESSAGES.backOn,
				often: 'Once, when they start again',
			},
		],
	},
];
