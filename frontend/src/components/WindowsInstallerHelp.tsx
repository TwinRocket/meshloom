import { useTranslation } from 'react-i18next';

import type { OssUpdateStatus } from '../types';
import { windowsInstallerUrl } from '../utils/updateError';

/** The way to update by hand on Windows: run the latest installer. */
export function WindowsInstallerHelp({ updates }: { updates: OssUpdateStatus }) {
  const { t } = useTranslation();
  return (
    <p className="text-[0.8125rem] text-muted-foreground">
      {t('updates.windows.installer')}{' '}
      <a
        href={windowsInstallerUrl(updates)}
        target="_blank"
        rel="noopener noreferrer"
        className="text-primary underline underline-offset-2"
      >
        {t('updates.windows.download')}
      </a>
    </p>
  );
}
