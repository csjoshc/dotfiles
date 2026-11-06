import { randomUUID } from 'node:crypto';
import path from 'node:path';
import { assertSameTerminal, readActiveTerminal } from './terminal-context.mjs';

const MAX_LINES = 20000;
const MAX_BYTES = 4 * 1024 * 1024;

function workingDirectory(context) {
  if (context.cwdSource !== 'pty' || typeof context.cwd !== 'string' || !path.isAbsolute(context.cwd)) {
    throw new Error('The focused terminal has no verified current working directory; export refused.');
  }
  return context.cwd;
}

function retainedOutput(buffer) {
  if (!buffer || !Array.isArray(buffer.lines) || buffer.lines.some(line => typeof line !== 'string') ||
      !Array.isArray(buffer.wrapped) || buffer.wrapped.some(wrapped => typeof wrapped !== 'boolean') ||
      buffer.wrapped.length !== buffer.lines.length || buffer.buffer !== 'normal' ||
      buffer.historyComplete !== false ||
      ![buffer.retainedRows, buffer.returnedRows, buffer.startRow, buffer.endRowExclusive, buffer.bytes]
        .every(value => Number.isSafeInteger(value) && value >= 0) ||
      buffer.lines.length !== buffer.returnedRows || buffer.returnedRows > MAX_LINES ||
      buffer.endRowExclusive !== buffer.retainedRows ||
      buffer.endRowExclusive - buffer.startRow !== buffer.returnedRows ||
      buffer.complete !== (buffer.startRow === 0)) {
    throw new Error('Orca returned an inconsistent retained buffer.');
  }
  const observedBytes = buffer.lines.reduce((bytes, line) => bytes + Buffer.byteLength(line, 'utf8'), 0)
    + Math.max(0, buffer.lines.length - 1);
  if (observedBytes !== buffer.bytes || observedBytes > MAX_BYTES ||
      (buffer.returnedRows === 0 && buffer.retainedRows > 0)) {
    throw new Error('Native retained buffer exceeds or disagrees with its byte bound.');
  }
  const text = buffer.lines.map((line, index) =>
    `${index > 0 && !buffer.wrapped[index] ? '\n' : ''}${line}`).join('');
  return {
    text, lines: buffer.returnedRows, retainedRows: buffer.retainedRows,
    complete: buffer.complete, historyComplete: false, retainedOnly: true,
    bounded: !buffer.complete, startsMidLine: buffer.wrapped[0] === true,
  };
}

async function writeExport(fs, directory, text) {
  await fs.mkdir(directory, { recursive: true, mode: 0o700 });
  if (!(await fs.lstat(directory)).isDirectory()) {
    throw new Error('The handoff destination must be a real directory.');
  }
  for (let attempt = 0; attempt < 8; attempt++) {
    const filename = path.join(directory, `scrollback-${randomUUID()}.txt`);
    let file;
    try {
      file = await fs.open(filename, 'wx', 0o600);
    } catch (error) {
      if (error.code === 'EEXIST') continue;
      throw new Error('Could not create the scrollback export.');
    }
    try {
      await file.writeFile(text, 'utf8');
      await file.close();
    } catch {
      await file.close().catch(() => {});
      await fs.unlink(filename).catch(() => {});
      throw new Error('Could not finish writing scrollback; clipboard unchanged.');
    }
    return filename;
  }
  throw new Error('Could not allocate a unique scrollback filename.');
}

export async function exportScrollback(services) {
  const context = await readActiveTerminal(services);
  const cwd = workingDirectory(context);
  const capture = await services.host('terminal.readBuffer', {
    terminalId: context.terminalId, maxLines: MAX_LINES, maxBytes: MAX_BYTES,
  });
  assertSameTerminal(context, capture);
  if (workingDirectory(capture) !== cwd) throw new Error('Terminal working directory changed; retry the export.');
  const { text, ...output } = retainedOutput(capture.buffer);
  const gitRoot = await services.gitRoot(cwd);
  const root = gitRoot ?? services.home;
  if (typeof root !== 'string' || !path.isAbsolute(root)) {
    throw new Error('No absolute Git root or home directory available for export.');
  }
  if (gitRoot !== null && gitRoot !== undefined) await services.ensureHandoffIgnored(gitRoot);
  const filename = await writeExport(services.fs, path.join(root, '.handoff'), text);
  const description = `${output.lines} of ${output.retainedRows} retained rows`
    + `${output.bounded ? ' (bounded capture)' : ''}${output.startsMidLine ? ' (starts mid-line)' : ''}; not complete process history`;
  try {
    await services.copyText(filename);
  } catch {
    await services.notify(`Saved ${description}, but clipboard publication failed: ${filename}`);
    return { status: 'saved', path: filename, copied: false, ...output };
  }
  await services.notify(
    `Saved ${description}: ${filename}`,
  );
  return { status: 'saved', path: filename, copied: true, ...output };
}
