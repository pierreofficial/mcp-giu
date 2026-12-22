// The guides' small line icons (GuideIcon.astro): one per action a student takes, so a step can be
// spotted at a glance. Drawn on a 24px grid with a 2px round stroke; the paths are this site's own.
export const icons = {
	/** Copy the link or a command. */
	copy: '<rect x="9" y="9" width="11" height="11" rx="2"/><path d="M15 9V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v7a2 2 0 0 0 2 2h3"/>',
	/** Open a website. */
	open: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18"/><path d="M12 3c2.6 2.6 3.9 5.6 3.9 9s-1.3 6.4-3.9 9c-2.6-2.6-3.9-5.6-3.9-9S9.4 5.6 12 3z"/>',
	/** Go to the app's settings. */
	settings: '<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>',
	/** Tap the + button, or add something. */
	add: '<rect x="3.5" y="3.5" width="17" height="17" rx="4"/><path d="M12 8v8M8 12h8"/>',
	/** Paste the link. */
	paste: '<path d="M9 3.5h6v3H9z"/><path d="M15 5h2a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2h2"/><path d="M9 12h6M9 16h4"/>',
	/** Connect GIU. */
	connect: '<path d="M9 2.5v5M15 2.5v5"/><path d="M6 7.5h12V11a6 6 0 0 1-12 0z"/><path d="M12 17v4.5"/>',
	/** Remove GIU: the plug, crossed out. */
	remove: '<path d="M9 2.5v4M15 2.5v4"/><path d="M6 7.5h12V11a6 6 0 0 1-12 0z"/><path d="M12 17v4.5"/><path d="M3.5 20.5l17-17"/>',
	/** Sign in with the GIU account. */
	'sign-in': '<circle cx="8" cy="15.5" r="4.5"/><path d="M11.3 12.2 20 3.5M15.5 8l2.5 2.5M18 5.5l2 2"/>',
	/** Ask the assistant. */
	ask: '<path d="M5 4h14a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1h-8l-5 4v-4H5a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1z"/><path d="M8 8.5h8M8 11.5h5"/>',
	/** Type in a terminal. */
	terminal: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="m7 9 3 3-3 3M13 15h4"/>',
	/** Install something. */
	install: '<path d="M12 3v12M7 10l5 5 5-5M4 20h16"/>',
	/** Check that it worked, or tick a box. */
	check: '<path d="m4.5 12.5 5 5 10-10"/>',
	/** Check the page is the real one. */
	shield: '<path d="M12 3 5 6v5c0 4.5 3 8 7 10 4-2 7-5.5 7-10V6z"/><path d="m9 12 2 2 4-4"/>',
	/** Time: what is deleted when. */
	clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
} as const;

export type IconName = keyof typeof icons;
