// Landing-page motion for the "Sticker notebook" direction (T104). CSS does the animating; this
// only adds classes. Without JavaScript, or with reduced motion, every element is simply shown.
const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

function reveals() {
	const items = [...document.querySelectorAll<HTMLElement>('[data-reveal]')].filter(
		(el) => el.getBoundingClientRect().top > window.innerHeight,
	);
	if (!items.length || !('IntersectionObserver' in window)) return;
	document.querySelectorAll<HTMLElement>('.pg[data-reveal]').forEach((el, i) => {
		el.style.setProperty('--d', `${(i % 3) * 0.1}s`);
	});
	const io = new IntersectionObserver(
		(entries) => {
			for (const e of entries) {
				if (!e.isIntersecting) continue;
				e.target.classList.add('in');
				io.unobserve(e.target);
			}
		},
		{ rootMargin: '0px 0px -12% 0px' },
	);
	for (const el of items) {
		el.classList.add('pre');
		io.observe(el);
	}
}

// The demo answer streams in word by word; the full text stays in the DOM for readers and search.
function typing() {
	const screen = document.querySelector<HTMLElement>('[data-chat]');
	if (!screen) return;
	let n = 0;
	for (const p of screen.querySelectorAll<HTMLElement>('[data-type]')) {
		const words = (p.textContent ?? '').split(/(\s+)/);
		p.textContent = '';
		for (const w of words) {
			if (!w.trim()) {
				p.append(w);
				continue;
			}
			const span = document.createElement('span');
			span.className = 'w';
			span.textContent = w;
			span.style.setProperty('--i', String(n++));
			p.append(span);
		}
	}
	screen.style.setProperty('--n', String(n));
	screen.classList.add('streaming');
	window.setTimeout(
		() => {
			const reading = screen.querySelector('[data-reading]');
			if (reading) reading.textContent = 'Read 2 files ✓';
			screen.classList.add('answered');
		},
		1700 + n * 45 + 500,
	);
}

if (!reduce) {
	reveals();
	typing();
}
