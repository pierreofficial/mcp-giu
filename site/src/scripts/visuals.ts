/*
 * The landing page's motion below the hero (T104 premium pass). Loops in the drawings run only
 * while they are on screen; the encrypted text scrambles while visible; sections rise in and their
 * icons draw their strokes as they scroll into view. With reduced motion none of this runs and the
 * page stays as it is in the HTML. GSAP is the chunk the demo already loads.
 */
const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;

if (!reduce) {
	const loops = new IntersectionObserver(
		(entries) => {
			for (const entry of entries) entry.target.classList.toggle('is-playing', entry.isIntersecting);
		},
		{ rootMargin: '10% 0px' },
	);
	for (const element of document.querySelectorAll('[data-loop]')) loops.observe(element);

	for (const element of document.querySelectorAll<SVGTextElement | HTMLElement>('[data-scramble]')) scramble(element);

	reveal().catch(() => {
		// Without the reveal, everything simply stays visible.
	});
}

/** Rerolls the hex digits of an "encrypted" string every so often while it is visible. */
function scramble(element: Element) {
	const original = element.textContent ?? '';
	const hex = '0123456789abcdef';
	let timer = 0;
	const tick = () => {
		element.textContent = original.replace(/[0-9a-f]/g, () => hex[Math.floor(Math.random() * 16)]);
	};
	new IntersectionObserver(([entry]) => {
		window.clearInterval(timer);
		if (entry?.isIntersecting) timer = window.setInterval(tick, 140);
	}).observe(element);
}

async function reveal() {
	const [{ gsap }, { ScrollTrigger }] = await Promise.all([import('gsap'), import('gsap/ScrollTrigger')]);
	gsap.registerPlugin(ScrollTrigger);

	// Only what starts below the fold is hidden, so nothing on screen ever blinks out.
	const below = (element: Element) => element.getBoundingClientRect().top > window.innerHeight;

	const groups = [...document.querySelectorAll<HTMLElement>('[data-reveal]')].filter(below);
	for (const group of groups) {
		const items = group.querySelectorAll<HTMLElement>('[data-reveal-item]');
		const strokes = group.querySelectorAll<SVGElement>('[data-draw] [pathLength], [data-art] [pathLength]');
		const tl = gsap.timeline({ paused: true, defaults: { ease: 'expo.out' } });
		gsap.set(items.length ? items : group, { autoAlpha: 0, y: 28 });
		gsap.set(strokes, { strokeDashoffset: 1 });
		tl.to(items.length ? items : group, { autoAlpha: 1, y: 0, duration: 0.9, stagger: 0.09 });
		if (strokes.length) {
			tl.to(strokes, { strokeDashoffset: 0, duration: 1.1, ease: 'power2.inOut', stagger: 0.03 }, 0.15);
		}
		ScrollTrigger.create({ trigger: group, start: 'top 85%', once: true, onEnter: () => tl.play() });
	}
}
