import { describe, it, expect, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';

import { LoomGuardBlock } from '../components/repeater/RepeaterLoomGuardPane';
import { settingValueError } from '../components/repeater/RepeaterLoomGuardSettingsPane';
import i18n from '../i18n';
import type {
  LoomGuardSetting,
  LoomGuardSettingsResponse,
  LoomGuardStatsResponse,
  PaneState,
} from '../types';
import {
  isLoomGuardFirmware,
  limiterModeLabel,
  loomGuardLot,
  measuresOtherRepeaters,
  refusesManagement,
} from '../utils/loomguard';
import { formatSeconds, formatShare, readOverview, verdictOf } from '../utils/loomguardStats';
import vectors from '../../../tests/fixtures/lg_stats_v3_vectors.json';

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
    slot_len_s: 3600,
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
    feature_names: ['powersaving'],
    modes: { limit: 'soft', congestion: true },
  },
};

/** A read that just came in: its pages with data are also those of the hour kept. */
function stats(overrides: Partial<LoomGuardStatsResponse> = {}): LoomGuardStatsResponse {
  const now = Math.floor(Date.now() / 1000);
  const pages = (overrides.pages ?? [page0]).filter((page) => page.status === 'ok');
  const hour = {
    boot_id: 1,
    slot_start_uptime_s: 7200,
    pages: pages.map((page) => ({
      fetched_at: now,
      ...page,
      data: { slot_offset: 1, ...page.data },
    })),
  };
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
    hours: pages.length > 0 ? [hour] : [],
    fetched_at: now,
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
  const { unmount } = render(
    <LoomGuardBlock
      stats={stats()}
      statsState={idle}
      settings={null}
      settingsState={idle}
      isAdmin={false}
      showSettings={false}
      onLoadStats={onLoadStats}
      onSelectHour={vi.fn()}
      onRefreshSettings={vi.fn()}
      onSaveSetting={onSaveSetting}
      {...props}
    />
  );
  return { onLoadStats, onSaveSetting, unmount };
}

type Vector = { name: string; decoded?: Record<string, unknown> };

/** A page of the firmware's own golden vectors. */
function vectorPage(name: string) {
  const data = (vectors.vectors as unknown as Vector[]).find((v) => v.name === name)!.decoded!;
  return { page: data.page as number, status: 'ok' as const, data };
}

