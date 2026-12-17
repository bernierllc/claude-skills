import { describe, it, expect, beforeEach, afterEach } from 'vitest';
import {
  parseVerificationItems,
  detectChanges,
  classifyModification,
  removeTestBlock,
  detectPinning,
  syncTests,
  resolveDocArg,
  readStdinWithin
} from '../sync-tests.js';
import { spawn } from 'node:child_process';
import { PassThrough } from 'node:stream';
import { fileURLToPath } from 'node:url';
import { hashItem } from '../lib/hash.js';
import { mkdtemp, rm, writeFile, mkdir, readFile } from 'node:fs/promises';
import { join } from 'node:path';
import { tmpdir } from 'node:os';
import { existsSync, readFileSync, writeFileSync, readdirSync } from 'node:fs';
import { writeItems, readItems, readItemFiles, writeV1 } from './helpers/manifest-fixtures.js';

describe('parseVerificationItems', () => {
  it('parses verification items from markdown', () => {
    const markdown = `# Test Doc
- [ ] [standard] **EVT-FRM-01** Enter ticket price --- Validation error. *Expected: client-side validation error*
- [ ] [deep] **EVT-FRM-02** Submit form empty --- Error shown. *Expected: success*
`;
    const items = parseVerificationItems(markdown);
    expect(items).toHaveLength(2);
    expect(items[0].id).toBe('EVT-FRM-01');
    expect(items[0].depth).toBe('standard');
    expect(items[0].action).toContain('Enter ticket price');
    expect(items[1].id).toBe('EVT-FRM-02');
    expect(items[1].depth).toBe('deep');
  });

  it('handles empty verification doc gracefully', () => {
    const items = parseVerificationItems('# Empty Doc\nNo items here.');
    expect(items).toHaveLength(0);
  });

  it('handles malformed items gracefully by skipping them', () => {
    const markdown = `# Test Doc
- [ ] This is malformed no ID no depth
- [ ] [standard] **EVT-FRM-01** Valid item --- Expected result. *Expected: success*
- Some random line
`;
    const items = parseVerificationItems(markdown);
    expect(items).toHaveLength(1);
    expect(items[0].id).toBe('EVT-FRM-01');
  });

  it('extracts expected type from item text', () => {
    const markdown = `- [ ] [standard] **EVT-FRM-01** Do something --- Result. *Expected: client-side validation error*`;
    const items = parseVerificationItems(markdown);
    expect(items[0].expectedType).toBe('client-side validation error');
  });
});

describe('detectChanges', () => {
  it('detects new items not in manifest', () => {
    const docItems = [
      { id: 'NEW-01', contentHash: 'abc123' },
      { id: 'NEW-02', contentHash: 'def456' }
    ];
    const manifestItems = {};
    const changes = detectChanges(docItems, manifestItems);
    expect(changes.added).toHaveLength(2);
    expect(changes.removed).toHaveLength(0);
    expect(changes.modified).toHaveLength(0);
  });

  it('detects removed items in manifest but not in doc', () => {
    const docItems = [];
    const manifestItems = {
      'OLD-01': { content_hash: 'abc123' }
    };
    const changes = detectChanges(docItems, manifestItems);
    expect(changes.removed).toHaveLength(1);
    expect(changes.removed[0].id).toBe('OLD-01');
  });

  it('detects modified items with hash changes', () => {
    const docItems = [
      { id: 'MOD-01', contentHash: 'newhash' }
    ];
    const manifestItems = {
      'MOD-01': { content_hash: 'oldhash' }
    };
    const changes = detectChanges(docItems, manifestItems);
    expect(changes.modified).toHaveLength(1);
  });

  it('identifies unchanged items', () => {
    const docItems = [
      { id: 'SAME-01', contentHash: 'samehash' }
    ];
    const manifestItems = {
      'SAME-01': { content_hash: 'samehash' }
    };
    const changes = detectChanges(docItems, manifestItems);
    expect(changes.unchanged).toHaveLength(1);
    expect(changes.modified).toHaveLength(0);
  });
});

