/**
 * Links from other pages to a tool on the tools page (T105), and which tools need grade access.
 *
 * Both come from `src/data/tools.json`, which `scripts/export_tools.py` exports from the server:
 * a link goes to the tool's own anchor (its name, such as `/tools/#read_file`), and the build
 * fails on a name that isn't in the file, so a renamed tool can't leave a dead link.
 */
import data from './data/tools.json';

const tools: ReadonlyMap<string, { needsGradeAccess: boolean }> = new Map(
	data.tools.map((tool) => [tool.name, tool]),
);

function known(name: string) {
	const tool = tools.get(name);
	if (!tool) {
		throw new Error(`Unknown tool "${name}": it isn't in src/data/tools.json.`);
	}
	return tool;
}

export function toolHref(name: string): string {
	known(name);
	return `/tools/#${name}`;
}

/** Whether the tool needs grade access: its `needsGradeAccess` in tools.json. */
export function needsGradeAccess(name: string): boolean {
	return known(name).needsGradeAccess;
}
