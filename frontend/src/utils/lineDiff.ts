/**
 * Compute 1-based line numbers in `modified` that were added or changed compared to `original`.
 * Uses a bounded Myers/LCS DP so even 500-line LaTeX documents diff instantaneously in the browser.
 */
export function computeChangedLineNumbers(original: string, modified: string): number[] {
  const origLines = original.split(/\r?\n/);
  const modLines = modified.split(/\r?\n/);
  const n = origLines.length;
  const m = modLines.length;

  if (n === 0) {
    return modLines.map((_, idx) => idx + 1);
  }

  // Fallback simple line-set diff if a huge file exceeds DP budget
  if (n * m > 400_000) {
    const origSet = new Set(origLines.map((line) => line.trim()));
    const changed: number[] = [];
    for (let j = 0; j < m; j += 1) {
      if (modLines[j].trim() && !origSet.has(modLines[j].trim())) {
        changed.push(j + 1);
      }
    }
    return changed;
  }

  const dp = new Int32Array((n + 1) * (m + 1));
  const width = m + 1;

  for (let i = n - 1; i >= 0; i -= 1) {
    const rowOffset = i * width;
    const nextRowOffset = (i + 1) * width;
    for (let j = m - 1; j >= 0; j -= 1) {
      if (origLines[i] === modLines[j]) {
        dp[rowOffset + j] = 1 + dp[nextRowOffset + j + 1];
      } else {
        const down = dp[nextRowOffset + j];
        const right = dp[rowOffset + j + 1];
        dp[rowOffset + j] = down >= right ? down : right;
      }
    }
  }

  const changed: number[] = [];
  let i = 0;
  let j = 0;
  while (i < n && j < m) {
    if (origLines[i] === modLines[j]) {
      i += 1;
      j += 1;
    } else if (dp[(i + 1) * width + j] >= dp[i * width + (j + 1)]) {
      i += 1;
    } else {
      changed.push(j + 1);
      j += 1;
    }
  }
  while (j < m) {
    changed.push(j + 1);
    j += 1;
  }

  return changed;
}
