import type { TFunction } from 'i18next';

import type { OssUpdateStatus } from '../types';

/** The installer of the latest release. Its name never changes. */
export const WINDOWS_INSTALLER_URL =
  'https://github.com/TwinRocket/meshloom/releases/latest/download/Meshloom-Setup.exe';

/**
 * Why the last update failed. On Windows always a translated sentence: the machine sends a
 * code, and an unknown one gets a general message. Elsewhere the machine's own text.
 *
 * The Windows updater tries a new version while it installs it, before it stops the one that
 * runs: a version that does not start at that phase has changed nothing.
 */
export function updateErrorText(status: OssUpdateStatus, t: TFunction): string {
  if (status.install_kind === 'windows') {
    if (status.job.code === 'new_version_does_not_start' && status.job.phase === 'installing') {
      return t('updates.error.new_version_failed_trial');
    }
    return t(`updates.error.${status.job.code ?? 'other'}`, {
      defaultValue: t('updates.error.other'),
    });
  }
  return status.job.error || t('updates.failed');
}
