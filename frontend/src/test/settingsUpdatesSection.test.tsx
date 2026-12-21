import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { SettingsUpdatesSection } from '../components/settings/SettingsUpdatesSection';
import i18n from '../i18n';
import { updateErrorText, WINDOWS_INSTALLER_URL } from '../utils/updateError';
import type { OssUpdateJob, OssUpdateStatus } from '../types';

const idleJob: OssUpdateJob = {
  state: 'idle',
  phase: null,
  percent: null,
  error: null,
  started_at: null,
};

function status(overrides: Partial<OssUpdateStatus> = {}): OssUpdateStatus {
  return {
    current: '3.2.0',
    latest: '3.3.0',
    update_available: true,
    html_url: 'https://example.invalid/release',
    install_kind: 'package',
    apply_supported: true,
    auto_update: false,
    auto_update_window_start: '02:00',
    auto_update_window_end: '05:00',
    auto_update_weekdays: [0, 1, 2, 3, 4],
    checked_at: 1_700_000_000,
    tz_name: 'Europe/Paris',
    next_auto_apply_at: 1_700_086_400,
    job: idleJob,
    ...overrides,
  };
}

describe('SettingsUpdatesSection on Windows', () => {
  const installer = () => screen.queryByRole('link', { name: i18n.t('updates.windows.download') });

  it('updates from the page, with no Linux command', () => {
    render(
      <SettingsUpdatesSection updates={status({ install_kind: 'windows' })} onApply={vi.fn()} />
    );
    expect(screen.getByText(i18n.t('settings.updates.installKind.windows'))).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: i18n.t('settings.updates.installNow') })
    ).toBeEnabled();
    expect(installer()).toBeNull();
  });

  it('links the installer when the update program is missing', () => {
    const { container } = render(
      <SettingsUpdatesSection
        updates={status({ install_kind: 'windows', apply_supported: false })}
      />
    );
    expect(installer()).toHaveAttribute('href', WINDOWS_INSTALLER_URL);
    expect(container.textContent).not.toMatch(/apt-get|dnf|docker/i);
  });

  it.each([
    ['5.2.0-rc.1', '5.2.0-rc.2', false, 'download/5.2.0-rc.2'],
    ['5.2.0-rc.1', '5.1.1', false, 'download/5.2.0-rc.1'],
    ['5.2.0-rc.1', null, false, 'download/5.2.0-rc.1'],
    ['5.2.0-rc.1', '5.2.0', true, 'latest/download'],
    ['5.2.0', '5.3.0-rc.1', true, 'latest/download'],
  ])('on %s with %s published, links an installer that exists', (current, latest, reaches, at) => {
    const updates = { current, latest, stable_reaches_current: reaches, apply_supported: false };
    render(<SettingsUpdatesSection updates={status({ install_kind: 'windows', ...updates })} />);
    expect(installer()).toHaveAttribute(
      'href',
      `https://github.com/TwinRocket/meshloom/releases/${at}/Meshloom-Setup.exe`
    );
  });

  it.each([
    ['blocked_by_windows', 'blocked_by_windows'],
    ['not_available', 'not_available'],
    ['from_the_future', 'other'],
    [null, 'other'],
  ])('translates the failure %s', (code, key) => {
    const job = { ...idleJob, state: 'failed' as const, error: 'raw english detail', code };
    render(<SettingsUpdatesSection updates={status({ install_kind: 'windows', job })} />);
    expect(screen.getByText(i18n.t(`updates.error.${key}`))).toBeInTheDocument();
    expect(screen.queryByText(/raw english detail/)).toBeNull();
    expect(installer()).toBeInTheDocument();
  });

  it.each([
    ['installing', 'new_version_failed_trial', false],
    ['restarting', 'new_version_does_not_start', true],
  ] as const)('a version that does not start while %s: %s', (phase, key, repair) => {
    const code = 'new_version_does_not_start';
    const job = { ...idleJob, state: 'failed' as const, phase, error: 'raw', code };
    render(<SettingsUpdatesSection updates={status({ install_kind: 'windows', job })} />);
    expect(screen.getByText(i18n.t(`updates.error.${key}`))).toBeInTheDocument();
    // After a failed trial the old version runs: there is nothing to repair.
    expect(Boolean(installer())).toBe(repair);
  });

  it('keeps the text of the machine elsewhere', () => {
    const job = { ...idleJob, state: 'failed' as const, error: 'apt failed', code: 'too_soon' };
    render(<SettingsUpdatesSection updates={status({ job })} />);
    expect(screen.getByText('apt failed')).toBeInTheDocument();
    expect(installer()).toBeNull();
  });
});

