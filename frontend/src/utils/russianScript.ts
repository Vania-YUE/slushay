export interface ScriptStressParts {
  before: string;
  mark: string;
  after: string;
}

/**
 * Prepare Russian surface text for cursive handwriting display:
 * - Always normalizes to NFC (preserving й and ё intact) and strips combining acute accents (U+0301)
 *   so cursive glyphs do not break or misalign.
 * - Highlights the stressed vowel by color ONLY when dictionary-verified (`verified === true`)
 *   and the target vowel is not already `ё`/`Ё` (which inherently marks stress).
 */
export function splitStressForScript(
  surface: string,
  positions?: number[] | null,
  verified = false,
): ScriptStressParts {
  const s = surface.normalize('NFC');
  const plain = s.replace(/\u0301/g, '');
  if (!verified) {
    return { before: plain, mark: '', after: '' };
  }

  let idx = positions && positions.length > 0 ? positions[0] : undefined;
  if (idx == null) {
    const markPos = s.indexOf('\u0301');
    if (markPos > 0) {
      idx = s.slice(0, markPos).replace(/\u0301/g, '').length - 1;
    }
  }

  if (idx == null || idx < 0 || idx >= plain.length || /[ёЁ]/.test(plain[idx])) {
    return { before: plain, mark: '', after: '' };
  }

  return {
    before: plain.slice(0, idx),
    mark: plain[idx],
    after: plain.slice(idx + 1),
  };
}
