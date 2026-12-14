/**
 * Shared golden vectors for the hashtag key and channel-hash byte (issue #51).
 *
 * Provenance: tests/fixtures/community_golden_vectors.json at the repo root is a
 * byte-for-byte copy of the golden vectors of the Community API contract (vectors
 * version 1), sha256
 * 1bc6753da06526421a2841456dcec2f6dc7c18771a98acf585fc07308a3ad155.
 * Never edit the copy to make a test pass: a failure is a divergence to report.
 *
 * The frontend has no packet-hash implementation (it shows the backend's
 * `packet_hash`), so only the hashtag family applies here.
 */
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { describe, expect, it } from 'vitest';

import { deriveChannelHashByte, deriveHashtagKeyHex } from '../utils/hashtagKey';

const VECTORS_PATH = join(
  __dirname,
  '..',
  '..',
  '..',
  'tests',
  'fixtures',
  'community_golden_vectors.json'
);
const VECTORS_SHA256 = '1bc6753da06526421a2841456dcec2f6dc7c18771a98acf585fc07308a3ad155';

interface HashtagCase {
  id: string;
  input: string;
  hashed_text: string;
  key_hex: string;
  hash_byte: string;
}

const raw = readFileSync(VECTORS_PATH);
const vectors = JSON.parse(raw.toString('utf8')) as {
  version: number;
  hashtag: { cases: HashtagCase[] };
};

describe('community golden vectors', () => {
  it('is an unedited copy', () => {
    expect(createHash('sha256').update(raw).digest('hex')).toBe(VECTORS_SHA256);
    expect(vectors.version).toBe(1);
  });

  it.each(vectors.hashtag.cases.map((c) => [c.id, c] as const))('hashtag %s', (_id, c) => {
    const key = deriveHashtagKeyHex(c.input);
    expect(key).toBe(c.key_hex);
    expect(deriveChannelHashByte(key)).toBe(c.hash_byte);
  });
});
