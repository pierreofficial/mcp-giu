/**
 * Links from other pages to a tool on the tools page (T105).
 *
 * Once `src/data/tools.json` exists, a link goes to the tool's own anchor (its name, such as
 * `/tools/#read_file`), and the build fails on a name that isn't in the file, so a renamed tool
 * can't leave a dead link. Until then, links go to the tools page itself.
 */

/** The tools that need grade access: the ones that call `grade_access_on` in the server. */
export const GRADE_TOOLS: ReadonlySet<string> = new Set([
	'get_course_grades',
	'get_midterm_results',
	'get_previous_semester_grades',
	'get_transcript',
]);

const exported = Object.values(
	import.meta.glob<unknown>('./data/tools.json', { eager: true, import: 'default' }),
)[0];

function toolNames(data: unknown): Set<string> {
	const list = Array.isArray(data)
		? data
		: data && typeof data === 'object' && Array.isArray((data as { tools?: unknown }).tools)
			? (data as { tools: unknown[] }).tools
			: [];
	return new Set(
		list
			.map((tool) => (tool && typeof tool === 'object' ? (tool as { name?: unknown }).name : undefined))
			.filter((name): name is string => typeof name === 'string'),
	);
}

const knownTools = toolNames(exported);

export function toolHref(name: string): string {
	if (knownTools.size === 0) return '/tools/';
	if (!knownTools.has(name)) {
		throw new Error(`Unknown tool "${name}": it isn't in src/data/tools.json.`);
	}
	return `/tools/#${name}`;
}
