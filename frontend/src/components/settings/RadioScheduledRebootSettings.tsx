import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { AppSettings, AppSettingsUpdate } from '../../types';
import { Checkbox } from '../ui/checkbox';
import { Input } from '../ui/input';
import { Label } from '../ui/label';
import { toast } from '../ui/sonner';
import { LearnMoreLink } from './LearnMoreLink';
import { SettingsGroup, SettingsGroupHeader } from './settingsPrimitives';

const DEFAULT_TIME = '04:00';
const HHMM = /^([01]\d|2[0-3]):[0-5]\d$/;

/** Daily radio reboot at a fixed host-local time (`radio_scheduled_reboot_*`, off by default).
 * The backend sends it as a planned reboot (`reboot_reason: 'scheduled'`). */
export function RadioScheduledRebootSettings({
  appSettings,
  onSaveAppSettings,
}: {
  appSettings: AppSettings;
  onSaveAppSettings: (update: AppSettingsUpdate) => Promise<void>;
}) {
  const { t } = useTranslation();
  const enabled = appSettings.radio_scheduled_reboot_enabled ?? false;
  const savedTime = appSettings.radio_scheduled_reboot_time ?? DEFAULT_TIME;
  const [time, setTime] = useState(savedTime);
  const [seenTime, setSeenTime] = useState(savedTime);
  const [saving, setSaving] = useState(false);
  if (seenTime !== savedTime) {
    setSeenTime(savedTime);
    setTime(savedTime);
  }

  const save = async (update: AppSettingsUpdate) => {
    setSaving(true);
    try {
      await onSaveAppSettings(update);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : t('settings.radio.saveFailed'));
      setTime(savedTime);
    } finally {
      setSaving(false);
    }
  };

  const commitTime = () => {
    if (time === savedTime) return;
    if (!HHMM.test(time)) {
      setTime(savedTime);
      return;
    }
    void save({ radio_scheduled_reboot_time: time });
  };

  return (
    <SettingsGroup id="radio-scheduled-reboot">
      <SettingsGroupHeader
        id="radio-scheduled-reboot"
        title={t('settings.radio.scheduledReboot.title')}
        storedOn="server"
      />
      <div className="flex items-start gap-3 rounded-md border border-border/60 p-3">
        <Checkbox
          id="radio-scheduled-reboot-enabled"
          aria-describedby="radio-scheduled-reboot-help"
          checked={enabled}
          disabled={saving}
          onCheckedChange={(checked) =>
            void save({ radio_scheduled_reboot_enabled: checked === true })
          }
          className="mt-0.5"
        />
        <div className="space-y-2">
          <Label htmlFor="radio-scheduled-reboot-enabled">
            {t('settings.radio.scheduledReboot.label')}
          </Label>
          <p
            id="radio-scheduled-reboot-help"
            className="max-w-prose text-[0.8125rem] text-muted-foreground"
          >
            {t('settings.radio.scheduledReboot.help')} <LearnMoreLink page="deep/radio" />
          </p>
          <div className="flex items-center gap-2">
            <Label htmlFor="radio-scheduled-reboot-time">
              {t('settings.radio.scheduledReboot.time')}
            </Label>
            <Input
              id="radio-scheduled-reboot-time"
              type="time"
              className="w-32"
              value={time}
              disabled={saving || !enabled}
              onChange={(event) => setTime(event.target.value)}
              onBlur={commitTime}
            />
          </div>
        </div>
      </div>
    </SettingsGroup>
  );
}
