import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { RadioScheduledRebootSettings } from '../components/settings/RadioScheduledRebootSettings';
import i18n from '../i18n';
import type { AppSettings } from '../types';

const settings = (enabled: boolean, time = '04:00') =>
  ({
    radio_scheduled_reboot_enabled: enabled,
    radio_scheduled_reboot_time: time,
  }) as unknown as AppSettings;

const timeInput = () =>
  screen.getByLabelText(i18n.t('settings.radio.scheduledReboot.time')) as HTMLInputElement;

describe('RadioScheduledRebootSettings', () => {
  it('is off by default, with the time locked until it is turned on', async () => {
    const onSave = vi.fn(async () => {});
    render(
      <RadioScheduledRebootSettings appSettings={{} as AppSettings} onSaveAppSettings={onSave} />
    );
    const box = screen.getByRole('checkbox', {
      name: i18n.t('settings.radio.scheduledReboot.label'),
    });
    expect(box).not.toBeChecked();
    expect(timeInput()).toBeDisabled();
    expect(timeInput().value).toBe('04:00');
    fireEvent.click(box);
    await waitFor(() =>
      expect(onSave).toHaveBeenCalledWith({ radio_scheduled_reboot_enabled: true })
    );
  });

  it('saves a new time on blur, and nothing when it did not change', async () => {
    const onSave = vi.fn(async () => {});
    render(
      <RadioScheduledRebootSettings appSettings={settings(true)} onSaveAppSettings={onSave} />
    );
    fireEvent.blur(timeInput());
    expect(onSave).not.toHaveBeenCalled();
    fireEvent.change(timeInput(), { target: { value: '05:30' } });
    fireEvent.blur(timeInput());
    await waitFor(() =>
      expect(onSave).toHaveBeenCalledWith({ radio_scheduled_reboot_time: '05:30' })
    );
  });

  it('puts the saved time back when the save fails', async () => {
    const onSave = vi.fn(async () => {
      throw new Error('nope');
    });
    render(
      <RadioScheduledRebootSettings
        appSettings={settings(true, '03:15')}
        onSaveAppSettings={onSave}
      />
    );
    fireEvent.change(timeInput(), { target: { value: '06:00' } });
    fireEvent.blur(timeInput());
    await waitFor(() => expect(timeInput().value).toBe('03:15'));
  });
});
