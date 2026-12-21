/*
 * The demo's choreography (T104 step 4). The question lands, the tool calls run one by one with
 * their page counters, the pages flow to the AI, then the answer streams in. It plays once, when
 * the demo scrolls into view. GSAP loads only when motion is allowed; with reduced motion the
 * page keeps the final frame that is already in the HTML.
 */
const root = document.documentElement;
const demo = document.querySelector<HTMLElement>('[data-demo-root]');
const release = () => root.classList.remove('demo-pending');

if (!demo || matchMedia('(prefers-reduced-motion: reduce)').matches) {
	release();
} else {
	play(demo).catch(release);
}

/** Wraps each word of the answer in a span, so it can stream in; code stays one unit. */
function streamUnits(block: HTMLElement): HTMLElement[] {
	const units: HTMLElement[] = [];
	const walk = (node: Node) => {
		for (const child of [...node.childNodes]) {
			if (child instanceof HTMLElement && child.tagName === 'CODE') {
				units.push(child);
			} else if (child.nodeType === Node.TEXT_NODE) {
				const fragment = document.createDocumentFragment();
				for (const part of (child.textContent ?? '').split(/(\s+)/)) {
					if (!part) continue;
					if (/^\s+$/.test(part)) {
						fragment.append(part);
					} else {
						const word = document.createElement('span');
						word.textContent = part;
						units.push(word);
						fragment.append(word);
					}
				}
				child.replaceWith(fragment);
			} else {
				walk(child);
			}
		}
	};
	walk(block);
	return units;
}

/** Wraps each character of the question in a span, inside an unbreakable span per word. */
function typeUnits(block: HTMLElement): HTMLElement[] {
	const chars: HTMLElement[] = [];
	const text = block.textContent?.trim() ?? '';
	block.textContent = '';
	text.split(/(\s+)/).forEach((part) => {
		if (!part) return;
		if (/^\s+$/.test(part)) {
			block.append(' ');
			return;
		}
		const word = document.createElement('span');
		word.className = 'word';
		for (const char of part) {
			const span = document.createElement('span');
			span.textContent = char;
			chars.push(span);
			word.append(span);
		}
		block.append(word);
	});
	return chars;
}

/** The distance from a file card to the call that reads it, for the fly-in. */
function offsetTo(card: HTMLElement, call: HTMLElement) {
	const from = card.getBoundingClientRect();
	const target = (call.querySelector('.call-target') ?? call).getBoundingClientRect();
	return {
		x: target.left + 24 - (from.left + from.width / 2),
		y: target.top + target.height / 2 - (from.top + from.height / 2),
	};
}

