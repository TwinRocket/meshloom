// @vitest-environment node
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

import i18n from '../i18n';
import type { OssUpdateChannelChange } from '../types';
import { channelFailureDetail, channelRefusalText } from '../utils/channelRefusal';

const REPO = join(__dirname, '..', '..', '..');
const read = (path: string) => readFileSync(join(REPO, path), 'utf8');
const refusal = (key: string, options?: Record<string, string>) =>
  i18n.t(`settings.updates.channel.refusal.${key}`, options);

/** The sentences of `command "..."` in a shell script, its arithmetic replaced by a number. */
function sentences(script: string, command: string): string[] {
  const found = [...script.matchAll(new RegExp(`\\b${command} "(.*)"`, 'g'))];
  return found.map(([, text]) => text.replace(/\$\(\(.*\)\)/, '7'));
}

describe('why the machine refused a channel change', () => {
  it('translates every refusal of the package helper', () => {
    const source = read('updater/crates/linux/src/channel.rs');
    const refusals = [...source.matchAll(/\brefuse\(\s*(?:&format!\(\s*)?"(.*)"/g)];
    const all = refusals.map(([, text]) => text.replace('{left}', '7'));
    expect(all).toHaveLength(source.match(/\brefuse\(/g)?.length ?? 0);
    expect(all).toHaveLength(6);
    const failed = 'the channel could not be changed';
    expect(source).toContain(`const COULD_NOT_CHANGE: &str = "${failed}";`);
    all.push(failed);
    for (const text of all) expect(channelRefusalText(text, i18n.t), text).toBeTruthy();
  });

  it('translates every refusal of the Docker helper', () => {
    // Before the lock nothing is published; after the channel mode, it is about updates.
    const script = read('scripts/setup/helpers/compose-update');
    const start = script.indexOf('if ! flock -w');
    const channelPart = script.slice(start, script.indexOf('log "following the', start));
    const all = sentences(channelPart, 'fail');
    expect(all).toHaveLength(3);
    for (const text of [...all, 'update failed (exit 1)']) {
      expect(channelRefusalText(text, i18n.t), text).toBeTruthy();
    }
  });

  it('translates the refusals of the Windows updater', () => {
    for (const [file, text] of [
      ['store.rs', 'an update is running; try again when it is done'],
      ['run.rs', 'this installation has no channel to choose'],
    ]) {
      expect(read(`updater/crates/core/src/${file}`)).toContain(`"${text}"`);
      expect(channelRefusalText(text, i18n.t)).toBeTruthy();
    }
  });

  it('keeps the seconds, and knows no other sentence', () => {
    expect(
      channelRefusalText('the channel was changed too recently; try again in 4 s', i18n.t)
    ).toBe(refusal('tooSoon', { seconds: '4' }));
    expect(refusal('tooSoon', { seconds: '4' })).toContain('4 s');
    expect(channelRefusalText('an update is running; and more', i18n.t)).toBeNull();
    expect(channelRefusalText(null, i18n.t)).toBeNull();
  });

  it('shows an unknown text as it is, but not on Windows', () => {
    const change: OssUpdateChannelChange = {
      state: 'failed',
      channel: 'beta',
      failure: 'refused',
      message: 'from the future',
    };
    expect(channelFailureDetail(change, false, i18n.t)).toBe('from the future');
    expect(channelFailureDetail(change, true, i18n.t)).toBeNull();
    const known = { ...change, message: 'an update is running; try again when it is done' };
    expect(channelFailureDetail(known, true, i18n.t)).toBe(refusal('updateRunning'));
    expect(channelFailureDetail({ ...known, failure: 'timeout' }, false, i18n.t)).toBeNull();
  });
});