describe('classifyModification', () => {
  it('classifies same depth and type as minor', () => {
    const item = { depth: 'standard', expectedType: 'success' };
    const manifestEntry = { depth: 'standard', expected_type: 'success' };
    expect(classifyModification(item, manifestEntry)).toBe('minor');
  });

  it('classifies changed depth as substantial', () => {
    const item = { depth: 'deep', expectedType: 'success' };
    const manifestEntry = { depth: 'standard', expected_type: 'success' };
    expect(classifyModification(item, manifestEntry)).toBe('substantial');
  });

  it('classifies changed expected type as substantial', () => {
    const item = { depth: 'standard', expectedType: 'validation error' };
    const manifestEntry = { depth: 'standard', expected_type: 'success' };
    expect(classifyModification(item, manifestEntry)).toBe('substantial');
  });
});

describe('removeTestBlock', () => {
  it('removes test code between @begin:ID / @end:ID markers', () => {
    const spec = `// other test
// @begin:EVT-01
test('EVT-01', async () => {
  // test code
});
// @end:EVT-01
// more tests`;

    const result = removeTestBlock(spec, 'EVT-01');
    expect(result).not.toContain('@begin:EVT-01');
    expect(result).not.toContain('@end:EVT-01');
    expect(result).not.toContain('test code');
    expect(result).toContain('// other test');
    expect(result).toContain('// more tests');
  });

  it('removes indented CRLF marker lines whole, leaving no blank line', () => {
    const spec = 'a\r\n  // @begin:EVT-01\r\n  test();\r\n  // @end:EVT-01 \r\nb\r\n';
    expect(removeTestBlock(spec, 'EVT-01')).toBe('a\r\nb\r\n');
  });

  it('does not remove a block whose ID only starts with the requested ID', () => {
    const spec = `// @begin:EVT-01a
test('EVT-01a', async () => {});
// @end:EVT-01a`;
    expect(removeTestBlock(spec, 'EVT-01')).toBe(spec);
  });

  it('does not run an unterminated block on into the next test', () => {
    const content = '// @begin:A\nA body\n// @end:A // note\n// @begin:B\nB body\n// @end:B\n// @end:A\n';
    expect(removeTestBlock(content, 'A')).toBe(content);
    expect(removeTestBlock(content, 'B')).toBe('// @begin:A\nA body\n// @end:A // note\n// @end:A\n');
  });

  it('removes a final block whose end marker has trailing whitespace at EOF', () => {
    const content = '// @begin:A\nA\n// @end:A\n// @begin:B\nB\n// @end:B \t';
    expect(removeTestBlock(content, 'B')).toBe('// @begin:A\nA\n// @end:A\n');
  });

  it('returns content unchanged when markers not found', () => {
    const spec = '// no markers here\ntest("something", () => {});';
    const result = removeTestBlock(spec, 'NONEXISTENT');
    expect(result).toBe(spec);
  });
});

describe('removeTestBlock with nonbreaking-space padding', () => {
  it('removes the padding with the block', () => {
    const spec = 'keep1\n\u00A0// @begin:EVT-01\ntest();\n// @end:EVT-01\u00A0\nkeep2\n';
    expect(removeTestBlock(spec, 'EVT-01')).toBe('keep1\nkeep2\n');
  });
});

describe('detectPinning', () => {
  it('detects when test has been manually edited', () => {
    const specContent = `// @begin:EVT-01
test('original', () => {});
// @end:EVT-01`;
    // The generated hash won't match since we pass a different hash
    const result = detectPinning(specContent, 'EVT-01', 'completely-different-hash');
    expect(result).toBe(true);
  });

  it('does not read a longer ID\'s block as this item\'s', () => {
    const spec = `// @begin:EVT-01a
test('edited', () => {});
// @end:EVT-01a`;
    expect(detectPinning(spec, 'EVT-01', 'somehash')).toBe(false);
  });

  it('returns false for an unterminated block followed by another block', () => {
    const spec = `// @begin:EVT-01
test('edited', () => {});
// @begin:EVT-02
test('other', () => {});
// @end:EVT-02
// @end:EVT-01`;
    expect(detectPinning(spec, 'EVT-01', 'somehash')).toBe(false);
  });

  it('returns false when markers are not found', () => {
    const result = detectPinning('no markers', 'EVT-01', 'somehash');
    expect(result).toBe(false);
  });
});

