// Shows what only works on Android phones (T129): the guides' "Open in Chrome" intent:// links.
// Other phones and computers can't open them, so they stay hidden there.
if (/Android/i.test(navigator.userAgent)) {
	for (const element of document.querySelectorAll<HTMLElement>('[data-android]')) element.hidden = false;
}
