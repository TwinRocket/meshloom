import { useTranslation } from 'react-i18next';

import { WINDOWS_INSTALLER_URL } from '../utils/updateError';

/** The way to update by hand on Windows: run the latest installer. */
export function WindowsInstallerHelp() {
  const { t } = useTranslation();
  return (
    <p className="text-[0.8125rem] text-muted-foreground">
      {t('updates.windows.installer')}{' '}
      <a
        href={WINDOWS_INSTALLER_URL}
        target="_blank"
        rel="noopener noreferrer"
        className="text-primary underline underline-offset-2"
      >
        {t('updates.windows.download')}
      </a>
    </p>
  );
}