describe('syncTests (integration)', () => {
  let tempDir;
  let manifestDir;

  beforeEach(async () => {
    tempDir = await mkdtemp(join(tmpdir(), 'sync-tests-'));
    // Real layout: sync-tests derives repoRoot as manifestDir/../../.., so a
    // fixture that puts the manifest directly under tempDir makes repoRoot
    // resolve two levels ABOVE the temp dir and source_doc paths come out
    // nonsense. Mirror the shape the code actually assumes.
    manifestDir = join(tempDir, 'tests', 'verification-playwright', 'manifest');
    await mkdir(manifestDir, { recursive: true });
  });

  afterEach(async () => {
    await rm(tempDir, { recursive: true, force: true });
  });

  it('queues new items with a pending_generation flag in the doc\'s own file', async () => {
    const docPath = join(tempDir, 'verification.md');
    await writeFile(docPath, `# Test
- [ ] [standard] **EVT-01** Do action --- Expected. *Expected: success*
- [ ] [deep] **EVT-02** Another action --- Result. *Expected: validation error*
`);

    const result = await syncTests(docPath, manifestDir);
    expect(result.added).toBe(2);
    expect(result.pendingGeneration).toBe(2);

    expect(readItemFiles(manifestDir)).toEqual(['verification.json']);
    const after = readItems(manifestDir);
    expect(after['EVT-01'].pending_generation).toBe(true);
    expect(after['EVT-02'].pending_generation).toBe(true);
    // No shared queue file any more.
    expect(existsSync(join(manifestDir, '..', 'pending-generation.json'))).toBe(false);
  });

  it('stores the new depth on a modified item so a later depth change is substantial', async () => {
    const docPath = join(tempDir, 'verification.md');
    const doc = (depth) => `# Test
- [ ] [${depth}] **EVT-01** Do action --- Expected. *Expected: success*
`;
    await writeFile(docPath, doc('deep'));
    await syncTests(docPath, manifestDir);

    await writeFile(docPath, doc('standard'));
    const toStandard = await syncTests(docPath, manifestDir);
    expect(toStandard.pendingGeneration).toBe(1);
    expect(readItems(manifestDir)['EVT-01'].depth).toBe('standard');

    await writeFile(docPath, doc('deep'));
    const backToDeep = await syncTests(docPath, manifestDir);
    expect(backToDeep.pendingGeneration).toBe(1);
    expect(readItems(manifestDir)['EVT-01'].depth).toBe('deep');
  });

  it('reconciles a stale depth left by an older version, without queueing', async () => {
    const docPath = join(tempDir, 'verification.md');
    const doc = (depth) => `# Test
- [ ] [${depth}] **EVT-01** Do action --- Expected. *Expected: success*
`;
    await writeFile(docPath, doc('standard'));
    await syncTests(docPath, manifestDir);
    // What 4.2.0 left behind: the standard text's hash, the old deep depth, generated.
    const stale = readItems(manifestDir);
    stale['EVT-01'].depth = 'deep';
    delete stale['EVT-01'].depth_hash;
    delete stale['EVT-01'].pending_generation;
    writeItems(manifestDir, stale);

    const noop = await syncTests(docPath, manifestDir);
    expect(noop.pendingGeneration).toBe(0);
    expect(readItems(manifestDir)['EVT-01'].depth).toBe('standard');

    await writeFile(docPath, doc('deep'));
    expect((await syncTests(docPath, manifestDir)).pendingGeneration).toBe(1);
  });

  it('queues a 4.2.0 entry edited before its first 4.2.1 sync, once', async () => {
    const docPath = join(tempDir, 'verification.md');
    const doc = (depth) => `# Test
- [ ] [${depth}] **EVT-01** Do action --- Expected. *Expected: success*
`;
    await writeFile(docPath, doc('standard'));
    await syncTests(docPath, manifestDir);
    const stale = readItems(manifestDir);
    stale['EVT-01'].depth = 'deep';
    delete stale['EVT-01'].depth_hash;
    delete stale['EVT-01'].pending_generation;
    writeItems(manifestDir, stale);

    await writeFile(docPath, doc('deep'));
    expect((await syncTests(docPath, manifestDir)).pendingGeneration).toBe(1);
    const tracked = readItems(manifestDir)['EVT-01'];
    expect(tracked.depth_hash).toBe(tracked.content_hash);

    const later = readItems(manifestDir);
    delete later['EVT-01'].pending_generation;
    writeItems(manifestDir, later);
    await writeFile(docPath, doc('deep').replace('Do action', 'Do the action'));
    expect((await syncTests(docPath, manifestDir)).pendingGeneration).toBe(0);
  });

  it('queues an edit when a 4.2.0 run moved content_hash without depth', async () => {
    const docPath = join(tempDir, 'verification.md');
    const doc = (depth) => `# Test
- [ ] [${depth}] **EVT-01** Do action --- Expected. *Expected: success*
`;
    // 4.2.1 generates at deep; 4.2.0 then syncs [standard] and regenerates,
    // moving content_hash but leaving depth and depth_hash at deep's.
    await writeFile(docPath, doc('deep'));
    await syncTests(docPath, manifestDir);
    const mixed = readItems(manifestDir);
    mixed['EVT-01'].content_hash = 'hash-of-the-standard-text';
    delete mixed['EVT-01'].pending_generation;
    writeItems(manifestDir, mixed);

    await writeFile(docPath, doc('deep'));
    expect((await syncTests(docPath, manifestDir)).pendingGeneration).toBe(1);
  });

  it('regenerates a pinned item whose depth changed once it is unpinned and edited', async () => {
    const docPath = join(tempDir, 'verification.md');
    const doc = (depth, text = 'Do action') => `# Test
- [ ] [${depth}] **EVT-01** ${text} --- Expected. *Expected: success*
`;
    await writeFile(docPath, doc('standard'));
    await syncTests(docPath, manifestDir);
    const pin = readItems(manifestDir);
    pin['EVT-01'].pinned = true;
    delete pin['EVT-01'].pending_generation;
    writeItems(manifestDir, pin);

    await writeFile(docPath, doc('deep'));
    expect((await syncTests(docPath, manifestDir)).pendingGeneration).toBe(0);
    const pinned = readItems(manifestDir)['EVT-01'];
    expect(pinned.depth).toBe('standard');
    expect(pinned.depth_hash).toBeNull();

    pinned.pinned = false;
    writeItems(manifestDir, { 'EVT-01': pinned });
    expect((await syncTests(docPath, manifestDir)).pendingGeneration).toBe(0);
    await writeFile(docPath, doc('deep', 'Do the action'));
    expect((await syncTests(docPath, manifestDir)).pendingGeneration).toBe(1);
    expect(readItems(manifestDir)['EVT-01'].depth).toBe('deep');
  });

  it('keeps depth known on a pinned item edited without a depth change', async () => {
    const docPath = join(tempDir, 'verification.md');
    const doc = (text) => `# Test
- [ ] [deep] **EVT-01** ${text} --- Expected. *Expected: success*
`;
    await writeFile(docPath, doc('Do action'));
    await syncTests(docPath, manifestDir);
    const pin = readItems(manifestDir);
    pin['EVT-01'].pinned = true;
    delete pin['EVT-01'].pending_generation;
    writeItems(manifestDir, pin);

    await writeFile(docPath, doc('Do the action'));
    expect((await syncTests(docPath, manifestDir)).pendingGeneration).toBe(0);
    const entry = readItems(manifestDir)['EVT-01'];
    expect(entry.depth).toBe('deep');
    expect(entry.depth_hash).toBe(entry.content_hash);
  });

  it('leaves an unknown depth alone on unchanged pinned and null-hash entries', async () => {
    const docPath = join(tempDir, 'verification.md');
    await writeFile(docPath, `# Test
- [ ] [standard] **EVT-01** Do action --- Expected. *Expected: success*
- [ ] [standard] **EVT-02** Other action --- Expected. *Expected: success*
`);
    await syncTests(docPath, manifestDir);
    const items = readItems(manifestDir);
    for (const id of ['EVT-01', 'EVT-02']) {
      items[id].depth = 'deep';
      delete items[id].pending_generation;
    }
    items['EVT-01'].pinned = true;
    delete items['EVT-01'].depth_hash;
    items['EVT-02'].depth_hash = null;
    writeItems(manifestDir, items);

    expect((await syncTests(docPath, manifestDir)).pendingGeneration).toBe(0);
    const after = readItems(manifestDir);
    expect(after['EVT-01'].depth).toBe('deep');
    expect(after['EVT-01'].depth_hash).toBeUndefined();
    expect(after['EVT-02'].depth).toBe('deep');
    expect(after['EVT-02'].depth_hash).toBeNull();
  });

  it('keeps the spec depth on a pinned 4.2.0 entry edited before its first 4.2.1 sync, without queueing', async () => {
    const docPath = join(tempDir, 'verification.md');
    const doc = (depth) => `# Test
- [ ] [${depth}] **EVT-01** Do action --- Expected. *Expected: success*
`;
    await writeFile(docPath, doc('standard'));
    await syncTests(docPath, manifestDir);
    const stale = readItems(manifestDir);
    stale['EVT-01'].depth = 'deep';
    stale['EVT-01'].pinned = true;
    delete stale['EVT-01'].depth_hash;
    delete stale['EVT-01'].pending_generation;
    writeItems(manifestDir, stale);

    await writeFile(docPath, doc('smoke'));
    expect((await syncTests(docPath, manifestDir)).pendingGeneration).toBe(0);
    const entry = readItems(manifestDir)['EVT-01'];
    expect(entry.depth).toBe('deep');
    expect(entry.depth_hash).toBeNull();
    expect(entry.pending_generation).toBeFalsy();
  });

  it('refuses to write when an item ID is already owned by another doc', async () => {
    const docPath = join(tempDir, 'use-cases.md');
    await writeFile(docPath, `# Use Cases
- [ ] [standard] **USC-01** Do action --- Expected. *Expected: success*
`);
    writeItems(manifestDir, {
      'USC-01': { source_doc: 'u-scheduling.md', content_hash: 'abc', depth: 'standard', status: 'active' },
    });
    const before = await readFile(join(manifestDir, 'items', 'u-scheduling.json'), 'utf-8');

    // The owner lives in a different per-doc file; the guard still sees it.
    await expect(syncTests(docPath, manifestDir)).rejects.toThrow(/USC-01 — already owned by u-scheduling\.md/);

    // The other doc's file survives untouched and no file is minted for ours.
    expect(await readFile(join(manifestDir, 'items', 'u-scheduling.json'), 'utf-8')).toBe(before);
    expect(readItemFiles(manifestDir)).toEqual(['u-scheduling.json']);
  });

  it('does not treat another doc\'s same-named file as its own items', async () => {
    // pages/beta-signup.md and flows/beta-signup.md share a basename. Matching
    // ownership on the basename made the flows doc consider all 14 of the pages
    // doc's items removed and delete them from the committed manifest on its
    // first sync. Ownership compares the full repo-relative path.
    const pagesDir = join(tempDir, 'docs', 'verification', 'pages');
    const flowsDir = join(tempDir, 'docs', 'verification', 'flows');
    await mkdir(pagesDir, { recursive: true });
    await mkdir(flowsDir, { recursive: true });

    const flowsDoc = join(flowsDir, 'beta-signup.md');
    await writeFile(flowsDoc, `# Flows\nNo items.`);
    writeItems(manifestDir, {
      'PAGE-01': { source_doc: 'docs/verification/pages/beta-signup.md', content_hash: 'abc', depth: 'standard', status: 'active' },
    });

    const result = await syncTests(flowsDoc, manifestDir);

    expect(result.removed).toBe(0);
    expect(readItems(manifestDir)['PAGE-01']).toBeDefined();
  });

  it('stores source_doc repo-relative, never absolute', async () => {
    // An absolute path is machine-specific: it bakes one developer's home
    // directory into a committed artifact and rewrites every entry the moment
    // anyone syncs from a different checkout.
    const docsDir = join(tempDir, 'docs', 'verification', 'pages');
    await mkdir(docsDir, { recursive: true });
    const docPath = join(docsDir, 'thing.md');
    await writeFile(docPath, `# Thing\n\n- [ ] [standard] **THG-01** click it --- it works. *Expected: state change*\n`);

    await syncTests(docPath, manifestDir);

    expect(readItemFiles(manifestDir)).toEqual(['pages--thing.json']);
    const after = readItems(manifestDir);
    expect(after['THG-01'].source_doc).toBe('docs/verification/pages/thing.md');
    expect(after['THG-01'].source_doc.startsWith('/')).toBe(false);
  });

  it('removes a removed item, its queue flag, and a doc file left empty', async () => {
    const docPath = join(tempDir, 'verification.md');
    await writeFile(docPath, `# Empty\nNo items.`);
    writeItems(manifestDir, {
      'OLD-01': { source_doc: 'verification.md', content_hash: 'abc', depth: 'standard', status: 'active', pending_generation: true },
    });

    const result = await syncTests(docPath, manifestDir);
    expect(result.removed).toBe(1);

    expect(readItems(manifestDir)['OLD-01']).toBeUndefined();
    expect(readItemFiles(manifestDir)).toEqual([]);
  });

  it('a no-op sync rewrites nothing', async () => {
    const docPath = join(tempDir, 'verification.md');
    await writeFile(docPath, `# T\n- [ ] [standard] **EVT-01** Do action --- Expected. *Expected: success*\n`);
    await syncTests(docPath, manifestDir);
    const before = await readFile(join(manifestDir, 'items', 'verification.json'), 'utf-8');

    await syncTests(docPath, manifestDir);

    expect(await readFile(join(manifestDir, 'items', 'verification.json'), 'utf-8')).toBe(before);
  });

  it('edits to two different docs touch disjoint manifest files', async () => {
    // The point of the per-doc layout: two PRs that edit different docs must
    // not both rewrite a shared file, or every such pair conflicts on merge.
    const docs = join(tempDir, 'docs', 'verification');
    await mkdir(docs, { recursive: true });
    const a = join(docs, 'a.md');
    const b = join(docs, 'b.md');
    await writeFile(a, `# A\n- [ ] [standard] **A-01** act --- ok. *Expected: success*\n`);
    await writeFile(b, `# B\n- [ ] [standard] **B-01** act --- ok. *Expected: success*\n`);
    await syncTests(a, manifestDir);
    await syncTests(b, manifestDir);
    const snapshot = () => Object.fromEntries(
      readItemFiles(manifestDir).map((f) => [f, readFileSync(join(manifestDir, 'items', f), 'utf-8')]));
    const base = snapshot();

    const changed = (after) => Object.keys({ ...base, ...after }).filter((f) => base[f] !== after[f]);

    await writeFile(a, `# A\n- [ ] [deep] **A-01** act --- ok. *Expected: success*\n- [ ] [standard] **A-02** more --- ok. *Expected: success*\n`);
    await syncTests(a, manifestDir);
    const afterA = snapshot();
    expect(changed(afterA)).toEqual(['a.json']);

    // Reset to base and make the other branch's edit.
    for (const [f, body] of Object.entries(base)) writeFileSync(join(manifestDir, 'items', f), body);
    await writeFile(a, `# A\n- [ ] [standard] **A-01** act --- ok. *Expected: success*\n`);
    await writeFile(b, `# B\n- [ ] [deep] **B-01** act --- ok. *Expected: success*\n`);
    await syncTests(b, manifestDir);
    expect(changed(snapshot())).toEqual(['b.json']);

    // No repo-wide file exists for either edit to collide on.
    expect(readdirSync(manifestDir).sort()).toEqual(['items']);
  });

  it('migrates a layout-1 manifest on first sync', async () => {
    const docPath = join(tempDir, 'verification.md');
    await writeFile(docPath, `# T\n- [ ] [standard] **EVT-01** Do action --- Expected. *Expected: success*\n`);
    writeV1(manifestDir, { items: {
      'KEEP-01': { source_doc: 'other.md', content_hash: 'x', depth: 'standard', status: 'active' },
    }, queue: ['KEEP-01'] });

    await syncTests(docPath, manifestDir);

    expect(existsSync(join(manifestDir, 'items.json'))).toBe(false);
    const after = readItems(manifestDir);
    expect(after['KEEP-01'].pending_generation).toBe(true);
    expect(after['EVT-01']).toBeDefined();
    expect(readItemFiles(manifestDir)).toEqual(['other.json', 'verification.json']);
  });
});

