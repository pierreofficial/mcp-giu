// Fails when any page of the built site requests a host other than its own (D17 decision
// 3.5, design-system "Website": no CDN, no tracker, no third-party request). Reads the
// network requests Lighthouse CI recorded for every page (npm run lighthouse first).
import { readdir, readFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';

const dir = fileURLToPath(new URL('../.lighthouseci/', import.meta.url));
const reports = (await readdir(dir)).filter((name) => /^lhr-.*\.json$/.test(name));
if (!reports.length) {
	console.error('No Lighthouse reports in .lighthouseci/: run `npm run lighthouse` first.');
	process.exit(1);
}

const local = new Set(['localhost', '127.0.0.1', '[::1]']);
const thirdParty = [];
let requests = 0;

for (const name of reports) {
	const lhr = JSON.parse(await readFile(`${dir}${name}`, 'utf8'));
	const items = lhr.audits?.['network-requests']?.details?.items;
	if (!items) {
		console.error(`${name}: no network-requests audit for ${lhr.finalDisplayedUrl}`);
		process.exit(1);
	}
	for (const { url } of items) {
		requests++;
		const { protocol, hostname } = new URL(url);
		if (protocol === 'data:' || protocol === 'blob:') continue;
		if (!local.has(hostname)) thirdParty.push(`${lhr.finalDisplayedUrl} requests ${url}`);
	}
}

if (thirdParty.length) {
	console.error('Third-party requests (every asset must be self-hosted):');
	for (const line of thirdParty) console.error(`  ${line}`);
	process.exit(1);
}
console.log(`Third-party check: ${requests} requests in ${reports.length} Lighthouse runs, all to the site itself.`);
