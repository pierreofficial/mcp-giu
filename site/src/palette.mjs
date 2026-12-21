// Palette preview for the owner's colour review (T104). Runs in <head> on every page, before
// first paint: ?palette=nile|amber|lapis picks a palette and remembers it in localStorage. Amber is
// the working default while the owner compares options. Temporary: remove once the owner has chosen an accent colour.
export const PALETTES = ['lapis', 'nile', 'amber', 'coral', 'magenta', 'sky', 'duo'];

export const PALETTE_SCRIPT =
	"(()=>{try{const q=new URLSearchParams(location.search).get('palette');if(q)localStorage.setItem('palette',q);const p=q||localStorage.getItem('palette');document.documentElement.dataset.palette=/^(lapis|nile|amber|coral|magenta|sky|duo)$/.test(p)?p:'amber'}catch{}})()";