async function play(demo: HTMLElement) {
	const [{ gsap }, { ScrollTrigger }] = await Promise.all([import('gsap'), import('gsap/ScrollTrigger')]);
	gsap.registerPlugin(ScrollTrigger);

	const ask = demo.querySelector<HTMLElement>('.ask')!;
	const askChars = typeUnits(ask.querySelector('p')!);
	const files = [...demo.querySelectorAll<HTMLElement>('[data-demo-file]')];
	const calls = [...demo.querySelectorAll<HTMLElement>('[data-demo-call]')];
	const flow = demo.querySelector<HTMLElement>('[data-demo-flow]')!;
	const pulse = demo.querySelector<HTMLElement>('[data-demo-pulse]')!;
	const blocks = [...demo.querySelectorAll<HTMLElement>('[data-demo-block]')].map((block) => ({
		block,
		units: streamUnits(block),
	}));

	// The starting state, set before the page shows the demo (no flash of the final frame).
	gsap.set([ask, ...calls, flow], { autoAlpha: 0, y: 8 });
	gsap.set(askChars, { opacity: 0 });
	gsap.set(demo.querySelectorAll('.check'), { autoAlpha: 0, scale: 0.6 });
	gsap.set(demo.querySelectorAll('[data-demo-meter]'), { scaleX: 0 });
	gsap.set(
		blocks.map(({ block }) => block),
		{ autoAlpha: 0 },
	);
	gsap.set(
		blocks.flatMap(({ units }) => units),
		{ opacity: 0 },
	);
	release();

	const tl = gsap.timeline({ paused: true, defaults: { duration: 0.4, ease: 'expo.out' } });
	tl.to(ask, { autoAlpha: 1, y: 0, duration: 0.5 });
	tl.to(askChars, { opacity: 1, duration: 0.01, stagger: 0.018, ease: 'none' }, '<0.1');

	calls.forEach((call, index) => {
		const check = call.querySelector('.check');
		const meter = call.querySelector<HTMLElement>('[data-demo-meter]');
		const count = call.querySelector<HTMLElement>('[data-demo-count]');
		const run = count ? 0.6 : 0.3;
		const file = files[index];
		if (file) {
			tl.to(
				file,
				{
					x: () => offsetTo(file, call).x,
					y: () => offsetTo(file, call).y,
					scale: 0.35,
					autoAlpha: 0,
					duration: 0.55,
					ease: 'power3.in',
				},
				index === 0 ? '+=0.1' : '+=0.05',
			);
		}
		tl.to(call, { autoAlpha: 1, y: 0, duration: 0.35 }, file ? '-=0.12' : index === 0 ? '+=0.15' : '+=0.05');
		if (meter) {
			tl.to(meter, { scaleX: Number(meter.dataset.demoMeter), duration: run, ease: 'power2.inOut' }, '<0.05');
		}
		if (count) {
			const last = Number(count.textContent);
			const value = { n: 1 };
			count.textContent = '1';
			tl.to(
				value,
				{
					n: last,
					duration: run,
					ease: 'power2.inOut',
					onUpdate: () => {
						count.textContent = String(Math.round(value.n));
					},
				},
				'<',
			);
		} else {
			tl.to({}, { duration: run }, '<');
		}
		tl.to(check, { autoAlpha: 1, scale: 1, duration: 0.3, ease: 'back.out(2)' });
	});

	// The pages flow to the AI: one pass of light along the line.
	tl.to(flow, { autoAlpha: 1, y: 0 }, '-=0.1');
	tl.fromTo(pulse, { xPercent: -100, opacity: 1 }, { xPercent: 460, duration: 0.8, ease: 'power1.inOut' }, '<');
	tl.set(pulse, { opacity: 0 });

	// The answer streams in, block by block, word by word.
	let at = '-=0.35';
	for (const { block, units } of blocks) {
		tl.set(block, { autoAlpha: 1 }, at);
		tl.to(units, { opacity: 1, duration: 0.25, ease: 'power1.out', stagger: 0.012 }, '<');
		at = '-=0.1';
	}
	// The files settle back on the desk, ready for the next question.
	tl.set(files, { x: 0, y: 24, scale: 0.92 });
	tl.to(files, { autoAlpha: 1, y: 0, scale: 1, duration: 0.7, ease: 'back.out(1.6)', stagger: 0.12 }, '+=0.2');
	ScrollTrigger.create({ trigger: demo, start: 'top 75%', once: true, onEnter: () => tl.play() });

	// A little depth on a desktop: the files and the panel drift apart as the pointer moves.
	const desk = demo.querySelector<HTMLElement>('[data-demo-desk]');
	const panel = demo.querySelector<HTMLElement>('[data-demo-panel]');
	const hero = demo.closest('section');
	if (desk && panel && hero && matchMedia('(pointer: fine) and (min-width: 64rem)').matches) {
		const deskX = gsap.quickTo(desk, 'x', { duration: 0.9, ease: 'power3.out' });
		const deskY = gsap.quickTo(desk, 'y', { duration: 0.9, ease: 'power3.out' });
		const panelX = gsap.quickTo(panel, 'x', { duration: 1.2, ease: 'power3.out' });
		const panelY = gsap.quickTo(panel, 'y', { duration: 1.2, ease: 'power3.out' });
		hero.addEventListener('pointermove', (event) => {
			const box = hero.getBoundingClientRect();
			const dx = (event.clientX - box.left) / box.width - 0.5;
			const dy = (event.clientY - box.top) / box.height - 0.5;
			deskX(dx * 18);
			deskY(dy * 14);
			panelX(dx * -6);
			panelY(dy * -5);
		});
	}
}
