import type { TFunction } from 'i18next';

import type { OssUpdateStatus } from '../types';

const RELEASES = 'https://github.com/TwinRocket/meshloom/releases';

/** The installer of the latest final release. Its name never changes. */
export const WINDOWS_INSTALLER_URL = `${RELEASES}/latest/download/Meshloom-Setup.exe`;

const isCandidate = (version: string | null) => /-rc\.\d+$/.test(version ?? '');

/**
 * The installer to run by hand. While this computer is on a candidate that no final release
 * has caught up with, the candidate's own: the final one is older, or has none for Windows.
 */
export function windowsInstallerUrl(status: OssUpdateStatus): string {
  if (status.stable_reaches_current !== false || !isCandidate(status.current)) {
    return WINDOWS_INSTALLER_URL;
  }
  const version = isCandidate(status.latest) ? status.latest : status.current;
  return `${RELEASES}/download/${version}/Meshloom-Setup.exe`;
}

/**
 * The Windows updater tries a new version while it installs it, before it stops the one that
 * runs: a version that does not start at that phase has changed nothing. The installer would
 * try the same version again, so it is no help.
 */
export function failedItsTrial(status: OssUpdateStatus): boolean {
  const { state, code, phase } = status.job;
  return state === 'failed' && code === 'new_version_does_not_start' && phase === 'installing';
}

/**
 * Why the last update failed. On Windows always a translated sentence: the machine sends a
 * code, and an unknown one gets a general message. Elsewhere the machine's own text, but
 * for a full Docker disk, which Meshloom checks itself.
 */
export function updateErrorText(status: OssUpdateStatus, t: TFunction): string {
  if (status.install_kind === 'windows') {
    if (failedItsTrial(status)) {
      return t('updates.error.new_version_failed_trial');
    }
    return t(`updates.error.${status.job.code ?? 'other'}`, {
      defaultValue: t('updates.error.other'),
    });
  }
  if (status.install_kind === 'compose' && status.job.code === 'disk_full') {
    return t('updates.error.docker_disk_full');
  }
  return status.job.error || t('updates.failed');
}
