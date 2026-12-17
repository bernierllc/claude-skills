import { describe, it, expect } from 'vitest';
import { findBlock, findMarker, listBeginMarkers } from '../../lib/markers.js';

describe('findMarker', () => {
  it('finds an indented marker with trailing whitespace and CRLF, at its //', () => {
    const content = 'x\r\n  // @begin:A-01 \t\r\n';
    expect(findMarker(content, 'begin', 'A-01')).toEqual({ index: 5, length: '// @begin:A-01'.length });
  });

  it('finds a first-line marker after a UTF-8 BOM, at the offset of //', () => {
    const content = '\uFEFF// @begin:EVT-01\r\nt\r\n// @end:EVT-01\r\n';
    expect(findMarker(content, 'begin', 'EVT-01').index).toBe(1);
    expect(listBeginMarkers(content)).toEqual([{ id: 'EVT-01', index: 1 }]);
  });

  it('rejects a longer ID and trailing text', () => {
    expect(findMarker('// @end:A-01a\n// @end:A-01 done\n', 'end', 'A-01')).toBeNull();
  });

  it('searches from fromIndex, including a mid-line start', () => {
    const content = '// @end:A-01\nmid // @end:A-01\n// @end:A-01\n';
    expect(findMarker(content, 'end', 'A-01', 3).index).toBe(content.lastIndexOf('// @end:A-01'));
  });

  it('treats regex metacharacters in an ID literally', () => {
    expect(findMarker('// @begin:A.01\n', 'begin', 'A+01')).toBeNull();
    expect(findMarker('// @begin:AX01\n', 'begin', 'A.01')).toBeNull();
  });
});

describe('listBeginMarkers', () => {
  it('lists whole-line begin markers in order and skips mid-line ones', () => {
    const content = '// @begin:A-01\nfoo // @begin:B-01\n  // @begin:C-01\n';
    expect(listBeginMarkers(content)).toEqual([
      { id: 'A-01', index: 0 },
      { id: 'C-01', index: content.indexOf('// @begin:C-01') },
    ]);
  });
});

describe('findBlock', () => {
  it('returns the begin and end markers of a complete block', () => {
    const content = '// @begin:A\nbody\n// @end:A\n';
    expect(findBlock(content, 'A')).toEqual({
      begin: { index: 0, length: 11 },
      end: { index: content.indexOf('// @end:A'), length: 9 },
    });
  });

  it('rejects a block whose end lies past another opener', () => {
    const content = '// @begin:A\n// @begin:B\nB\n// @end:B\n// @end:A\n';
    expect(findBlock(content, 'A')).toBeNull();
    expect(findBlock(content, 'B')).not.toBeNull();
  });

  it('finds an indented block from its marker index, as listBeginMarkers gives it', () => {
    const content = 'describe(() => {\n  // @begin:A-1\n  t\n  // @end:A-1\n});\n';
    const [m] = listBeginMarkers(content);
    expect(findBlock(content, 'A-1', m.index)?.begin.index).toBe(m.index);
  });

  it('finds a BOM-prefixed first block from its marker index', () => {
    const content = '\uFEFF// @begin:A\n t\n// @end:A\n';
    const [m] = listBeginMarkers(content);
    expect(findBlock(content, 'A', m.index)?.begin.index).toBe(1);
  });

  it('rejects an indented block whose end lies past another opener', () => {
    const content = '  // @begin:A\n  // @begin:B\n  // @end:B\n  // @end:A\n';
    expect(findBlock(content, 'A')).toBeNull();
  });

  it('returns null with no end marker', () => {
    expect(findBlock('// @begin:A\nbody\n', 'A')).toBeNull();
  });
});

describe('IDs outside [A-Za-z0-9-]', () => {
  const spec = `// @begin:EVT.01
test('a', () => {});
// @begin:EVT.02
test('b', () => {});
// @end:EVT.02
// @end:EVT.01
`;
  it('still stops an unterminated block at the next opener', () => {
    expect(findBlock(spec, 'EVT.01')).toBeNull();
  });
  it('lists the opener', () => {
    expect(listBeginMarkers(spec).map((m) => m.id)).toEqual(['EVT.01', 'EVT.02']);
  });
});

describe('round 8 edge cases', () => {
  it('accepts a marker padded with nonbreaking spaces', () => {
    expect(findMarker('\u00A0// @begin:EVT-01\u00A0\n', 'begin', 'EVT-01')).not.toBeNull();
  });
  it('accepts a tab or nonbreaking space before the marker', () => {
    expect(findMarker('\t// @end:EVT-01\n', 'end', 'EVT-01')).not.toBeNull();
    expect(findMarker('\u00A0// @end:EVT-01\n', 'end', 'EVT-01')).not.toBeNull();
  });
  it('rejects a block whose ID opens again before its end', () => {
    const spec = `// @begin:A
test('one', () => {});
// @begin:A
test('two', () => {});
// @end:A
`;
    expect(findBlock(spec, 'A')).toBeNull();
  });
  it('keeps a block whose inner opener closes only after it', () => {
    const spec = `// @begin:A
// @begin:B
// @end:A
// @end:B
`;
    expect(findBlock(spec, 'A')).not.toBeNull();
  });
  it('ignores marker text in a string that opens no block of its own', () => {
    const spec = `// @begin:EVT-01
test('a', () => {
  const fixture = \`
// @begin:EVT-09
\`;
});
// @end:EVT-01
`;
    expect(findBlock(spec, 'EVT-01')).not.toBeNull();
  });
});
