// The copy button of the link students paste into their AI app, or of a command in the guides: copies it, says so on the button for a moment, and
// announces the result in the live region. If the clipboard is blocked, it says how to copy.
for (const root of document.querySelectorAll<HTMLElement>('[data-copy-root]')) {
	const button = root.querySelector<HTMLButtonElement>('[data-copy-value]');
	const text = root.querySelector<HTMLElement>('[data-copy-text]');
	const status = root.querySelector<HTMLElement>('[data-copy-status]');
	if (!button || !text || !status) continue;
	const idle = text.textContent;
	let timer: number | undefined;

	button.addEventListener('click', async () => {
		window.clearTimeout(timer);
		try {
			await navigator.clipboard.writeText(button.dataset.copyValue ?? '');
			text.textContent = 'Copied';
			status.textContent = button.dataset.copyDone ?? 'Copied.';
		} catch {
			status.textContent = "Couldn't copy. Press and hold the link to copy it.";
		}
		timer = window.setTimeout(() => {
			text.textContent = idle;
			status.textContent = '';
		}, 4000);
	});
}
