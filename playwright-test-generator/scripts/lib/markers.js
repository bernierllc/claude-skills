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

/**
 * Locate the block for `id`: its begin marker at or after fromIndex and the
 * first end marker after it. Returns { begin, end } (each { index, length }),
 * or null when either is missing or another `// @begin:` line comes first:
 * an unterminated block must not run on and swallow the next test.
 */
export function findBlock(content, id, fromIndex = 0) {
  // Rewind to the line start: callers pass a marker's `//` index, which sits
  // past an indented line's start, and findMarker skips a line it starts mid-way.
  const begin = findMarker(content, 'begin', id, content.lastIndexOf('\n', fromIndex - 1) + 1);
  if (!begin) return null;
  const end = findMarker(content, 'end', id, begin.index);
  if (!end) return null;
  const nextBegin = lineRe('// @begin:[A-Za-z0-9_-]+');
  nextBegin.lastIndex = begin.index + begin.length;
  const next = nextBegin.exec(content);
  return next && next.index < end.index ? null : { begin, end };
}

/**
 * The depth tag a block's test name carries: the tag right after `@<ID>`, per
 * the `@ITEM-ID @depth @page-name` format. Depth is any word a doc uses
 * (smoke, standard, deep, edge...), so it is read by position, not by name.
 * Returns null when the name does not follow the format.
 */
export function blockDepth(blockText, id) {
  const tag = (s) => `@${s}(?=[\\s'"\`]|$)`;
  return blockText.match(new RegExp(`${tag(escape(id))}\\s+${tag('(\\w+)')}`, 'm'))?.[1] ?? null;
}

/** Every whole-line `// @begin:<ID>` in content, in order, as { id, index }. */
export function listBeginMarkers(content) {
  const re = lineRe('// @begin:([A-Za-z0-9_-]+)');
  return [...content.matchAll(re)].map((m) => ({ id: m[1], index: m.index + m[0].indexOf('//') }));
}
