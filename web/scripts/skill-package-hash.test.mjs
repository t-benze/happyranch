import assert from 'node:assert/strict';
import test from 'node:test';
import { skillMdHash } from '../src/features/skills/skillMdHash.ts';

const skillMd = '---\nname: reference-guide\ndescription: Reference guidance\n---\nRead references/checklist.md.\n';
const reference = { path: 'references/checklist.md', content: '# Checklist\nReview 文本.\n' };

test('append-result identity matches the immutable artifact grammar and legacy hash', async () => {
  assert.equal(await skillMdHash(skillMd), '1d5150ae7cd8dea237471531633f9d56c887b0d10660da2b386e4559e471ef34');
  assert.equal(await skillMdHash(skillMd, []), '1d5150ae7cd8dea237471531633f9d56c887b0d10660da2b386e4559e471ef34');
  assert.equal(await skillMdHash(skillMd, [reference]), '71d1bdab25f2e8773da9a309d86bc1c56681ed223d8be885c832539364f4b086');
  const second = { path: 'references/A.txt', content: 'Context\t\r\n"\\\u2028' };
  assert.equal(await skillMdHash(skillMd, [reference, second]), await skillMdHash(skillMd, [second, reference]));
  assert.notEqual(await skillMdHash(skillMd, [reference]), await skillMdHash(skillMd, [{ ...reference, content: 'Changed' }]));
  assert.notEqual(await skillMdHash(skillMd, [reference]), await skillMdHash(skillMd, [{ ...reference, path: 'references/renamed.md' }]));
});
