import { useTranslation } from 'react-i18next';
import { Button } from './ui/button';
import { LearnMoreLink } from './settings/LearnMoreLink';
import type { ServerLoginRole } from '../types';
import type { ServerLoginAttemptState, ServerLoginEntity } from '../utils/serverLoginState';
import { getServerLoginAttemptTone, isKnownNonAdminRole } from '../utils/serverLoginState';
import { cn } from '../lib/utils';

const ROLE_KEYS: Record<ServerLoginRole, string> = {
  admin: 'roleAdmin',
  read_write: 'roleReadWrite',
  read_only: 'roleReadOnly',
  guest: 'roleGuest',
  unknown: 'roleUnknown',
};

interface ServerLoginStatusBannerProps {
  attempt: ServerLoginAttemptState | null;
  loading: boolean;
  canRetryPassword: boolean;
  onRetryPassword: () => Promise<void> | void;
  onRetryBlank: () => Promise<void> | void;
  onReenterPassword: () => void;
  passwordRetryLabel?: string;
  blankRetryLabel?: string;
  /** Role of the current session (`null`: not known). Shown once a login is confirmed or resumed. */
  role?: ServerLoginRole | null;
  entity?: ServerLoginEntity;
}

export function ServerLoginStatusBanner({
  attempt,
  loading,
  canRetryPassword,
  onRetryPassword,
  onRetryBlank,
  onReenterPassword,
  passwordRetryLabel,
  blankRetryLabel,
  role = null,
  entity = 'repeater',
}: ServerLoginStatusBannerProps) {
  const { t } = useTranslation();
  const resolvedPasswordRetry = passwordRetryLabel ?? t('repeater.retryPassword');
  const resolvedBlankRetry = blankRetryLabel ?? t('repeater.retryExistingAccess');

  // A confirmed login stays visible: which access the server granted decides what
  // works (only an admin runs the CLI), and logging in again with another password
  // must always be one click away. No attempt recorded is how a session resumed
  // from this browser looks: say what is true, and offer the one action that
  // applies, logging in again.
  if (!attempt || attempt.outcome === 'confirmed') {
    // On a repeater a non-admin login leaves most panes empty, so it stands out
    // with a docs link. Reading a room as a guest is the normal case: plain line.
    const limited = entity === 'repeater' && isKnownNonAdminRole(role);
    const text =
      attempt || role
        ? t(`${entity}.${ROLE_KEYS[role ?? 'unknown']}`)
        : t('repeater.sessionResumed');
    return (
      <div
        className={cn(
          'flex flex-wrap items-center justify-between gap-2 rounded-md border px-4 py-2',
          limited ? 'border-warning/30 bg-warning/10' : 'border-border bg-muted/30'
        )}
        data-testid="server-login-role"
      >
        <p
          className={cn('text-[0.8125rem]', limited ? 'text-foreground' : 'text-muted-foreground')}
        >
          {text}
          {limited && (
            <>
              {' '}
              <LearnMoreLink page="deep/radio" />
            </>
          )}
        </p>
        <Button
          type="button"
          variant={limited ? 'default' : 'outline'}
          size="sm"
          onClick={onReenterPassword}
        >
          {t('repeater.logInAgain')}
        </Button>
      </div>
    );
  }

  const tone = getServerLoginAttemptTone(attempt);
  const toneClassName =
    tone === 'success'
      ? 'border-success/30 bg-success/10 text-success'
      : tone === 'warning'
        ? 'border-warning/30 bg-warning/10 text-warning'
        : tone === 'destructive'
          ? 'border-destructive/30 bg-destructive/10 text-destructive'
          : 'border-border bg-muted/40 text-foreground';

  return (
    <div className={cn('rounded-md border px-4 py-3', toneClassName)}>
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div className="min-w-0 space-y-1">
          <p className="text-sm font-medium">{attempt.summary}</p>
          {attempt.details && <p className="text-xs opacity-90">{attempt.details}</p>}
        </div>
        <div className="flex flex-wrap gap-2">
          <Button
            type="button"
            size="sm"
            onClick={() => void onRetryPassword()}
            disabled={loading || !canRetryPassword}
          >
            {resolvedPasswordRetry}
          </Button>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => void onRetryBlank()}
            disabled={loading}
          >
            {resolvedBlankRetry}
          </Button>
          <Button type="button" variant="ghost" size="sm" onClick={onReenterPassword}>
            {t('repeater.reenterPassword')}
          </Button>
        </div>
      </div>
    </div>
  );
}
