/**
 * The MCP server's address, the one place the site names it (D17 decision 2.4). It is
 * production's free Container Apps address until the custom domain; T068 and T108 change
 * it to https://mcp.<domain>.
 */
export const SERVER_URL = 'https://unimcp-web.calmforest-8e1c99e5.switzerlandnorth.azurecontainerapps.io';

/** The address students add to their AI app. */
export const MCP_URL = `${SERVER_URL}/mcp`;

/** Who runs the service, named on the privacy and terms pages (T070 Q1). */
export const OPERATOR = 'Pierre';

/** The "Disconnect all devices" page on the server (P07 R15). */
export const DISCONNECT_URL = `${SERVER_URL}/disconnect`;

/**
 * The one contact for privacy, data deletion and support requests (T070 Q2): the privacy,
 * terms and FAQ pages and the footer all use it.
 */
export const SUPPORT_EMAIL = 'pierre.remon.raafat@gmail.com';

/** Where bugs are reported (T070 Q2). */
export const ISSUES_URL = 'https://github.com/pierreofficial/mcp-giu/issues';

/** The header's site links, on the landing page and the docs pages (T104 step 6). */
export const NAV_LINKS = [
	{ label: 'Get started', href: '/get-started/' },
	{ label: 'Prompts', href: '/prompts/' },
	{ label: 'Tools', href: '/tools/' },
	{ label: 'FAQ', href: '/faq/' },
];
