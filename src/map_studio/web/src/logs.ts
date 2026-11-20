export const LOG_KEEP = 1000;

/** prev + lines, keeping only the newest `keep`. */
export function appendLogs(prev: string[], lines: string[], keep = LOG_KEEP): string[] {
  const all = prev.concat(lines);
  return all.length > keep ? all.slice(all.length - keep) : all;
}

const ERROR_LINE = /\[ERROR\]|\bERROR:|\b(fatal|exception|traceback)\b|exited with code/i;

/** Lines the log drawer shows in red. */
export const isErrorLine = (line: string) => ERROR_LINE.test(line);

/** Log lines that explain a failed launch: the failing launch's own last lines
 *  (its name starts proc.error, e.g. "driver exited with code 1"), else the lines
 *  just before the "[map_studio] ERROR:" line, else the tail. */
export function failureLines(error: string | null, logs: string[], n = 6): string[] {
  const name = error?.match(/^(\S+) exited with code/)?.[1];
  if (name) {
    const own = logs.filter((l) => l.startsWith(`[${name}] `));
    if (own.length) return own.slice(-n);
  }
  let at = -1;
  for (let i = logs.length - 1; i >= 0; i--) {
    if (logs[i].startsWith('[map_studio] ERROR:')) { at = i; break; }
  }
  if (at > 0) return logs.slice(Math.max(0, at - n), at);
  return logs.slice(-n);
}
