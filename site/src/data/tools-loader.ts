// Loads src/data/tools.json, which scripts/export_tools.py exports from the MCP server, into the
// `tools` content collection, with each tool's description rendered as Markdown for /tools/.
import { readFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import type { Loader } from 'astro/loaders';
import { z } from 'astro/zod';

const TOOLS_JSON = 'src/data/tools.json';

const propertySchema = z.looseObject({
	type: z.string().optional(),
	anyOf: z.array(z.looseObject({ type: z.string().optional() })).optional(),
	default: z.unknown().optional(),
});

export type ToolProperty = z.infer<typeof propertySchema>;

export const toolSchema = z.object({
	name: z.string(),
	title: z.string().nullable(),
	description: z.string(),
	inputSchema: z.looseObject({
		properties: z.record(z.string(), propertySchema).default({}),
		required: z.array(z.string()).default([]),
	}),
	annotations: z.looseObject({
		readOnlyHint: z.boolean().nullable().optional(),
		destructiveHint: z.boolean().nullable().optional(),
		idempotentHint: z.boolean().nullable().optional(),
		openWorldHint: z.boolean().nullable().optional(),
	}),
	needsGradeAccess: z.boolean(),
});

export type ToolData = z.infer<typeof toolSchema>;

/**
 * Remove the docstring indentation, like Python's inspect.cleandoc: the first line is trimmed,
 * the common indentation of the other lines is removed, and blank edges are dropped. Without it
 * the indented lines would render as a code block.
 */
export function cleandoc(text: string): string {
	const lines = text.replace(/\r\n?/g, '\n').split('\n');
	const rest = lines.slice(1).filter((line) => line.trim() !== '');
	const indent = Math.min(...rest.map((line) => line.length - line.trimStart().length));
	const cleaned = [
		lines[0].trim(),
		...lines.slice(1).map((line) => (Number.isFinite(indent) ? line.slice(indent) : line).trimEnd()),
	];
	return cleaned.join('\n').trim();
}

export function toolsLoader(): Loader {
	return {
		name: 'giu-mcp-tools',
		schema: toolSchema,
		load: async ({ config, store, parseData, renderMarkdown, generateDigest, watcher }) => {
			const path = fileURLToPath(new URL(TOOLS_JSON, config.root));
			const sync = async () => {
				const { tools } = JSON.parse(await readFile(path, 'utf8')) as {
					tools: Record<string, unknown>[];
				};
				store.clear();
				for (const raw of tools) {
					const data = await parseData({ id: String(raw.name), data: raw });
					const body = cleandoc(String(raw.description));
					store.set({
						id: String(raw.name),
						data,
						body,
						rendered: await renderMarkdown(body),
						digest: generateDigest(raw),
					});
				}
			};
			await sync();
			watcher?.add(path);
			watcher?.on('change', async (changed) => {
				if (changed === path) await sync();
			});
		},
	};
}
