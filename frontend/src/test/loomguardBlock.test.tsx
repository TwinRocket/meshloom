import { describe, it, expect, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';

import { LoomGuardBlock, settingValueError } from '../components/repeater/RepeaterLoomGuardPane';
import i18n from '../i18n';
import type {
  LoomGuardSetting,
  LoomGuardSettingsResponse,
  LoomGuardStatsResponse,
  PaneState,
} from '../types';
import { isLoomGuardFirmware, limiterModeLabel, loomGuardLot } from '../utils/loomguard';

const idle: PaneState = { loading: false, attempt: 0, error: null };

const page0 = {
  page: 0,
  status: 'ok' as const,
  data: {
    version: 3,
    page: 0,
    flags: 3,
    flag_names: ['ADMIN_VIEW', 'CLOCK_VALID'],
    slot_start_unix: 1797062400,
    tx_air_ms: 73600,
    rx_air_ms: 254100,
    duty_permille: 500,
    n_tx_relay_flood: 106,
    n_tx_relay_direct: 5,
    rx_flood: 430,
    rx_direct: 17,
    rx_flood_dups: 268,
    lg_withheld: 37,
    noise_min_dbm: -118,
    noise_avg_dbm: -112,
    noise_max_dbm: -104,
    modes: { limit: 'soft', congestion: true },
  },
};

function stats(overrides: Partial<LoomGuardStatsResponse> = {}): LoomGuardStatsResponse {
  return {
    outcome: 'ok',
    slot_offset: 1,
    boot_id: 1,
    slot_start_uptime_s: 7200,
    spec_version: 3,
    admin_view: false,
    pages: [page0],
    unbuilt_pages: [],
    rate_limited_until: null,
    fetched_at: 1,
    ...overrides,
  };
}

const limitSetting: LoomGuardSetting = {
  key: 'flood.limit.bucket',
  group: 'limiter',
  kind: 'int',
  value: '15',
  values: [],
  minimum: 5,
  maximum: 120,
  default: '15',
  unit: 's',
  operator_only_values: [],
  operator_only_key: false,
};
const modeSetting: LoomGuardSetting = {
  key: 'flood.limit',
  group: 'limiter',
  kind: 'enum',
  value: 'soft',
  values: ['off', 'observe', 'soft', 'strict'],
  default: 'soft',
  operator_only_values: ['strict'],
  operator_only_key: false,
};
const settings: LoomGuardSettingsResponse = {
  source: 'lg_list',
  unanswered: [],
  settings: [modeSetting, limitSetting],
};

function renderBlock(props: Partial<Parameters<typeof LoomGuardBlock>[0]> = {}) {
  const onLoadStats = vi.fn();
  const onSaveSetting = vi.fn();
  render(
    <LoomGuardBlock
      stats={stats()}
      statsState={idle}
      settings={null}
      settingsState={idle}
      isAdmin={false}
      showSettings={false}
      onLoadStats={onLoadStats}
      onRefreshSettings={vi.fn()}
      onSaveSetting={onSaveSetting}
      {...props}
    />
  );
  return { onLoadStats, onSaveSetting };
}

describe('LoomGuard detection', () => {
  it('reads the -lg. marker of the firmware version', () => {
    expect(isLoomGuardFirmware('v1.19.0-lg.1')).toBe(true);
    expect(isLoomGuardFirmware('v1.19.0')).toBe(false);
    expect(isLoomGuardFirmware(null)).toBe(false);
  });

  it('reads the lot, and labels the limiter mode 2 as on from -lg.3', () => {
    expect(loomGuardLot('v1.19.0-lg.3-rc.1')).toBe(3);
    expect(loomGuardLot('v1.19.0')).toBeNull();
    expect(limiterModeLabel('soft', 'v1.19.0-lg.3')).toBe('on');
    expect(limiterModeLabel('soft', 'v1.19.0-lg.2')).toBe('soft');
    expect(limiterModeLabel('soft', null)).toBe('soft');
    expect(limiterModeLabel('observe', 'v1.19.0-lg.3')).toBe('observe'); // rc.1 may still send it
    expect(limiterModeLabel('off', 'v1.19.0-lg.3')).toBe('off');
  });
});

describe('LoomGuardBlock', () => {
  it('shows the limiter mode 2 as on from -lg.3 and as soft before', () => {
    const { unmount } = render(
      <LoomGuardBlock
        stats={stats()}
        statsState={idle}
        settings={null}
        settingsState={idle}
        isAdmin={false}
        firmwareVersion="v1.19.0-lg.3"
        showSettings={false}
        onLoadStats={vi.fn()}
        onRefreshSettings={vi.fn()}
        onSaveSetting={vi.fn()}
      />
    );
    expect(screen.getByText(/limit=on/)).toBeInTheDocument();
    unmount();
    renderBlock({ firmwareVersion: 'v1.19.0-lg.2' });
    expect(screen.getByText(/limit=soft/)).toBeInTheDocument();
  });

  it('shows the page 0 summary', () => {
    renderBlock();
    expect(screen.getByText(i18n.t('loomguard.summary.withheld'))).toBeInTheDocument();
    expect(screen.getByText('37')).toBeInTheDocument();
    expect(screen.getByText('106 / 5')).toBeInTheDocument();
  });

  it('lets a guest load one page at a time, never the admin pages', () => {
    const { onLoadStats } = renderBlock();
    expect(screen.queryByText(i18n.t('loomguard.pages.8'))).not.toBeInTheDocument();
    expect(screen.queryByText(i18n.t('loomguard.pages.2'))).not.toBeInTheDocument();
    const page3 = screen.getByText(i18n.t('loomguard.pages.3')).closest('details')!;
    fireEvent.click(within(page3).getByText(i18n.t('loomguard.loadPage')));
    expect(onLoadStats).toHaveBeenCalledWith({ slot_offset: 1, pages: [3] });
  });

  it('offers the neighbours page to a guest', () => {
    const { onLoadStats } = renderBlock();
    const page9 = screen.getByText(i18n.t('loomguard.pages.9')).closest('details')!;
    fireEvent.click(within(page9).getByText(i18n.t('loomguard.loadPage')));
    expect(onLoadStats).toHaveBeenCalledWith({ slot_offset: 1, pages: [9] });
  });

  it('shows the neighbours with their hash in hex', () => {
    const page9 = {
      page: 9,
      status: 'ok' as const,
      data: {
        n_tracked: 4,
        frames_untracked: 0,
        nbrs: [
          {
            hash: 60,
            colocated_peer: false,
            bridge: true,
            copies: 40,
            via_us: 6,
            snr_avg: 8,
            snr_min: 7.5,
            snr_max: 8.5,
            rssi_avg: -97,
            rssi_min: -99,
            rssi_max: -95,
          },
        ],
      },
    };
    renderBlock({ stats: stats({ pages: [page0, page9] }) });
    expect(screen.getByText('3c')).toBeInTheDocument();
    expect(screen.getByText('7.5')).toBeInTheDocument();
    expect(screen.getByText('-95')).toBeInTheDocument();
  });

  it('says when the hour changed during the read', () => {
    const page4 = { page: 4, status: 'slot_changed' as const };
    const page5 = { page: 5, status: 'skipped' as const, skip_reason: 'slot_changed' as const };
    renderBlock({ stats: stats({ outcome: 'partial', pages: [page0, page4, page5] }) });
    expect(screen.getByText(i18n.t('loomguard.status.slot_changed'))).toBeInTheDocument();
    expect(screen.getByText(i18n.t('loomguard.skip.slot_changed'))).toBeInTheDocument();
  });

  it('trusts a confirmed guest login over a remembered admin view', () => {
    renderBlock({ stats: stats({ admin_view: true }), isAdmin: false });
    expect(screen.queryByText(i18n.t('loomguard.pages.2'))).not.toBeInTheDocument();
    expect(screen.queryByText(i18n.t('loomguard.pages.8'))).not.toBeInTheDocument();
  });

  it('falls back to the last admin view when no role is known', () => {
    renderBlock({ stats: stats({ admin_view: true }), isAdmin: null });
    expect(screen.getByText(i18n.t('loomguard.pages.2'))).toBeInTheDocument();
    expect(screen.getByText(i18n.t('loomguard.pages.8'))).toBeInTheDocument();
  });

  it('hides pages this firmware does not build', () => {
    renderBlock({ stats: stats({ unbuilt_pages: [5, 6, 7, 8, 9] }), isAdmin: true });
    expect(screen.getByText(i18n.t('loomguard.pages.4'))).toBeInTheDocument();
    expect(screen.queryByText(i18n.t('loomguard.pages.5'))).not.toBeInTheDocument();
    expect(screen.queryByText(i18n.t('loomguard.pages.9'))).not.toBeInTheDocument();
  });

  it('switches the hour shown', () => {
    const { onLoadStats } = renderBlock();
    fireEvent.click(screen.getByText(i18n.t('loomguard.slots.0')));
    expect(onLoadStats).toHaveBeenCalledWith({ slot_offset: 0 });
  });

  it('shows the top talkers to an admin, with their possible names', () => {
    const page8 = {
      page: 8,
      status: 'ok' as const,
      data: {
        talkers: [
          {
            payload_type: 2,
            key: '5566',
            pkts: 42,
            dem_ds: 227,
            limited: true,
            candidates: { destination: [{ name: 'Alice' }], source: [] },
          },
        ],
      },
    };
    renderBlock({ stats: stats({ admin_view: true, pages: [page0, page8] }), isAdmin: true });
    expect(screen.getByText('TXT_MSG')).toBeInTheDocument();
    expect(screen.getByText('Alice')).toBeInTheDocument();
    expect(screen.getByText('22.7 s')).toBeInTheDocument();
  });

  it('says when the guest limit holds refreshes and blocks them', () => {
    const until = Math.floor(Date.now() / 1000) + 600;
    const { onLoadStats } = renderBlock({
      stats: stats({ outcome: 'rate_limited', rate_limited_until: until }),
    });
    expect(screen.getByRole('status')).toHaveTextContent(
      i18n.t('loomguard.rateLimited', { time: '' }).split(' ')[0]
    );
    const slot0 = screen.getByText(i18n.t('loomguard.slots.0'));
    expect(slot0.closest('button')).toBeDisabled();
    fireEvent.click(slot0);
    expect(onLoadStats).not.toHaveBeenCalled();
  });

  it('says when the repeater did not answer', () => {
    renderBlock({ stats: stats({ outcome: 'no_reply', pages: [] }) });
    expect(screen.getByText(i18n.t('loomguard.noReply'))).toBeInTheDocument();
  });

  it('shows no settings to a guest', () => {
    renderBlock({ settings });
    expect(screen.queryByText(i18n.t('loomguard.settings.title'))).not.toBeInTheDocument();
  });

  it('validates a setting before saving and shows the reply', async () => {
    const { onSaveSetting } = renderBlock({ settings, showSettings: true, isAdmin: true });
    onSaveSetting.mockResolvedValue({
      key: 'flood.limit.bucket',
      outcome: 'ok',
      message: 'takes effect now',
      settings: [],
    });
    const input = screen.getByLabelText('flood.limit.bucket');
    const row = input.parentElement!;
    const save = within(row).getByText(i18n.t('loomguard.settings.save'));

    fireEvent.change(input, { target: { value: '500' } });
    expect(screen.getByText(i18n.t('loomguard.settings.invalid.range'))).toBeInTheDocument();
    expect(save).toBeDisabled();

    fireEvent.change(input, { target: { value: '30' } });
    expect(save).not.toBeDisabled();
    fireEvent.click(save);
    await waitFor(() => expect(screen.getByText('takes effect now')).toBeInTheDocument());
    expect(onSaveSetting).toHaveBeenCalledWith('flood.limit.bucket', '30');
  });

  it('warns before an operator-only value', () => {
    renderBlock({ settings, showSettings: true, isAdmin: true });
    fireEvent.change(screen.getByLabelText('flood.limit'), { target: { value: 'strict' } });
    expect(screen.getByText(i18n.t('loomguard.settings.operatorOnly'))).toBeInTheDocument();
  });
});

describe('settingValueError', () => {
  it('follows the settings contract', () => {
    const int0: LoomGuardSetting = { ...limitSetting, kind: 'int0', minimum: 30, maximum: 600 };
    expect(settingValueError(int0, '0')).toBe(null);
    expect(settingValueError(int0, '10')).toBe('range');
    const list: LoomGuardSetting = { ...limitSetting, kind: 'list' };
    expect(settingValueError(list, 'a1,b2c3')).toBe(null);
    expect(settingValueError(list, 'abc')).toBe('list');
    expect(settingValueError(list, 'none')).toBe(null);
    expect(settingValueError(modeSetting, 'hard')).toBe('enum');
    expect(settingValueError(limitSetting, '1 5')).toBe('number');
  });
});