describe('SettingsUpdatesSection', () => {
  it('renders status fields and check/install actions when apply is supported', () => {
    const onCheckNow = vi.fn();
    const onApply = vi.fn();
    render(<SettingsUpdatesSection updates={status()} onCheckNow={onCheckNow} onApply={onApply} />);

    expect(screen.getByText(i18n.t('settings.updates.status'))).toBeInTheDocument();
    expect(screen.getByText('v3.2.0')).toBeInTheDocument();
    expect(screen.getByText('v3.3.0')).toBeInTheDocument();
    expect(screen.getByText('Europe/Paris')).toBeInTheDocument();
    expect(screen.getByText(i18n.t('settings.updates.installKind.package'))).toBeInTheDocument();
    expect(screen.getByText(i18n.t('settings.updates.jobState.idle'))).toBeInTheDocument();
    expect(
      screen.getByText(i18n.t('settings.updates.nextAutoApply'), { exact: false })
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: i18n.t('settings.updates.checkNow') }));
    expect(onCheckNow).toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: i18n.t('settings.updates.installNow') }));
    expect(onApply).toHaveBeenCalled();
  });

  it('explains a hold in plain text, announces no install time and keeps the manual button', () => {
    const onApply = vi.fn();
    render(
      <SettingsUpdatesSection
        updates={status({
          auto_update: true,
          auto_update_held: true,
          next_auto_apply_at: 1_700_086_400,
          auto_update_hold_reason: {
            fr: '<b data-testid="injected">raison</b>',
            en: 'reason',
          },
        })}
        onApply={onApply}
      />
    );
    expect(screen.getByTestId('updates-hold-reason')).toHaveTextContent(
      '<b data-testid="injected">raison</b>'
    );
    expect(screen.queryByTestId('injected')).toBeNull();
    expect(
      screen.queryByText(i18n.t('settings.updates.nextAutoApply'), { exact: false })
    ).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: i18n.t('settings.updates.installNow') }));
    expect(onApply).toHaveBeenCalled();
  });

  it('uses the local text when a hold comes without a reason', () => {
    render(
      <SettingsUpdatesSection
        updates={status({ auto_update_held: true, auto_update_hold_reason: null })}
      />
    );
    expect(screen.getByTestId('updates-hold-reason')).toHaveTextContent(
      i18n.t('updates.holdFallback')
    );
  });

  it('puts the hold reason next to the install button, ahead of the automatic settings', () => {
    render(
      <SettingsUpdatesSection updates={status({ auto_update_held: true })} onApply={vi.fn()} />
    );
    const reason = screen.getByTestId('updates-hold-reason');
    const install = screen.getByRole('button', { name: i18n.t('settings.updates.installNow') });
    const auto = screen.getByLabelText(i18n.t('updates.autoUpdate'));
    expect(install.compareDocumentPosition(reason) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(reason.compareDocumentPosition(auto) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it('says when the last check got no answer', () => {
    const { rerender } = render(<SettingsUpdatesSection updates={status()} />);
    expect(screen.queryByTestId('updates-check-failed')).toBeNull();
    rerender(<SettingsUpdatesSection updates={status({ check_stale: true })} />);
    expect(screen.getByTestId('updates-check-failed')).toHaveTextContent(
      i18n.t('settings.updates.checkFailed')
    );
  });

  it('shows nothing about a hold when none applies', () => {
    render(<SettingsUpdatesSection updates={status()} />);
    expect(screen.queryByTestId('updates-hold-reason')).toBeNull();
  });

  it('shows a leftover job error only while an update is still available', () => {
    const failedJob: OssUpdateJob = {
      state: 'failed',
      phase: 'installing',
      percent: 80,
      error: 'See systemctl status meshloom-update.service',
      started_at: 1,
    };
    const { rerender } = render(<SettingsUpdatesSection updates={status({ job: failedJob })} />);
    expect(screen.getByText('See systemctl status meshloom-update.service')).toBeInTheDocument();

    rerender(
      <SettingsUpdatesSection
        updates={status({
          current: '3.3.0',
          latest: '3.3.0',
          update_available: false,
          job: failedJob,
        })}
      />
    );
    expect(
      screen.queryByText('See systemctl status meshloom-update.service')
    ).not.toBeInTheDocument();
  });

  it('hides install when no update is available', () => {
    render(
      <SettingsUpdatesSection
        updates={status({ update_available: false })}
        onCheckNow={vi.fn()}
        onApply={vi.fn()}
      />
    );

    expect(
      screen.queryByRole('button', { name: i18n.t('settings.updates.installNow') })
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: i18n.t('settings.updates.checkNow') })
    ).toBeInTheDocument();
  });

  it('patches auto-update, window, and weekdays', () => {
    const onPatchSettings = vi.fn();
    render(<SettingsUpdatesSection updates={status()} onPatchSettings={onPatchSettings} />);

    fireEvent.click(screen.getByRole('checkbox', { name: i18n.t('updates.autoUpdate') }));
    expect(onPatchSettings).toHaveBeenCalledWith({ auto_update: true });

    fireEvent.click(screen.getByRole('button', { name: i18n.t('settings.updates.weekday.5') }));
    expect(onPatchSettings).toHaveBeenCalledWith({ auto_update_weekdays: [0, 1, 2, 3, 4, 5] });

    const start = screen.getByLabelText(i18n.t('settings.updates.windowStart'));
    fireEvent.change(start, { target: { value: '03:15' } });
    fireEvent.blur(start);
    expect(onPatchSettings).toHaveBeenCalledWith({ auto_update_window_start: '03:15' });
  });

  it('shows Home Assistant help and no schedule when apply is unsupported on an addon', () => {
    render(
      <SettingsUpdatesSection
        updates={status({ apply_supported: false, install_kind: 'addon' })}
        onApply={vi.fn()}
      />
    );

    expect(screen.getByText(i18n.t('updates.addonManual'))).toBeInTheDocument();
    expect(screen.queryByText(i18n.t('updates.autoUpdate'))).not.toBeInTheDocument();
    expect(
      screen.queryByRole('button', { name: i18n.t('settings.updates.installNow') })
    ).not.toBeInTheDocument();
  });

  it('shows manual help and recipes for container/source installs', () => {
    render(
      <SettingsUpdatesSection
        updates={status({ apply_supported: false, install_kind: 'source' })}
        onOpenManualHelp={vi.fn()}
      />
    );

    expect(screen.getByText(i18n.t('updates.manual'))).toBeInTheDocument();
    expect(screen.getByText(i18n.t('updates.packagesTitle'))).toBeInTheDocument();
    expect(screen.getByText(i18n.t('updates.dockerTitle'))).toBeInTheDocument();
    expect(screen.queryByText(i18n.t('updates.autoUpdate'))).not.toBeInTheDocument();
  });

  it('asks compose installs on the old helper to re-run the installer', () => {
    const { rerender } = render(
      <SettingsUpdatesSection
        updates={status({ install_kind: 'compose', legacy_update_helper: true })}
      />
    );
    expect(screen.getByTestId('updates-legacy-helper')).toHaveTextContent(
      i18n.t('settings.updates.legacyHelper')
    );
    rerender(<SettingsUpdatesSection updates={status({ install_kind: 'compose' })} />);
    expect(screen.queryByTestId('updates-legacy-helper')).not.toBeInTheDocument();
  });

  it('says in plain words that the Docker disk is full', () => {
    const base = status({ install_kind: 'compose' });
    const failed = (code: 'disk_full' | null) => ({
      ...base,
      job: { ...base.job, state: 'failed' as const, error: 'the English detail', code },
    });
    expect(updateErrorText(failed('disk_full'), i18n.t)).toBe(
      i18n.t('updates.error.docker_disk_full')
    );
    expect(updateErrorText(failed(null), i18n.t)).toBe('the English detail');
  });

  it('says when a package install follows the pre-release channel', () => {
    const { rerender } = render(
      <SettingsUpdatesSection
        updates={status({
          install_kind: 'package',
          package_channel: 'testing',
          stable_reaches_current: true,
        })}
      />
    );
    expect(screen.getByTestId('updates-testing-channel')).toHaveTextContent(
      i18n.t('settings.updates.testingChannel')
    );
    rerender(
      <SettingsUpdatesSection
        updates={status({ install_kind: 'package', package_channel: 'stable' })}
      />
    );
    expect(screen.queryByTestId('updates-testing-channel')).not.toBeInTheDocument();
  });

  it('does not send a pre-release host to an older stable installer', () => {
    for (const stable of [false, undefined]) {
      const { unmount } = render(
        <SettingsUpdatesSection
          updates={status({
            current: '5.0.0-rc.5',
            latest: '4.18.3',
            update_available: false,
            install_kind: 'package',
            package_channel: 'testing',
            stable_reaches_current: stable,
          })}
        />
      );
      expect(screen.getByTestId('updates-testing-channel')).toHaveTextContent(
        i18n.t('settings.updates.testingChannelUntilFinal')
      );
      unmount();
    }
  });
});
