import { describe, it, expect, afterEach } from 'vitest';
import { execFileSync } from 'node:child_process';
import { readFileSync, existsSync, statSync } from 'node:fs';
import { mkdir, mkdtemp, rm, writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { tmpdir } from 'node:os';
import { fileURLToPath } from 'node:url';
import { checkSpecArtifacts } from '../verify-pipeline.js';

const read = (p) => readFileSync(fileURLToPath(new URL(`../../${p}`, import.meta.url)), 'utf8');

// What the model copies into generated specs: the code blocks of this section.
const section = read('SKILL.md').split('### Storage-state strategy')[1].split('### CI proof run')[0];
const generated = [...section.matchAll(/```typescript\n([\s\S]*?)```/g)].map((m) => m[1]).join('\n');

describe('storage-state generated code', () => {
  it('passes the path to Playwright and skips with a reason when it is unset', () => {
    expect(generated).toContain('process.env.VERIFICATION_STORAGE_STATE');
    expect(generated).toContain('test.skip(!STORAGE_STATE, STORAGE_STATE_SKIP)');
    expect(generated).toContain('test.use({ storageState: STORAGE_STATE })');
  });

  it('never reads, logs or attaches the state file', () => {
    expect(generated).not.toMatch(/console\.|process\.std(out|err)|readFile|createReadStream|require\(|['"](node:)?fs(\/promises)?['"]|\.json['"]|\.attach\(/);
  });
});

describe('CI proof templates', () => {
  const workflow = read('templates/ci/verification-proof.yml');
  const script = workflow
    .split('        run: |\n')[1]
    .split('\n      - ')[0]
    .replace(/^ {10}/gm, '');
  const canary = '{"cookies":[{"value":"canary-session-value"}]}';
  let dir;

  afterEach(async () => {
    if (dir) await rm(dir, { recursive: true, force: true });
  });

  const restore = async (env, helper) => {
    dir = await mkdtemp(join(tmpdir(), 'state-'));
    if (helper) {
      await mkdir(join(dir, 'tests/verification-playwright/helpers'), { recursive: true });
      await writeFile(join(dir, 'tests/verification-playwright/helpers/auth.ts'), helper);
    }
    const output = execFileSync('bash', ['-eo', 'pipefail', '-c', script], {
      encoding: 'utf8',
      stdio: 'pipe',
      cwd: dir,
      env: { PATH: process.env.PATH, RUNNER_TEMP: dir, GITHUB_ENV: join(dir, 'env'), ...env },
    });
    return { output, file: join(dir, 'storage-state.json'), envFile: join(dir, 'env') };
  };

  it('writes the state owner-only, exports just its path, prints nothing', async () => {
    const { output, file, envFile } = await restore({ STATE_JSON: canary, REPO_VISIBILITY: 'private' });
    expect(output).toBe('');
    expect(readFileSync(file, 'utf8')).toBe(canary);
    expect(statSync(file).mode & 0o777).toBe(0o600);
    expect(readFileSync(envFile, 'utf8')).toBe(`VERIFICATION_STORAGE_STATE=${file}\n`);
  });

  it.each(['public', 'internal', ''])('fails and restores nothing when visibility is "%s"', async (visibility) => {
    const error = await restore({ STATE_JSON: canary, REPO_VISIBILITY: visibility }).catch((e) => e);
    expect(error.stdout).toContain('::error::');
    expect(`${error.stdout}${error.stderr}`).not.toContain('canary');
    expect(existsSync(join(dir, 'storage-state.json'))).toBe(false);
    expect(existsSync(join(dir, 'env'))).toBe(false);
  });

  it.each([
    ['there are no helpers', undefined],
    ['only per-role variables are read', 'process.env.VERIFICATION_STORAGE_STATE_ADMIN'],
  ])('warns and restores nothing when the secret is unset and %s', async (_, helper) => {
    const { output, file, envFile } = await restore({ STATE_JSON: '', REPO_VISIBILITY: 'private' }, helper);
    expect(output).toContain('::warning::');
    expect(existsSync(file)).toBe(false);
    expect(existsSync(envFile)).toBe(false);
  });

  it('fails on a malformed secret without quoting it', async () => {
    const error = await restore({ STATE_JSON: 'canary-session-value', REPO_VISIBILITY: 'private' }).catch((e) => e);
    const output = `${error.stdout}${error.stderr}`;
    expect(output).toContain('::error::');
    expect(output).not.toContain('canary');
    expect(existsSync(join(dir, 'env'))).toBe(false);
  });

  it.each([
    ['the documented helper', generated],
    ['bracket access', "process.env['VERIFICATION_STORAGE_STATE']"],
  ])('fails a private run that needs an unset secret: %s', async (_, helper) => {
    const error = await restore({ STATE_JSON: '', REPO_VISIBILITY: 'private' }, helper).catch((e) => e);
    expect(error.stdout).toContain('::error::');
  });

  it('traces every test and uploads only the traces, from private repositories', () => {
    expect(workflow).toContain("if: ${{ !cancelled() && github.event.repository.visibility == 'private' }}");
    expect(read('templates/ci/playwright.ci.config.ts')).toContain("trace: 'on'");
    expect(workflow).toContain('runs-on: ubuntu-latest');
    expect(workflow.match(/^\s+path: (.*)$/m)[1]).toBe('tests/verification-playwright/test-results/**/trace.zip');
  });
});

describe('generated spec gate, other helpers', () => {
  let dir;

  afterEach(async () => {
    await rm(dir, { recursive: true, force: true });
  });

  it('finds the strategy and leaks in any helper file', async () => {
    dir = await mkdtemp(join(tmpdir(), 'gate-'));
    await mkdir(join(dir, 'tests/verification-playwright/helpers'), { recursive: true });
    await writeFile(join(dir, 'tests/verification-playwright/helpers/session.js'), 'const STORAGE_STATE = process.env.VERIFICATION_STORAGE_STATE;\nconsole.log(STORAGE_STATE);');
    const results = await checkSpecArtifacts({ items: {} }, dir);
    expect(results.map((r) => r.status)).toEqual(['fail']);
  });

  it('checks tool-call tokens in auth.ts but not in other helpers', async () => {
    dir = await mkdtemp(join(tmpdir(), 'gate-'));
    await mkdir(join(dir, 'tests/verification-playwright/helpers'), { recursive: true });
    for (const name of ['auth.ts', 'soap.ts']) {
      await writeFile(join(dir, 'tests/verification-playwright/helpers', name), '<parameter name="a">');
    }
    const results = await checkSpecArtifacts({ items: {} }, dir);
    expect(results.map((r) => [r.file.split('/').pop(), r.status]).sort()).toEqual([['auth.ts', 'fail'], ['soap.ts', 'pass']]);
  });
});

describe('generated spec gate', () => {
  let dir;

  afterEach(async () => {
    await rm(dir, { recursive: true, force: true });
  });

  it.each([
    ['accepts the documented code', generated, 'pass'],
    ['rejects a logged path', 'console.log(STORAGE_STATE);', 'fail'],
    ['rejects a read file', 'const s = readFileSync(process.env.VERIFICATION_STORAGE_STATE);', 'fail'],
    ['rejects an attached file', "await test.info().attach('s', { path: STORAGE_STATE });", 'fail'],
    ['rejects a required file', 'const s = require(STORAGE_STATE);', 'fail'],
    ['rejects a resolved require', 'require(path.resolve(STORAGE_STATE));', 'fail'],
    ['rejects code after a comment', '/* x */ console.log(STORAGE_STATE);', 'fail'],
    ['accepts a logged role skip reason', 'console.log(STORAGE_STATE_ADMIN_SKIP);', 'pass'],
    ['accepts a one-line block comment', '/** Path only: never readFile STORAGE_STATE. */', 'pass'],
    ['accepts a warning comment', '// never console.log STORAGE_STATE', 'pass'],
    ['accepts a logged skip reason', 'console.warn(STORAGE_STATE_SKIP);', 'pass'],
    ['accepts a required helper', "const { STORAGE_STATE } = require('../helpers/auth');", 'pass'],
    ['ignores projects on another strategy', 'console.log(STORAGE_STATE);', 'pass', ''],
  ])('%s', async (_, code, status, helper = 'process.env.VERIFICATION_STORAGE_STATE') => {
    dir = await mkdtemp(join(tmpdir(), 'gate-'));
    await mkdir(join(dir, 'tests/verification-playwright/helpers'), { recursive: true });
    await writeFile(join(dir, 'tests/verification-playwright/helpers/auth.ts'), helper);
    await writeFile(join(dir, 'a.spec.ts'), code);
    const [result] = await checkSpecArtifacts({ items: { A: { spec_file: 'a.spec.ts' } } }, dir);
    expect(result.status).toBe(status);
  });
});