describe('resolveDocArg', () => {
  const stdin = payload => () => JSON.stringify(payload);

  it('prefers an explicit path argument', () => {
    expect(resolveDocArg(['node', 'sync-tests.js', 'docs/verification/pages/a.md'], stdin({})))
      .toBe('docs/verification/pages/a.md');
  });

  it('falls back to the hook payload on stdin', () => {
    const argv = ['node', 'sync-tests.js'];
    const payload = { tool_input: { file_path: '/repo/docs/verification/pages/a.md' } };
    expect(resolveDocArg(argv, stdin(payload), '/repo')).toBe('/repo/docs/verification/pages/a.md');
  });

  it('ignores edits to files that are not verification docs', () => {
    const payload = { tool_input: { file_path: '/repo/src/app/page.tsx' } };
    expect(resolveDocArg(['node', 'sync-tests.js'], stdin(payload))).toBeNull();
  });

  it('returns null when stdin is empty', () => {
    expect(resolveDocArg(['node', 'sync-tests.js'], () => '')).toBeNull();
  });

  it('tolerates a leading BOM on the hook payload', () => {
    const payload = '\uFEFF' + JSON.stringify({ tool_input: { file_path: '/r/docs/verification/a.md' } });
    expect(resolveDocArg(['node', 'sync-tests.js'], () => payload, '/r')).toBe('/r/docs/verification/a.md');
  });

  it('returns undefined for a truncated payload so the CLI fails loudly', () => {
    expect(resolveDocArg(['node', 'sync-tests.js'], () => '{"tool_input":')).toBeUndefined();
    expect(resolveDocArg(['node', 'sync-tests.js'], () => ' \n')).toBeUndefined();
  });
  it('returns undefined when no stdin payload is coming', () => {
    expect(resolveDocArg(['node', 'sync-tests.js'], () => undefined)).toBeUndefined();
  });
});

