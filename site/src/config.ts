/**
 * The MCP server's address, the one place the site names it (D17 decision 2.4). It is
 * production's free Container Apps address until the custom domain; T068 and T108 change
 * it to https://mcp.<domain>.
 */
export const SERVER_URL = 'https://unimcp-web.calmforest-8e1c99e5.switzerlandnorth.azurecontainerapps.io';

/** The address students add to their AI app. */
export const MCP_URL = `${SERVER_URL}/mcp`;
