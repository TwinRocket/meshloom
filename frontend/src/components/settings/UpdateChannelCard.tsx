import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import type { OssUpdateChannel, OssUpdateStatus } from '../../types';
import { cn } from '../../lib/utils';
import { Button } from '../ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '../ui/dialog';
import { SettingsGroup, SettingsGroupHeader } from './settingsPrimitives';

const CHANNELS: readonly OssUpdateChannel[] = ['stable', 'beta'];

/** `5.2.0` for `5.2.0-rc.1`, null for anything that is not a release candidate. */
export function finalVersionOf(version: string | null | undefined): string | null {
  return /^v?(\d+\.\d+\.\d+)-rc\.\d+$/.exec(version ?? '')?.[1] ?? null;
}

/**
 * Stable or beta, the releases this machine follows. The machine holds the choice: the
 * radio shows what it reports, never what was clicked.
 */
export function UpdateChannelCard({
  updates,
  onChange,
  onOpenBackup,
  disabled = false,
}: {
  updates: OssUpdateStatus;
  onChange?: (channel: OssUpdateChannel) => void;
  /** Opens the full backup in Settings > Database. */
  onOpenBackup?: () => void;
  disabled?: boolean;
}) {
  const { t } = useTranslation();
  const [confirming, setConfirming] = useState(false);

  const channel = updates.update_channel ?? null;
  const supported = updates.channel_choice_supported === true;
  const change = updates.channel_change;
  const pending = change?.state === 'pending';
  const failed = change?.state === 'failed' ? change : null;
  // The machine's own text is English: on Windows only a known code is shown.
  const failedDetail =
    updates.install_kind === 'windows'
      ? failed?.code && t(`updates.error.${failed.code}`, { defaultValue: '' })
      : failed?.failure !== 'timeout' && failed?.message;
  const unconfirmed =
    channel === 'beta' && updates.beta_confirmed !== true && updates.auto_update === true;
  const finalVersion =
    channel === 'stable' && !updates.update_available ? finalVersionOf(updates.current) : null;

  return (
    <SettingsGroup id="settings-updates-channel">
      <SettingsGroupHeader
        id="settings-updates-channel"
        title={t('settings.updates.channel.title')}
        storedOn="host"
        instant={supported}
      />
      {supported ? (
        <>
          <div
            role="radiogroup"
            aria-labelledby="settings-updates-channel"
            className="grid gap-2 sm:grid-cols-2"
          >
            {CHANNELS.map((option) => (
              <label
                key={option}
                className={cn(
                  'flex cursor-pointer items-start gap-3 rounded-md border p-3',
                  channel === option ? 'border-primary bg-primary/5' : 'border-border/60',
                  (pending || disabled) && 'cursor-not-allowed opacity-60'
                )}
              >
                <input
                  type="radio"
                  name="updates-channel"
                  className="mt-0.5 accent-primary"
                  checked={channel === option}
                  disabled={pending || disabled || !onChange}
                  onChange={() => {
                    if (option === 'beta') setConfirming(true);
                    else onChange?.(option);
                  }}
                />
                <span className="min-w-0 space-y-0.5">
                  <span className="block text-sm font-medium">
                    {t(`settings.updates.channel.${option}`)}
                  </span>
                  <span className="block text-[0.8125rem] text-muted-foreground">
                    {t(`settings.updates.channel.${option}Help`)}
                  </span>
                </span>
              </label>
            ))}
          </div>
          {pending && change?.channel ? (
            <p role="status" className="text-[0.8125rem] text-muted-foreground">
              {t('settings.updates.channel.pending', {
                channel: t(`settings.updates.channel.${change.channel}`),
              })}
            </p>
          ) : null}
        </>
      ) : (
        <p data-testid="updates-channel-unavailable" className="text-[0.8125rem]">
          {channel ? (
            <span className="font-medium">{t(`settings.updates.channel.${channel}`)} · </span>
          ) : null}
          <span className="text-muted-foreground">
            {t(`settings.updates.channel.unavailable.${updates.channel_unavailable_reason}`, {
              defaultValue: t('settings.updates.channel.unavailable.unknown'),
            })}
          </span>
        </p>
      )}
      {failed ? (
        <p
          role="alert"
          data-testid="updates-channel-failed"
          className="wrap-break-word text-[0.8125rem] text-destructive"
        >
          {t(`settings.updates.channel.failed.${failed.failure ?? 'refused'}`)}
          {failedDetail ? ` ${failedDetail}` : null}
        </p>
      ) : null}
      {finalVersion && !pending ? (
        <p
          role="status"
          data-testid="updates-channel-waiting"
          className="text-[0.8125rem] text-muted-foreground"
        >
          {t('settings.updates.channel.staysOn', { current: updates.current, final: finalVersion })}
        </p>
      ) : null}
      {unconfirmed && !pending ? (
        <div
          role="status"
          data-testid="updates-channel-unconfirmed"
          className="flex flex-wrap items-center gap-3 rounded-md border border-warning/40 bg-warning/10 px-3 py-2 text-[0.8125rem] text-foreground"
        >
          <p className="min-w-0 flex-1 basis-48">{t('settings.updates.channel.unconfirmed')}</p>
          {supported && onChange ? (
            <Button
              type="button"
              size="sm"
              variant="outline"
              disabled={disabled}
              onClick={() => setConfirming(true)}
            >
              {t('settings.updates.channel.confirmBeta')}
            </Button>
          ) : null}
        </div>
      ) : null}

      <Dialog open={confirming} onOpenChange={setConfirming}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>{t('settings.updates.channel.dialogTitle')}</DialogTitle>
            <DialogDescription>{t('settings.updates.channel.dialogBody')}</DialogDescription>
          </DialogHeader>
          {onOpenBackup ? (
            <button
              type="button"
              className="justify-self-start text-left text-sm text-primary underline underline-offset-2"
              onClick={() => {
                setConfirming(false);
                onOpenBackup();
              }}
            >
              {t('settings.updates.channel.openBackup')}
            </button>
          ) : null}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => setConfirming(false)}>
              {t('settings.updates.channel.cancel')}
            </Button>
            <Button
              type="button"
              onClick={() => {
                setConfirming(false);
                onChange?.('beta');
              }}
            >
              {t('settings.updates.channel.dialogConfirm')}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </SettingsGroup>
  );
}
