import { describe, expect, it } from 'vitest';
import { splitStressForScript } from '../russianScript';

describe('splitStressForScript', () => {
  it('strips U+0301 and highlights verified stressed vowel via stressPositions', () => {
    const res = splitStressForScript('иску\u0301сственного', [3], true);
    expect(res).toEqual({ before: 'иск', mark: 'у', after: 'сственного' });
    expect((res.before + res.mark + res.after).includes('\u0301')).toBe(false);
  });

  it('derives stressed vowel index from U+0301 when verified and positions are omitted', () => {
    const res = splitStressForScript('администра\u0301ция', undefined, true);
    expect(res).toEqual({ before: 'администр', mark: 'а', after: 'ция' });
  });

  it('preserves й and ё via NFC and does not double-highlight ё/Ё', () => {
    const withShortI = splitStressForScript('иску\u0301сственный', [3], true);
    expect(withShortI).toEqual({ before: 'иск', mark: 'у', after: 'сственный' });
    expect(withShortI.after.endsWith('й')).toBe(true);

    const withYo = splitStressForScript('ещё', [2], true);
    expect(withYo).toEqual({ before: 'ещё', mark: '', after: '' });

    // Even NFD input (е + combining diaeresis) must normalize back to NFC ё intact
    const nfdYo = splitStressForScript('ещ\u0435\u0308', [2], true);
    expect(nfdYo).toEqual({ before: 'ещё', mark: '', after: '' });

    const nfdShortI = splitStressForScript('мо\u0301\u0438\u0306', [1], true);
    expect(nfdShortI).toEqual({ before: 'м', mark: 'о', after: 'й' });
  });

  it('strips U+0301 but does not highlight when stress is not dictionary-verified', () => {
    const unverified = splitStressForScript('за\u0301мок', [1], false);
    expect(unverified).toEqual({ before: 'замок', mark: '', after: '' });

    const plainUnknown = splitStressForScript('неизвестное', undefined, false);
    expect(plainUnknown).toEqual({ before: 'неизвестное', mark: '', after: '' });
  });

  it('handles out-of-range positions and multi-word phrases safely', () => {
    expect(splitStressForScript('слово', [99], true)).toEqual({ before: 'слово', mark: '', after: '' });
    expect(splitStressForScript('слово', [-1], true)).toEqual({ before: 'слово', mark: '', after: '' });
    expect(splitStressForScript('доброе утро', undefined, false)).toEqual({
      before: 'доброе утро',
      mark: '',
      after: '',
    });
  });
});
