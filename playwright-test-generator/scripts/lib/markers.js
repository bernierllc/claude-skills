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
  const escaped = marker.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const re = new RegExp(`^[ \\t]*${escaped}[ \\t\\r]*$`, 'gm');
  re.lastIndex = fromIndex;
  const m = re.exec(content);
  if (!m) return null;
  return { index: m.index + m[0].indexOf(marker), length: marker.length };
}
