const BASE = import.meta.env.BASE_URL.endsWith('/')
  ? import.meta.env.BASE_URL
  : `${import.meta.env.BASE_URL}/`;

/**
 * Resolves static files in /public safely under both root domains (/)
 * and GitHub Pages subpaths (e.g. /how-did-it-get-here/).
 */
export function asset(path: string): string {
  if (!path || /^(https?:|data:|blob:)/.test(path)) return path;
  return `${BASE}${path.replace(/^\/+/, '')}`;
}

export function assetUrl(path: string): string {
  return `url(${asset(path)})`;
}