describe('readStdinWithin', () => {
  it('returns what the hook wrote once it closes stdin', async () => {
    const stream = new PassThrough();
    stream.end('{"tool_input":{}}');
    expect(await readStdinWithin(stream, 1000)).toBe('{"tool_input":{}}');
  });

  it('keeps waiting while a slow writer is still sending', async () => {
    const stream = new PassThrough();
    // Each gap (30ms) is inside the 50ms idle bound; the total (120ms) is not.
    const chunks = ['{"tool', '_input"', ':{', '}}'];
    chunks.forEach((c, i) => setTimeout(() => stream.write(c), 30 * i));
    setTimeout(() => stream.end(), 30 * chunks.length);
    expect(await readStdinWithin(stream, 50)).toBe('{"tool_input":{}}');
  });

  it('returns what was sent when the writer goes quiet without closing', async () => {
    const stream = new PassThrough();
    stream.write('{"tool_input":{}}');
    expect(await readStdinWithin(stream, 50)).toBe('{"tool_input":{}}');
  });

  it('gives up on a pipe that stays open without writing', async () => {
    expect(await readStdinWithin(new PassThrough(), 50)).toBeUndefined();
  });

  it('treats stdin closed with nothing sent as no payload', async () => {
    const stream = new PassThrough();
    stream.end();
    expect(await readStdinWithin(stream, 1000)).toBeUndefined();
  });

  it('never reads a terminal', async () => {
    const stream = Object.assign(new PassThrough(), { isTTY: true });
    expect(await readStdinWithin(stream, 10_000)).toBeUndefined();
  });

  it('CLI with no argument and a never-closing stdin exits 2 with usage instead of hanging', async () => {
    const script = fileURLToPath(new URL('../sync-tests.js', import.meta.url));
    const child = spawn(process.execPath, [script], { stdio: ['pipe', 'pipe', 'pipe'] });
    try {
      let stderr = '';
      child.stderr.on('data', d => { stderr += d; });
      const code = await new Promise(res => child.on('exit', res));
      expect(code).toBe(2);
      expect(stderr).toMatch(/Usage: node sync-tests\.js <verification-doc-path>/);
    } finally {
      child.kill();
    }
  }, 10_000);
});
