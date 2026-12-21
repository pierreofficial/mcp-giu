// Adds the hashes of the built site's inline scripts and style attributes to the Content
// Security Policy in dist/staticwebapp.config.json, so the policy stays 'self'-only with no
// 'unsafe-inline' (D17 decision 1.3). Starlight inlines a few small scripts (the theme, to
// avoid a flash of the wrong theme) and sets icon sizes in style attributes. Runs after
// `astro build` (npm run build).
import { createHash } from 'node:crypto';
import { readdir, readFile, writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

const dist = new URL('../dist/', import.meta.url);
const configPath = new URL('staticwebapp.config.json', dist);

async function* htmlFiles(dir) {
	for (const entry of await readdir(dir, { withFileTypes: true })) {
		const path = join(dir, entry.name);
		if (entry.isDirectory()) yield* htmlFiles(path);
		else if (entry.name.endsWith('.html')) yield path;
	}
}

const decode = (value) =>
	value
		.replaceAll('&quot;', '"')
		.replaceAll('&#39;', "'")
		.replaceAll('&lt;', '<')
		.replaceAll('&gt;', '>')
		.replaceAll('&amp;', '&');

const hash = (text) => `'sha256-${createHash('sha256').update(text, 'utf8').digest('base64')}'`;

const scripts = new Set();
const styles = new Set();
const styleAttributes = new Set();
const problems = [];

for await (const file of htmlFiles(fileURLToPath(dist))) {
	const html = await readFile(file, 'utf8');
	for (const [, attrs, body] of html.matchAll(/<script\b([^>]*)>([\s\S]*?)<\/script>/g)) {
		if (/\bsrc=/.test(attrs) || /type="application\/(ld\+)?json"/.test(attrs)) continue;
		scripts.add(hash(body));
	}
	for (const [, body] of html.matchAll(/<style\b[^>]*>([\s\S]*?)<\/style>/g)) styles.add(hash(body));
	for (const [, value] of html.matchAll(/\sstyle="([^"]*)"/g)) styleAttributes.add(hash(decode(value)));
	for (const [match] of html.matchAll(/\son[a-z]+="[^"]*"|javascript:/gi)) problems.push(`${file}: ${match}`);
}

if (problems.length) {
	console.error('Inline event handlers or javascript: URLs, which the CSP must not allow:');
	for (const problem of problems) console.error(`  ${problem}`);
	process.exit(1);
}

const config = JSON.parse(await readFile(configPath, 'utf8'));
const csp = config.globalHeaders['Content-Security-Policy'];
const directives = csp.split(';').map((d) => d.trim());
const extend = (name, sources) => {
	const index = directives.findIndex((d) => d.split(/\s+/)[0] === name);
	if (index === -1) throw new Error(`The CSP has no ${name} directive`);
	if (sources.length) directives[index] = [directives[index], ...sources].join(' ');
};
extend('script-src', [...scripts].sort());
extend('style-src', [...(styleAttributes.size ? ["'unsafe-hashes'"] : []), ...[...styles, ...styleAttributes].sort()]);
config.globalHeaders['Content-Security-Policy'] = directives.join('; ');

await writeFile(configPath, `${JSON.stringify(config, null, 2)}\n`);
console.log(
	`CSP: ${scripts.size} inline script, ${styles.size} style element and ${styleAttributes.size} style attribute hashes added to dist/staticwebapp.config.json`,
);
