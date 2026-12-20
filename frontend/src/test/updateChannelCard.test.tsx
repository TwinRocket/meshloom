import { act, fireEvent, render, renderHook, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { api } from '../api';
import { SettingsUpdatesSection } from '../components/settings/SettingsUpdatesSection';
import { finalVersionOf } from '../components/settings/UpdateChannelCard';
import {
  OSS_UPDATE_CHANNEL_POLL_MS,
  OSS_UPDATE_CHANNEL_SETTLE_MS,
  useOssUpdates,
} from '../hooks/useOssUpdates';
import i18n from '../i18n';
import type { OssUpdateChannelReason, OssUpdateStatus } from '../types';

const idle = { state: 'idle', channel: null, failure: null, message: null } as const;

function status(overrides: Partial<OssUpdateStatus> = {}): OssUpdateStatus {
  return {
    current: '5.1.0',
    latest: '5.1.0',
    update_available: false,
    html_url: null,
    install_kind: 'compose',
    apply_supported: true,
    auto_update: false,
    update_channel: 'stable',
    channel_choice_supported: true,
    channel_unavailable_reason: null,
    channel_change: idle,
    beta_confirmed: false,
    job: { state: 'idle', phase: null, percent: null, error: null, started_at: null },
    ...overrides,
  };
}

const tc = (key: string, options?: Record<string, string>) =>
  i18n.t(`settings.updates.channel.${key}`, options);
const stable = () => screen.getByRole('radio', { name: new RegExp(`^${tc('stable')}`) });
const beta = () => screen.getByRole('radio', { name: new RegExp(`^${tc('beta')}`) });

describe('the update channel choice', () => {
  it('asks once before the beta, with a link to the full backup', () => {
    const onChange = vi.fn();
    const onOpenBackup = vi.fn();
    render(
      <SettingsUpdatesSection
        updates={status()}
        onChangeChannel={onChange}
        onOpenBackup={onOpenBackup}
      />
    );
    expect(stable()).toBeChecked();

    fireEvent.click(beta());
    expect(screen.getByText(tc('dialogBody'))).toBeInTheDocument();
    expect(onChange).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: tc('openBackup') }));
    expect(onOpenBackup).toHaveBeenCalledOnce();
    expect(screen.queryByText(tc('dialogBody'))).toBeNull();
    expect(stable()).toBeChecked();

    fireEvent.click(beta());
    fireEvent.click(screen.getByRole('button', { name: tc('cancel') }));
    expect(onChange).not.toHaveBeenCalled();

    fireEvent.click(beta());
    fireEvent.click(screen.getByRole('button', { name: tc('dialogConfirm') }));
    expect(onChange).toHaveBeenCalledExactlyOnceWith('beta');
    // The machine has not answered yet.
    expect(stable()).toBeChecked();
  });

  it('goes back to stable without a question, and says what the machine stays on', () => {
    const onChange = vi.fn();
    const { rerender } = render(
      <SettingsUpdatesSection
        updates={status({ update_channel: 'beta', current: '5.2.0-rc.1', beta_confirmed: true })}
        onChangeChannel={onChange}
        onApply={vi.fn()}
      />
    );
    expect(screen.queryByTestId('updates-channel-waiting')).toBeNull();
    fireEvent.click(stable());
    expect(onChange).toHaveBeenCalledExactlyOnceWith('stable');

    rerender(
      <SettingsUpdatesSection updates={status({ current: '5.2.0-rc.1' })} onApply={vi.fn()} />
    );
    expect(screen.getByTestId('updates-channel-waiting')).toHaveTextContent(
      tc('staysOn', { current: '5.2.0-rc.1', final: '5.2.0' })
    );
    expect(
      screen.queryByRole('button', { name: i18n.t('settings.updates.installNow') })
    ).toBeNull();
  });

  it('waits for the machine, without an install button that works meanwhile', () => {
    render(
      <SettingsUpdatesSection
        updates={status({
          latest: '5.1.1',
          update_available: true,
          channel_change: { ...idle, state: 'pending', channel: 'beta' },
        })}
        onChangeChannel={vi.fn()}
        onApply={vi.fn()}
      />
    );
    expect(screen.getByText(tc('pending', { channel: tc('beta') }))).toBeInTheDocument();
    expect(beta()).toBeDisabled();
    expect(
      screen.getByRole('button', { name: i18n.t('settings.updates.installNow') })
    ).toBeDisabled();
  });

  it('translates what stopped a change on Windows', () => {
    const failed = (code: string | null) => (
      <SettingsUpdatesSection
        updates={status({
          install_kind: 'windows',
          channel_change: {
            state: 'failed',
            channel: 'beta',
            failure: 'start_failed',
            message: 'english detail',
            code,
          },
        })}
      />
    );
    const { rerender } = render(failed('updater_disabled'));
    expect(screen.getByTestId('updates-channel-failed').textContent).toBe(
      `${tc('failed.start_failed')} ${i18n.t('updates.error.updater_disabled')}`
    );
    rerender(failed(null));
    expect(screen.getByTestId('updates-channel-failed').textContent).toBe(
      tc('failed.start_failed')
    );
  });

  it('says why a change failed', () => {
    const failed = (failure: 'refused' | 'timeout', message: string) => (
      <SettingsUpdatesSection
        updates={status({ channel_change: { state: 'failed', channel: 'beta', failure, message } })}
        onChangeChannel={vi.fn()}
      />
    );
    const { rerender } = render(failed('refused', 'a reason of a newer helper'));
    expect(screen.getByTestId('updates-channel-failed')).toHaveTextContent(
      `${tc('failed.refused')} a reason of a newer helper`
    );
    rerender(failed('refused', 'an update is running; try again when it is finished'));
    expect(screen.getByTestId('updates-channel-failed').textContent).toBe(
      `${tc('failed.refused')} ${tc('refusal.updateRunning')}`
    );
    expect(beta()).toBeEnabled();
    rerender(failed('timeout', 'english hint'));
    expect(screen.getByTestId('updates-channel-failed').textContent).toBe(tc('failed.timeout'));
  });

  it('asks to confirm a beta that was not chosen here, only when updates are automatic', () => {
    const onChange = vi.fn();
    const onBeta = { update_channel: 'beta', auto_update: true } as const;
    const { rerender } = render(
      <SettingsUpdatesSection updates={status(onBeta)} onChangeChannel={onChange} />
    );
    expect(screen.getByTestId('updates-channel-unconfirmed')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: tc('confirmBeta') }));
    fireEvent.click(screen.getByRole('button', { name: tc('dialogConfirm') }));
    expect(onChange).toHaveBeenCalledExactlyOnceWith('beta');

    for (const other of [{ beta_confirmed: true }, { auto_update: false }]) {
      rerender(<SettingsUpdatesSection updates={status({ ...onBeta, ...other })} />);
      expect(screen.queryByTestId('updates-channel-unconfirmed')).toBeNull();
    }
  });

  it.each<OssUpdateChannelReason>([
    'install_kind',
    'helper_disabled',
    'helper_outdated',
    'armhf',
    'custom_source',
    'unsigned_source',
    'no_source',
    'unknown',
  ])('gives one reason and no choice: %s', (reason) => {
    render(
      <SettingsUpdatesSection
        updates={status({
          update_channel: null,
          channel_choice_supported: false,
          channel_unavailable_reason: reason,
        })}
      />
    );
    expect(screen.queryByRole('radio')).toBeNull();
    expect(i18n.exists(`settings.updates.channel.unavailable.${reason}`)).toBe(true);
    expect(screen.getByTestId('updates-channel-unavailable')).toHaveTextContent(
      tc(`unavailable.${reason}`)
    );
  });

  it('keeps the pre-release banner only where there is no choice', () => {
    const testing = {
      install_kind: 'package',
      package_channel: 'testing',
      update_channel: 'beta',
    } as const;
    const { rerender } = render(<SettingsUpdatesSection updates={status(testing)} />);
    expect(screen.queryByTestId('updates-testing-channel')).toBeNull();
    rerender(
      <SettingsUpdatesSection updates={status({ ...testing, channel_choice_supported: false })} />
    );
    expect(screen.getByTestId('updates-testing-channel')).toBeInTheDocument();
  });

  it('reads the final version of a release candidate only', () => {
    expect(finalVersionOf('5.2.0-rc.12')).toBe('5.2.0');
    expect(finalVersionOf('5.2.0')).toBeNull();
    expect(finalVersionOf(null)).toBeNull();
  });
});

