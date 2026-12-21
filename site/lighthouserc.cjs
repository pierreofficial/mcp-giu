// Lighthouse CI (D17 "Design and motion"): every built page on Lighthouse's default mobile
// profile, served from dist/ by LHCI's own static server, held to the same budgets.
// scripts/check-third-party.mjs then reads every page's network requests. Reports stay on
// disk (.lighthouseci/), never uploaded to a public server.
const { readdirSync } = require('node:fs');
const { join, relative, sep } = require('node:path');

const dist = join(__dirname, 'dist');

function pages(dir) {
	return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
		const path = join(dir, entry.name);
		if (entry.isDirectory()) return entry.name === 'pagefind' ? [] : pages(path);
		if (!entry.name.endsWith('.html')) return [];
		const url = '/' + relative(dist, path).split(sep).join('/');
		return [url.replace(/index\.html$/, '')];
	});
}

const budgets = {
	'categories:performance': ['error', { minScore: 0.9 }],
	'categories:accessibility': ['error', { minScore: 0.9 }],
	'categories:best-practices': ['error', { minScore: 0.9 }],
	'largest-contentful-paint': ['error', { maxNumericValue: 2500 }],
	'cumulative-layout-shift': ['error', { maxNumericValue: 0.1 }],
};

module.exports = {
	ci: {
		collect: {
			staticDistDir: './dist',
			url: pages(dist).map((path) => `http://localhost${path}`),
			numberOfRuns: 1,
			settings: {
				chromeFlags: '--no-sandbox --headless=new',
			},
		},
		assert: {
			assertions: budgets,
		},
		upload: {
			target: 'filesystem',
			outputDir: './.lighthouseci/reports',
		},
	},
};
