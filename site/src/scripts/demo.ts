// Plays the app illustrations of the get-started guides (components/guide/AppDemo.astro): one
// screen after another, each with its typing and tap, then the chat with its streamed answer.
// It plays only while on screen and the tab is visible, loops, and has a Pause button (WCAG
// 2.2.2). With reduced motion it doesn't start by itself: the last screen stays, and Play steps
// through the screens without movement. Without this script the last screen shows.

const reduced = window.matchMedia('(prefers-reduced-motion: reduce)');
const CHAR_MS = 55;
const MAX_TYPE_MS = 1600;
const PASTE_MS = 700;
const HOLD_MS = 1300;
const LAST_HOLD_MS = 2800;
// The question is sent (the send button pressed) just after it's typed, then it appears.
const SEND_MS = 650;
// A bot's message (the Telegram demo) lands after its "typing" dots (AppDemo's CSS: 1.3s, then a
// 0.45s pop), and is held for its reading time.
const BUBBLE_MS = 1750;
const READ_CHAR_MS = 28;
const MAX_READ_MS = 4500;

function splitChars(el: HTMLElement): number {
	// One span per character, so each appears whole and in reading order (see AppDemo's CSS).
	const chars = Array.from(el.textContent ?? '');
	el.textContent = '';
	chars.forEach((char, i) => {
		const span = document.createElement('span');
		span.className = i === chars.length - 1 ? 'c end' : 'c';
		span.style.setProperty('--c', String(i));
		span.textContent = char;
		el.append(span);
	});
	return Math.max(1, chars.length);
}

function typeTimes(root: Element): number {
	// Fields are typed (or pasted) one after another, once the screen has come in; returns when
	// the last one is done.
	let at = 450;
	for (const el of root.querySelectorAll<HTMLElement>('.typed, .pasted')) {
		el.style.setProperty('--at', `${at}ms`);
		if (el.classList.contains('pasted')) {
			at += PASTE_MS;
			continue;
		}
		const chars = splitChars(el);
		const step = Math.round(Math.min(CHAR_MS, MAX_TYPE_MS / chars));
		el.style.setProperty('--step', `${step}ms`);
		at += chars * step + 250;
	}
	return at;
}

function wrapWords(blocks: Iterable<HTMLElement>): number {
	let i = 0;
	for (const block of blocks) {
		const words = (block.textContent ?? '').split(/\s+/).filter(Boolean);
		block.textContent = '';
		block.style.setProperty('--first', String(i));
		words.forEach((word, n) => {
			const span = document.createElement('span');
			span.className = 'w';
			span.style.setProperty('--i', String(i++));
			span.textContent = word;
			block.append(span, n < words.length - 1 ? ' ' : '');
		});
	}
	return i;
}

function setup(demo: HTMLElement) {
	const frames = [...demo.querySelectorAll<HTMLElement>('[data-frame]')];
	const chat = demo.hasAttribute('data-chat');
	const says: string[] = JSON.parse(demo.dataset.says ?? '[]');
	const sayEl = demo.querySelector<HTMLElement>('[data-say]');
	const countEl = demo.querySelector<HTMLElement>('[data-count]');
	const toggle = demo.querySelector<HTMLButtonElement>('[data-toggle]');
	const toggleText = demo.querySelector<HTMLElement>('[data-toggle-text]');
	const steps = says.length;
	if (!steps || !toggle || !toggleText) return;

	const typed = chat ? [typeTimes(demo.querySelector('.composer') ?? demo)] : frames.map(typeTimes);
	const words = chat ? wrapWords(demo.querySelectorAll<HTMLElement>('[data-stream]')) : 0;
	if (chat) demo.querySelector<HTMLElement>('.composer')?.style.setProperty('--send-at', `${typed[0] - 50}ms`);

	let step = steps - 1;
	let timer = 0;
	let tapTimer = 0;
	let visible = false;
	let paused = reduced.matches;

	const duration = (i: number): number => {
		const hold = i === steps - 1 ? LAST_HOLD_MS : HOLD_MS;
		if (chat) return i === 0 ? typed[0] + SEND_MS : [0, 1900, words * 45 + 900][i] + hold;
		const kind = frames[i].classList;
		// A bot's message: "typing" first, then it lands; it stays long enough to be read.
		const message = frames[i].querySelector('.bub.new')?.textContent?.length;
		if (message) return BUBBLE_MS + Math.min(MAX_READ_MS, message * READ_CHAR_MS) + hold;
		return typed[i] + (kind.contains('k-note') ? 1100 : 900) + hold;
	};

	const show = (i: number) => {
		step = i;
		demo.dataset.step = String(i);
		if (sayEl) sayEl.textContent = says[i];
		if (countEl) countEl.textContent = `Step ${i + 1} of ${steps}`;
		frames.forEach((frame, n) => {
			frame.classList.toggle('on', n === i);
			frame.classList.remove('tapped');
		});
		window.clearTimeout(tapTimer);
		if (!chat && frames[i].querySelector('.tap')) {
			tapTimer = window.setTimeout(() => frames[i].classList.add('tapped'), typed[i] + 350);
		}
	};

	const stop = () => {
		window.clearTimeout(timer);
		window.clearTimeout(tapTimer);
		demo.classList.remove('playing');
	};

	const tick = () => {
		timer = window.setTimeout(() => {
			show((step + 1) % steps);
			tick();
		}, duration(step));
	};

	const sync = () => {
		const running = demo.classList.contains('playing');
		const should = visible && !paused && !document.hidden;
		if (should && !running) {
			demo.classList.add('playing');
			show(step === steps - 1 ? 0 : step);
			tick();
		} else if (!should && running) {
			stop();
		}
		demo.toggleAttribute('data-paused', paused);
		toggleText.textContent = paused ? 'Play' : 'Pause';
	};

	toggle.hidden = false;
	toggle.addEventListener('click', () => {
		paused = !paused;
		sync();
	});
	document.addEventListener('visibilitychange', sync);
	new IntersectionObserver(
		([entry]) => {
			visible = entry.isIntersecting;
			sync();
		},
		{ threshold: 0.35 },
	).observe(demo);
	sync();
}

document.querySelectorAll<HTMLElement>('[data-demo]').forEach(setup);