describe('useOssUpdates, channel change', () => {
  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it('polls while the machine changes channel, then reads once more', async () => {
    const pending = status({ channel_change: { ...idle, state: 'pending', channel: 'beta' } });
    const get = vi.spyOn(api, 'getUpdates').mockResolvedValue(status());
    const change = vi.spyOn(api, 'changeUpdateChannel').mockResolvedValue(pending);
    const { result } = renderHook(() => useOssUpdates());
    await waitFor(() => expect(result.current.status?.update_channel).toBe('stable'));
    await act(() => result.current.setUpdateChannel('beta'));
    expect(change).toHaveBeenCalledWith('beta');

    get.mockClear().mockResolvedValue(status({ update_channel: 'beta', beta_confirmed: true }));
    await act(() => vi.advanceTimersByTimeAsync(OSS_UPDATE_CHANNEL_POLL_MS + 50));
    expect(result.current.status?.update_channel).toBe('beta');
    const settled = get.mock.calls.length;
    await act(() => vi.advanceTimersByTimeAsync(OSS_UPDATE_CHANNEL_SETTLE_MS + 50));
    expect(get.mock.calls.length).toBe(settled + 1);
    await act(() => vi.advanceTimersByTimeAsync(10 * OSS_UPDATE_CHANNEL_POLL_MS));
    expect(get.mock.calls.length).toBe(settled + 1);
  });

  it('keeps the known status when the request is refused', async () => {
    vi.spyOn(api, 'getUpdates').mockResolvedValue(status());
    vi.spyOn(api, 'changeUpdateChannel').mockRejectedValue(new Error('apply_in_progress'));
    const { result } = renderHook(() => useOssUpdates());
    await waitFor(() => expect(result.current.status).not.toBeNull());
    await act(() => result.current.setUpdateChannel('beta'));
    expect(result.current.status?.update_channel).toBe('stable');
  });
});
