// How the tools reference (/tools/) groups the tools in tools.json, by what they read. The
// grouping lives here, in the site; groupTools fails the build when a tool has no group, so a
// new tool must be placed before the site builds (T105).

import { NOTIFICATIONS_LIVE } from '../config';

export interface ToolGroup {
	/** The group's anchor on /tools/. */
	id: string;
	title: string;
	summary: string;
	/** Tool names, in the order the page lists them. */
	tools: string[];
	/** The group of the tools that read grades: each of its tools must need grade access. */
	grades?: boolean;
	/** Shown as "coming soon": the tools exist but students can't use them yet. */
	comingSoon?: boolean;
}

export const TOOL_GROUPS: ToolGroup[] = [
	{
		id: 'courses-and-announcements',
		title: 'Courses and announcements',
		summary:
			'Your CMS courses, their weeks and items, their announcements and your notifications.',
		tools: [
			'overview',
			'list_courses',
			'get_course',
			'get_announcements',
			'get_notifications',
			'get_notification',
		],
	},
	{
		id: 'files',
		title: 'Files',
		summary: 'Course files: what is in them, their text, and single pages as images.',
		tools: ['outline', 'read_file', 'view_page'],
	},
	{
		id: 'search-and-sync',
		title: 'Search and sync',
		summary:
			'Search what the server has fetched from your courses, fetch every course ahead of time, and search the student archive.',
		tools: ['search', 'sync', 'search_archive'],
	},
	{
		id: 'group-chat',
		title: 'Group chat',
		summary: "A course's group chat on the CMS. Read-only: it never posts.",
		tools: ['get_group_chat'],
	},
	{
		id: 'schedule-and-attendance',
		title: 'Schedule and attendance',
		summary: 'Your timetable, attendance and exam seats, from the student portal.',
		tools: ['get_my_schedule', 'get_attendance_warnings', 'get_attendance_detail', 'get_exam_seats'],
	},
	{
		id: 'grades',
		title: 'Grades',
		summary:
			'Your grades, from the student portal. These tools read grades only if you turned grade access on when you connected.',
		tools: ['get_midterm_results', 'get_course_grades', 'get_transcript', 'get_previous_semester_grades'],
		grades: true,
	},
	{
		id: 'service-status',
		title: 'Service status',
		summary: 'Whether seasonal portal services are open, and the evaluations you still have to do.',
		tools: ['get_portal_service_status', 'get_pending_evaluations'],
	},
	{
		id: 'telegram-notifications',
		title: 'Telegram notifications',
		summary:
			'Turn on short Telegram messages from GIU Alerts when something new appears, and choose what they are about. These tools change only your GIU MCP notification settings, never anything in your CMS or portal account.',
		tools: ['telegram_link', 'get_notification_settings', 'set_notification_settings'],
		comingSoon: !NOTIFICATIONS_LIVE,
	},
];

interface GroupableTool {
	name: string;
	needsGradeAccess: boolean;
}

/**
 * Put each tool in its group, in the group's order. Throws, failing the build, when a tool has
 * no group, a group names an unknown tool or a tool twice, or the grades group disagrees with
 * the tools' needsGradeAccess.
 */
export function groupTools<T extends GroupableTool>(
	tools: T[],
	groups: ToolGroup[] = TOOL_GROUPS,
): { group: ToolGroup; tools: T[] }[] {
	const byName = new Map(tools.map((tool) => [tool.name, tool]));
	const grouped = new Set<string>();
	const problems: string[] = [];

	const result = groups.map((group) => {
		const members: T[] = [];
		for (const name of group.tools) {
			const tool = byName.get(name);
			if (!tool) {
				problems.push(`group "${group.id}" lists "${name}", which is not in tools.json`);
				continue;
			}
			if (grouped.has(name)) problems.push(`"${name}" is in more than one group`);
			grouped.add(name);
			if (tool.needsGradeAccess !== Boolean(group.grades)) {
				problems.push(
					tool.needsGradeAccess
						? `"${name}" needs grade access but is not in the grades group`
						: `"${name}" is in the grades group but does not need grade access`,
				);
			}
			members.push(tool);
		}
		return { group, tools: members };
	});

	for (const tool of tools) {
		if (!grouped.has(tool.name)) {
			problems.push(`"${tool.name}" has no group: add it to a group in src/data/tool-groups.ts`);
		}
	}
	if (problems.length > 0) {
		throw new Error(`The tools reference can't be built:\n- ${problems.join('\n- ')}`);
	}
	return result;
}