const section = (key: string) => i18n.t(`loomguard.sections.${key}`);
const detailsOf = (key: string) => screen.getByText(section(key)).closest('details')!;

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
  it('says in words what the limiter does, 2 meaning on from -lg.3', () => {
    const pages = [page0, vectorPage('page5')];
    const { unmount } = renderBlock({
      stats: stats({ pages }),
      firmwareVersion: 'v1.19.0-lg.3',
    });
    expect(screen.getByText(i18n.t('loomguard.limiter.mode.on'))).toBeInTheDocument();
    unmount();
    renderBlock({ stats: stats({ pages }), firmwareVersion: 'v1.19.0-lg.2' });
    expect(screen.getByText(i18n.t('loomguard.limiter.mode.soft'))).toBeInTheDocument();
  });

  it('says when direct messages are never refused', () => {
    const exempt = { ...page0, data: { ...page0.data, lg_modes: 0x0242 } };
    renderBlock({
      stats: stats({ pages: [exempt, vectorPage('page5')] }),
      firmwareVersion: 'v1.19.0-lg.3-rc.5',
    });
    expect(screen.getByText(i18n.t('loomguard.limiter.mode.onExceptDirect'))).toBeInTheDocument();
  });

  it('opens on a plain summary', () => {
    renderBlock();
    expect(screen.getByText(i18n.t('loomguard.verdict.healthy'))).toBeInTheDocument();
    const refused = screen.getByText(i18n.t('loomguard.tiles.refused')).parentElement!;
    expect(within(refused).getByText('37')).toBeInTheDocument();
    const relayed = screen.getByText(i18n.t('loomguard.tiles.relayed')).parentElement!;
    expect(within(relayed).getByText('111')).toBeInTheDocument();
  });

  it('never shows a field name nor a bare type number', () => {
    const names = [
      'page0_v3',
      'page1',
      'page2_admin',
      'page3',
      'page4',
      'page5',
      'page6',
      'page7',
      'page8_admin',
      'page9',
    ];
    renderBlock({
      stats: stats({ admin_view: true, pages: names.map(vectorPage) }),
      isAdmin: true,
      firmwareVersion: 'v1.19.0-lg.2',
    });
    const text = screen.getByTestId('loomguard-block').textContent!;
    expect(text).not.toMatch(/[a-z]+_[a-z]+/i);
    expect(text).not.toMatch(/loomguard\./);
    expect(text).not.toMatch(/\b(dem|oop|GRP|TXT|REQ|ADVERT|UNSCOPED|REGION)\b/);
  });

  it('names packet types and leaves out those with nothing', () => {
    renderBlock({ stats: stats({ pages: [page0, vectorPage('page3')] }) });
    const airtime = within(detailsOf('airtime'));
    expect(airtime.getByText(i18n.t('loomguard.types.2'))).toBeInTheDocument();
    expect(airtime.getByText(i18n.t('loomguard.notSent', { count: 28 }))).toBeInTheDocument();
    expect(airtime.queryByText(i18n.t('loomguard.types.9'))).not.toBeInTheDocument();
  });

  it('lets a guest load one question at a time, never the senders', () => {
    const { onLoadStats } = renderBlock();
    expect(screen.queryByText(section('senders'))).not.toBeInTheDocument();
    fireEvent.click(within(detailsOf('airtime')).getByText(i18n.t('loomguard.loadPage')));
    expect(onLoadStats).toHaveBeenCalledWith({ slot_offset: 1, pages: [3] });
  });

  it('asks only for the pages a section still misses', () => {
    const { onLoadStats } = renderBlock({
      stats: stats({ pages: [page0, vectorPage('page1'), { page: 4, status: 'no_reply' }] }),
    });
    const origins = within(detailsOf('origins'));
    expect(origins.getByText(i18n.t('loomguard.status.no_reply'))).toBeInTheDocument();
    fireEvent.click(origins.getByText(i18n.t('loomguard.retryPage')));
    expect(onLoadStats).toHaveBeenCalledWith({ slot_offset: 1, pages: [4] });
  });

  it('shows the neighbours of an older firmware', () => {
    renderBlock({ stats: stats({ pages: [page0, vectorPage('page9')] }) });
    expect(screen.getByText(i18n.t('loomguard.unknownNode', { hash: '3c' }))).toBeInTheDocument();
    expect(screen.getByText(new RegExp(i18n.t('loomguard.neighbour.bridge')))).toBeInTheDocument();
  });

  it('says when the hour changed during the read', () => {
    const page4 = { page: 4, status: 'slot_changed' as const };
    const page5 = { page: 5, status: 'skipped' as const, skip_reason: 'slot_changed' as const };
    renderBlock({ stats: stats({ outcome: 'partial', pages: [page0, page4, page5] }) });
    expect(screen.getByText(i18n.t('loomguard.status.slot_changed'))).toBeInTheDocument();
    expect(screen.getByText(i18n.t('loomguard.skip.slot_changed'))).toBeInTheDocument();
  });

  it('says a page cut down to its header was cut, not empty', () => {
    const cut = {
      page: 3,
      status: 'ok' as const,
      data: { page: 3, body_len: 0, flag_names: ['TRUNCATED'] },
    };
    renderBlock({ stats: stats({ pages: [page0, cut] }) });
    expect(
      within(detailsOf('airtime')).getByText(i18n.t('loomguard.truncated'))
    ).toBeInTheDocument();
  });

  it('trusts a confirmed guest login over a remembered admin view', () => {
    renderBlock({ stats: stats({ admin_view: true }), isAdmin: false });
    expect(screen.queryByText(section('senders'))).not.toBeInTheDocument();
  });

  it('falls back to the last admin view when no role is known', () => {
    renderBlock({ stats: stats({ admin_view: true }), isAdmin: null });
    expect(screen.getByText(section('senders'))).toBeInTheDocument();
  });

  it('hides sections this firmware does not build', () => {
    renderBlock({ stats: stats({ unbuilt_pages: [5, 6, 7, 8, 9] }), isAdmin: true });
    expect(screen.getByText(section('origins'))).toBeInTheDocument();
    expect(screen.queryByText(section('limiter'))).not.toBeInTheDocument();
    expect(screen.queryByText(section('copies'))).not.toBeInTheDocument();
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
    const senders = within(detailsOf('senders'));
    expect(senders.getByText(/Alice/)).toBeInTheDocument();
    expect(senders.getByText(new RegExp(i18n.t('loomguard.types.2')))).toBeInTheDocument();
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
    renderBlock({
      stats: stats({
        outcome: 'no_reply',
        slot_start_uptime_s: null,
        pages: [{ page: 0, status: 'no_reply' }],
      }),
    });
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
    const input = screen.getByLabelText(i18n.t('loomguard.settings.labels.flood_limit_bucket'));
    const row = input.parentElement!;
    const save = within(row).getByText(i18n.t('loomguard.settings.save'));

    fireEvent.change(input, { target: { value: '500' } });
    expect(screen.getByText(i18n.t('loomguard.settings.invalid.range'))).toBeInTheDocument();
    expect(save).toBeDisabled();

    fireEvent.change(input, { target: { value: '30' } });
    expect(save).not.toBeDisabled();
    fireEvent.click(save);
    await waitFor(() => expect(screen.getByText(/takes effect now/)).toBeInTheDocument());
    expect(onSaveSetting).toHaveBeenCalledWith('flood.limit.bucket', '30');
  });

  it('names the settings the repeater did not answer', () => {
    renderBlock({
      settings: { ...settings, unanswered: ['gps.sched'] },
      showSettings: true,
      isAdmin: true,
    });
    const names = i18n.t('loomguard.settings.labels.gps_sched');
    expect(
      screen.getByText(i18n.t('loomguard.settings.unanswered', { names }))
    ).toBeInTheDocument();
  });

  it('warns before an operator-only value', () => {
    renderBlock({ settings, showSettings: true, isAdmin: true });
    fireEvent.change(screen.getByLabelText(i18n.t('loomguard.settings.labels.flood_limit')), {
      target: { value: 'strict' },
    });
    expect(screen.getByText(i18n.t('loomguard.settings.operatorOnly'))).toBeInTheDocument();
  });
});

