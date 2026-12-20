import type { TFunction } from 'i18next';

import type { OssUpdateChannelChange } from '../types';

/**
 * The sentences a machine writes in `channel.json` when it refuses a channel change, and
 * their string under `settings.updates.channel.refusal`. They come from
 * `pkg/nfpm/set-channel`, `scripts/setup/helpers/compose-update` and
 * `updater/crates/core`; `channelRefusal.test.ts` reads the first two.
 */
const REFUSALS: readonly [RegExp, string][] = [
  [/^an update is running; try again when it is (?:finished|done)$/, 'updateRunning'],
  [/^the channel was changed too recently; try again in (?<seconds>\d+) s$/, 'tooSoon'],
  [/^the beta channel has no package for this architecture$/, 'noPackage'],
  [/^the Meshloom package source was not written by the installer$/, 'customSource'],
  [/^the Meshloom package source is not signature-checked$/, 'unsignedSource'],
  [/^no Meshloom package source on this machine$/, 'noSource'],
  [/^no valid MESHLOOM_IMAGE pin in \.env; re-run the installer$/, 'noImagePin'],
  [/^release key or gpgv missing; re-run the installer$/, 'noReleaseKey'],
  [/^this installation has no channel to choose$/, 'noChannel'],
  [/^the channel could not be changed$/, 'helperFailed'],
  [/^update failed \(exit \d+\)$/, 'helperFailed'],
];

/** Why the machine refused, translated; null for a sentence this version does not know. */
export function channelRefusalText(message: string | null | undefined, t: TFunction) {
  for (const [pattern, key] of REFUSALS) {
    const match = pattern.exec(message ?? '');
    if (match) return t(`settings.updates.channel.refusal.${key}`, { ...match.groups });
  }
  return null;
}

/**
 * What follows "The channel was not changed.", or null. The machine's own text is English:
 * Windows shows only what can be translated, the others show an unknown text as it is.
 */
export function channelFailureDetail(
  change: OssUpdateChannelChange,
  onWindows: boolean,
  t: TFunction
): string | null {
  if (change.failure === 'timeout') return null;
  const known = change.code && t(`updates.error.${change.code}`, { defaultValue: '' });
  return known || channelRefusalText(change.message, t) || (onWindows ? null : change.message);
}
