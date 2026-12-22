// Switches --hand-font-late (styles/tokens.css) to Shantell Sans once the page has loaded, so the
// browser fetches the font after the first paint. The fallback face matches its metrics, so the
// swap doesn't move anything.
function ready() {
	document.documentElement.setAttribute('data-hand-font', '');
}

if (document.readyState === 'complete') ready();
else window.addEventListener('load', ready, { once: true });
