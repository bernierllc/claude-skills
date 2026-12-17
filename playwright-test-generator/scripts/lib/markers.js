// \uFEFF?: readFileSync keeps a leading BOM, which would hide a marker on line 1.
const lineRe = (body) => new RegExp(`^\\uFEFF?[ \\t]*${body}[ \\t\\r]*$`, 'gm');
const escape = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

/**
 * Locate a `// @begin:<ID>` or `// @end:<ID>` marker as a whole line.
 *
 * A plain indexOf matches prefixes: `// @begin:EVT-01` is found inside
 * `// @begin:EVT-01a`, so EVT-01 would borrow EVT-01a's block. Only
 * indentation before and trailing whitespace after the marker are allowed.
 *
 * Returns { index, length } where index is the position of the `//` and
 * length is the marker text's length, or null when absent.
 */
export function findMarker(content, kind, id, fromIndex = 0) {
  const marker = `// @${kind}:${id}`;
  const re = lineRe(escape(marker));
  re.lastIndex = fromIndex;
  const m = re.exec(content);
  if (!m) return null;
  return { index: m.index + m[0].indexOf(marker), length: marker.length };
}

/** Every whole-line `// @begin:<ID>` in content, in order, as { id, index }. */
export function listBeginMarkers(content) {
  const re = lineRe('// @begin:([A-Za-z0-9_-]+)');
  return [...content.matchAll(re)].map((m) => ({ id: m[1], index: m.index + m[0].indexOf('//') }));
}
