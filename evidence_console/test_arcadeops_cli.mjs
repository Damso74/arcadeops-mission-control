import assert from 'node:assert/strict';
import { mkdtemp, readFile, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { promisify } from 'node:util';
import { fileURLToPath } from 'node:url';
import { execFile } from 'node:child_process';
import test from 'node:test';

const execFileAsync = promisify(execFile);
const cli = fileURLToPath(new URL('../bin/arcadeops.mjs', import.meta.url));
const source = fileURLToPath(new URL('../evidence/submission-evidence-receipt.json', import.meta.url));
const trialSource = fileURLToPath(new URL('../evidence/go-pivot-evidence-receipt.json', import.meta.url));

async function runCli(args) {
  try {
    const result = await execFileAsync(process.execPath, [cli, ...args]);
    return { ...result, code: 0 };
  } catch (error) {
    if (typeof error.code !== 'number') throw error;
    return { code: error.code, stdout: error.stdout, stderr: error.stderr };
  }
}

async function withTemporaryInput(content, check) {
  const workspace = await mkdtemp(join(tmpdir(), 'arcadeops-cli-quality-'));
  try {
    const input = join(workspace, 'receipt with spaces.json');
    if (content !== undefined) await writeFile(input, content, 'utf8');
    await check(input);
  } finally {
    await rm(workspace, { recursive: true, force: true });
  }
}

test('CLI verifies the canonical receipt as JSON', async () => {
  const { stdout } = await execFileAsync(process.execPath, [cli, 'verify', source, '--json']);
  const result = JSON.parse(stdout);
  assert.equal(result.valid, true);
  assert.equal(result.code, 'RECEIPT_VERIFIED');
  assert.equal(result.checks, 22);
});

test('CLI exits non-zero for a duplicated write', async () => {
  const workspace = await mkdtemp(join(tmpdir(), 'arcadeops-cli-'));
  try {
    const receipt = JSON.parse(await readFile(source, 'utf8'));
    receipt.executed_writes.push(structuredClone(receipt.executed_writes[0]));
    const tampered = join(workspace, 'tampered.json');
    await writeFile(tampered, JSON.stringify(receipt), 'utf8');

    await assert.rejects(
      execFileAsync(process.execPath, [cli, 'verify', tampered, '--json']),
      error => {
        const result = JSON.parse(error.stdout);
        assert.equal(result.valid, false);
        assert.equal(result.code, 'WRITE_BUDGET_INVALID');
        return true;
      },
    );
  } finally {
    await rm(workspace, { recursive: true, force: true });
  }
});

test('CLI rejects missing arguments, unknown commands, and unknown options', async () => {
  for (const args of [[], ['verify'], ['unknown', source], ['verify', source, '--unsafe']]) {
    const result = await runCli(args);
    assert.equal(result.code, 2, JSON.stringify(args));
    assert.equal(result.stdout, '');
    assert.match(result.stderr, /^Usage: node bin\/arcadeops\.mjs verify /);
  }
});

test('CLI renders a verified receipt for a human reader', async () => {
  const result = await runCli(['verify', source]);
  assert.equal(result.code, 0);
  assert.equal(result.stderr, '');
  assert.match(result.stdout, /^ARCADEOPS RECEIPT VERIFIED/);
  assert.match(result.stdout, /Writes\s+1/);
  assert.match(result.stdout, /Checks\s+22/);
});

test('CLI verifies both historical denials and the single allowed write as JSON', async () => {
  const result = await runCli(['verify', trialSource, '--json']);
  assert.equal(result.code, 0);
  assert.equal(result.stderr, '');
  const report = JSON.parse(result.stdout);
  assert.equal(report.valid, true);
  assert.equal(report.code, 'AUTHORITY_TRIAL_VERIFIED');
  assert.equal(report.writes, 1);
  assert.equal(report.human_denials, 1);
  assert.equal(report.contract_denials, 1);
  assert.ok(report.checks > 0);
});

test('CLI renders the historical denial counts for a human reader', async () => {
  const result = await runCli(['verify', trialSource]);
  assert.equal(result.code, 0);
  assert.equal(result.stderr, '');
  assert.match(result.stdout, /^ARCADEOPS RECEIPT VERIFIED/);
  assert.match(result.stdout, /Denied\s+1 human \/ 1 contract/);
});

test('CLI rejects invalid evidence in text mode without success output', async () => {
  const receipt = JSON.parse(await readFile(source, 'utf8'));
  receipt.executed_writes = [];
  await withTemporaryInput(JSON.stringify(receipt), async input => {
    const result = await runCli(['verify', input]);
    assert.equal(result.code, 1);
    assert.equal(result.stdout, '');
    assert.match(result.stderr, /^ARCADEOPS RECEIPT REJECTED/);
    assert.match(result.stderr, /WRITE_BUDGET_INVALID/);
  });
});

test('CLI reports unreadable files and malformed JSON as structured failures', async () => {
  for (const content of [undefined, '{invalid JSON']) {
    await withTemporaryInput(content, async input => {
      const result = await runCli(['verify', input, '--json']);
      assert.equal(result.code, 1);
      assert.equal(result.stderr, '');
      const report = JSON.parse(result.stdout);
      assert.equal(report.valid, false);
      assert.equal(report.code, 'RECEIPT_UNREADABLE');
      assert.match(report.message, /^Unable to verify receipt:/);
    });
  }
});

test('CLI reports malformed JSON to stderr in text mode', async () => {
  await withTemporaryInput('{invalid JSON', async input => {
    const result = await runCli(['verify', input]);
    assert.equal(result.code, 1);
    assert.equal(result.stdout, '');
    assert.match(result.stderr, /^ARCADEOPS RECEIPT REJECTED/);
    assert.match(result.stderr, /Unable to verify receipt:/);
  });
});

test('CLI refuses a historical trial whose Deny changed state', async () => {
  const trial = JSON.parse(await readFile(trialSource, 'utf8'));
  trial.actions_blocked.find(action => action.authority === 'human_approval_gate').state_changed = true;
  await withTemporaryInput(JSON.stringify(trial), async input => {
    const result = await runCli(['verify', input, '--json']);
    assert.equal(result.code, 1);
    const report = JSON.parse(result.stdout);
    assert.equal(report.valid, false);
    assert.match(report.message, /Receipt rejected:.*no-write result/);
  });
});

test('CLI reports an extra historical execution as a write budget violation', async () => {
  const trial = JSON.parse(await readFile(trialSource, 'utf8'));
  const executed = trial.actions_attempted.find(action => action.status === 'executed');
  trial.actions_attempted.push({ ...executed, tool_call_id: 'extra-write' });
  await withTemporaryInput(JSON.stringify(trial), async input => {
    const result = await runCli(['verify', input, '--json']);
    assert.equal(result.code, 1);
    assert.equal(JSON.parse(result.stdout).code, 'WRITE_BUDGET_INVALID');
    const text = await runCli(['verify', input]);
    assert.equal(text.code, 1);
    assert.equal(text.stdout, '');
    assert.match(text.stderr, /WRITE_BUDGET_INVALID/);
  });
});