describe('LoomGuard figures', () => {
  it('reads an absent field as unknown, never as zero', () => {
    const o = readOverview({ flag_names: [] });
    expect(o.refused).toBeNull();
    expect(o.relayed).toBeNull();
    expect(o.busyShare).toBeNull();
  });

  it('keeps refused, lost and failed packets apart', () => {
    const o = readOverview({
      ...page0.data,
      drop_class_quota: 3,
      drop_pool_evicted: 2,
      tx_fail: 1,
    });
    expect(o.refused).toBe(37);
    expect(o.lost).toBe(5);
    expect(o.sendFailures).toBe(1);
    expect(verdictOf(o)).toBe('manyLost'); // 6 of 117
    expect(verdictOf({ ...o, relayed: 500 })).toBe('someLost');
  });

  describe('figures that could mislead', () => {
    const withSummary = (data: Record<string, unknown>, modes: Record<string, unknown> = {}) => ({
      ...page0,
      data: { ...page0.data, ...data, modes: { ...page0.data.modes, ...modes } },
    });
    const page = (number: number, data: Record<string, unknown>) => ({
      page: number,
      status: 'ok' as const,
      data: { version: 3, page: number, flag_names: [], ...data },
    });

    it('never counts zero as one in French', async () => {
      await i18n.changeLanguage('fr');
      try {
        renderBlock({ stats: stats({ pages: [withSummary({ cad_events: 0 })] }) });
        expect(detailsOf('radio')).toHaveTextContent('0 fois');
      } finally {
        await i18n.changeLanguage('en');
      }
    });

    it('does not call an hour with losses easy', () => {
      const busy = page(7, { cfg_reserve: 8 });
      const { unmount } = renderBlock({
        stats: stats({ pages: [withSummary({ drop_rx_pool_full: 20 }), busy] }),
      });
      expect(detailsOf('busy')).toHaveTextContent(i18n.t('loomguard.busy.seeSummary'));
      unmount();
      const quiet = renderBlock({ stats: stats({ pages: [page0, busy] }) });
      expect(detailsOf('busy')).toHaveTextContent(i18n.t('loomguard.busy.quiet'));
      quiet.unmount();
      renderBlock({ stats: stats({ pages: [busy] }) });
      expect(detailsOf('busy')).toHaveTextContent(i18n.t('loomguard.busy.nothing'));
    });

    it('counts as relayed what a limiter that only watches finds over the quota', () => {
      renderBlock({
        firmwareVersion: 'v1.19.0-lg.2',
        stats: stats({
          pages: [
            withSummary({}, { limit: 'observe' }),
            page(5, { in_profile: 10, out_profile: 40, fallback_cancelled: 37, fallback_sent: 3 }),
          ],
        }),
      });
      const limiter = detailsOf('limiter');
      expect(limiter).toHaveTextContent(`${i18n.t('loomguard.limiter.overKept')}40 packets`);
      expect(limiter).not.toHaveTextContent(i18n.t('loomguard.limiter.coveredByOther'));
      expect(limiter).not.toHaveTextContent(i18n.t('loomguard.limiter.relayedLate'));
    });

    it('keeps the refusals made before the limiter was turned off', () => {
      const summary = withSummary({ lg_withheld: 12 }, { limit: 'off' });
      const { unmount } = renderBlock({
        firmwareVersion: 'v1.19.0-lg.3',
        stats: stats({ pages: [summary, page(5, { in_profile: 4, strict_dropped: 12 })] }),
      });
      expect(detailsOf('limiter')).toHaveTextContent(i18n.t('loomguard.limiter.mode.offNow'));
      expect(detailsOf('limiter')).toHaveTextContent('12 packets');
      expect(screen.queryByText(i18n.t('loomguard.tiles.refusedOff'))).toBeNull();
      unmount();
      renderBlock({
        firmwareVersion: 'v1.19.0-lg.3',
        stats: stats({
          pages: [withSummary({ lg_withheld: 0 }, { limit: 'off' }), page(5, { in_profile: 0 })],
        }),
      });
      expect(detailsOf('limiter')).toHaveTextContent(i18n.t('loomguard.limiter.mode.off'));
      expect(screen.getByText(i18n.t('loomguard.tiles.refusedOff'))).toBeInTheDocument();
    });

    it('does not offer pages a newer firmware cannot answer', () => {
      expect(measuresOtherRepeaters('v1.19.0-lg.2')).toBe(true);
      expect(measuresOtherRepeaters('v1.19.0-lg.3-rc.3')).toBe(true);
      expect(measuresOtherRepeaters('v1.19.0-lg.3-rc.4')).toBe(false);
      expect(measuresOtherRepeaters('v1.19.0-lg.3')).toBe(false);
      expect(measuresOtherRepeaters('v1.19.0-lg.4-rc.1')).toBe(false);
      renderBlock({ firmwareVersion: 'v1.19.0-lg.3-rc.5' });
      expect(screen.queryByText(section('copies'))).toBeNull();
    });

    it('says how many nodes match in all, not only those listed', () => {
      const names = Array.from({ length: 8 }, (_, i) => ({ name: `Node ${i}` }));
      renderBlock({
        stats: stats({
          pages: [
            page0,
            page(4, {
              entries: [
                {
                  hash: 'a1',
                  dem_ds: 10,
                  candidates: { first_repeater: names },
                  candidate_totals: { first_repeater: 40 },
                },
              ],
            }),
          ],
        }),
      });
      expect(detailsOf('origins')).toHaveTextContent('Node 0, Node 1, Node 2 or 37 others');
    });
  });

  it('calls refused packets normal', () => {
    expect(verdictOf(readOverview(page0.data))).toBe('healthy');
  });

  it('writes durations and shares a person can read', () => {
    expect(formatSeconds(128).replace(/\s/g, ' ')).toBe('2 min 8 s');
    expect(formatSeconds(59.97).replace(/\s/g, ' ')).toBe('1 min');
    expect(formatSeconds(null)).toBe('—');
    expect(formatShare(0.0002)).toMatch(/^</);
    expect(formatShare(0)).toMatch(/^0/);
  });

  it('knows which firmware also refused management packets', () => {
    expect(refusesManagement('v1.19.0-lg.3-rc.2')).toBe(true);
    expect(refusesManagement('v1.19.0-lg.3-rc.3')).toBe(false);
    expect(refusesManagement('v1.19.0-lg.3')).toBe(false);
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
