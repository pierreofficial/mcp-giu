// Checks every internal link in the built site (dist/): each href and src must resolve to a
// built file, and each #fragment to an id on the target page. External links are not
// fetched: the site links to few hosts, and a flaky third party must not fail a deploy.
import { readdir, readFile, stat } from 'node:fs/promises';
import { join, relative, sep } from 'node:path';
import { fileURLToPath } from 'node:url';

const dist = fileURLToPath(new URL('../dist/', import.meta.url));

async function* htmlFiles(dir) {
	for (const entry of await readdir(dir, { withFileTypes: true })) {
		const path = join(dir, entry.name);
		if (entry.isDirectory()) yield* htmlFiles(path);
		else if (entry.name.endsWith('.html')) yield path;
	}
}

const pages = new Map();
for await (const file of htmlFiles(dist)) {
	const html = await readFile(file, 'utf8');
	const ids = new Set([...html.matchAll(/\sid="([^"]+)"/g)].map((m) => m[1]));
	const url = '/' + relative(dist, file).split(sep).join('/');
	pages.set(url, { html, ids });
}

const exists = async (path) => {
	try {
		return (await stat(join(dist, ...path.split('/')))).isFile();
	} catch {
		return false;
	}
};

// The built file a site path is served from, or undefined. Mirrors Static Web Apps with
// "trailingSlash": "auto": /a/ and /a serve a/index.html or a.html.
async function resolve(path) {
	const bare = path.replace(/\/+$/, '');
	const candidates = path.endsWith('/')
		? [`${path}index.html`, `${bare}.html`]
		: [path, `${path}/index.html`, `${path}.html`];
	for (const candidate of candidates) if (await exists(candidate)) return candidate;
	return undefined;
}

const site = 'https://lemon-glacier-0495f190f.4.azurestaticapps.net';
const broken = [];
let checked = 0;

// Addresses the MCP server's own pages link to (D17 decision 3.4); they must keep working.
const linkedFromServer = ['/privacy/#password'];
const linkSources = [...pages].map(([url, { html }]) => [url, html]);
linkSources.push(['(MCP server)', linkedFromServer.map((link) => ` href="${link}"`).join('')]);

for (const [pageUrl, html] of linkSources) {
	for (const [, attr, raw] of html.matchAll(/\s(href|src)="([^"]*)"/g)) {
		const value = raw.replaceAll('&amp;', '&');
		if (/^(mailto:|tel:|data:)/.test(value)) continue;
		let target;
		try {
			target = new URL(value, site + (pageUrl.startsWith('/') ? pageUrl : '/'));
		} catch {
			broken.push(`${pageUrl}: unparsable ${attr} "${value}"`);
			continue;
		}
		if (target.origin !== site) continue;
		checked++;
		const path = decodeURIComponent(target.pathname);
		const file = await resolve(path);
		if (!file) {
			broken.push(`${pageUrl}: ${attr} "${value}" has no built file`);
			continue;
		}
		const fragment = decodeURIComponent(target.hash.slice(1));
		if (fragment && file.endsWith('.html') && !pages.get(file)?.ids.has(fragment)) {
			broken.push(`${pageUrl}: ${attr} "${value}" has no element with id "${fragment}"`);
		}
	}
}

if (broken.length) {
	console.error(`${broken.length} broken internal link(s):`);
	for (const line of broken) console.error(`  ${line}`);
	process.exit(1);
}
console.log(`Links: ${checked} internal links on ${pages.size} pages, all resolve.`);
