function editDistance(a: string, b: string): number {
  const row = Array.from({ length: b.length + 1 }, (_, i) => i);
  for (let i = 1; i <= a.length; i += 1) {
    let prev = row[0];
    row[0] = i;
    for (let j = 1; j <= b.length; j += 1) {
      const next = row[j];
      row[j] = Math.min(row[j] + 1, row[j - 1] + 1, prev + (a[i - 1] === b[j - 1] ? 0 : 1));
      prev = next;
    }
  }
  return row[b.length];
}

/** 0 = starts with the text, 1 = contains it, 2 = a word is a small typo away, null = no match. */
export function searchRank(name: string, query: string): number | null {
  const n = name.toLowerCase();
  const q = query.trim().toLowerCase();
  if (!q) return null;
  if (n.startsWith(q)) return 0;
  if (n.includes(q)) return 1;
  if (q.length < 3) return null;
  const allowed = q.length > 6 ? 2 : 1;
  const hit = n
    .split(/[^a-z0-9]+/)
    .some((word) => word && editDistance(word.slice(0, q.length + 1), q) <= allowed);
  return hit ? 2 : null;
}
