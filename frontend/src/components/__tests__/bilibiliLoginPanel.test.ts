import { describe, expect, it } from 'vitest';
import { encode } from 'uqr';
import { buildQrSvgPath } from '../BilibiliLoginPanel';

describe('BilibiliLoginPanel local QR generation', () => {
  it('encodes official Bilibili passport QR URLs into a non-empty SVG path locally', () => {
    const url = 'https://passport.bilibili.com/h5-app/passport/login/scan?navhide=1&qrcode_key=deadbeef1234567890abcdef12345678';
    const matrix = encode(url, { ecc: 'M', border: 2 });
    expect(matrix.size).toBeGreaterThan(25);
    const path = buildQrSvgPath(matrix.data);
    expect(path.startsWith('M')).toBe(true);
    expect(path.length).toBeGreaterThan(500);
  });
});
