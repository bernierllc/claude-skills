// \uFEFF?: readFileSync keeps a leading BOM, which would hide a marker on line 1.
// [^\S\n]: any whitespace but a newline (spaces, tabs, \r, nonbreaking spaces).
const lineRe = (body) => new RegExp(`^\\uFEFF?[^\\S\\n]*${body}[^\\S\\n]*$`, 'gm');
// Any non-space ID: older specs and manifests carry IDs outside today's [A-Za-z0-9-].
const ANY_ID = '\\S+';
const escape = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

/**
 * Locate a `// @begin:<ID>` or `// @end:<ID>` marker as a whole line.
 *
 * A plain indexOf matches prefixes: `// @begin:EVT-01` is found inside
 * `// @begin:EVT-01a`, so EVT-01 would borrow EVT-01a's block. Only
 * whitespace other than a newline may come before or after the marker.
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

/**
 * Locate the block for `id`: its begin marker at or after fromIndex and the
 * first end marker after it. Returns { begin, end } (each { index, length }),
 * or null when either is missing or another block opens and closes before
 * this block's end: an unterminated block must not run on and swallow the next test.
 */
export function findBlock(content, id, fromIndex = 0) {
  // Rewind to the line start: callers pass a marker's `//` index, which sits
  // past an indented line's start, and findMarker skips a line it starts mid-way.
  const begin = findMarker(content, 'begin', id, content.lastIndexOf('\n', fromIndex - 1) + 1);
  if (!begin) return null;
  const end = findMarker(content, 'end', id, begin.index);
  if (!end) return null;
  // Another block opening and closing inside this one means this opener was never
  // closed, as does a second opener for the same ID. An opener with no end of its
  // own (marker text in a string) is ignored.
  const nextBegin = lineRe(`// @begin:(${ANY_ID})`);
  nextBegin.lastIndex = begin.index + begin.length;
  for (let next; (next = nextBegin.exec(content)) && next.index < end.index; ) {
    if (next[1] === id) return null;
    const nextEnd = findMarker(content, 'end', next[1], next.index);
    if (nextEnd && nextEnd.index < end.index) return null;
  }
  return { begin, end };
}

/** Every whole-line `// @begin:<ID>` in content, in order, as { id, index }. */
export function listBeginMarkers(content) {
  const re = lineRe(`// @begin:(${ANY_ID})`);
  return [...content.matchAll(re)].map((m) => ({ id: m[1], index: m.index + m[0].indexOf('//') }));
}
