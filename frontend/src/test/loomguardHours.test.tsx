import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { useState } from 'react';

import { LoomGuardBlock } from '../components/repeater/RepeaterLoomGuardPane';
import i18n from '../i18n';
import type { LoomGuardStatsHour, LoomGuardStatsResponse, PaneState } from '../types';
import {
  hoursOf,
  hourTabs,
  pagesOf,
  readAtMs,
  shownHour,
  type HourChoice,
  type UptimeReading,
} from '../utils/loomguardHours';

// The repeater started at 14:25 UTC: its hours run from 25 past to 25 past.
const BOOT = Date.UTC(2026, 11, 19, 14, 25);
const at = (h: number, m: number) => Date.UTC(2026, 11, 19, h, m);
const unix = (ms: number) => Math.floor(ms / 1000);

/** What `LG_STATS` answers at `when` for `offset`, with the repeater clock set or not. */
function read(
  offset: number,
  when: number,
  { clock = false, pages = [0] }: { clock?: boolean; pages?: number[] } = {}
): LoomGuardStatsHour {
  const uptime = (when - BOOT) / 1000;
  const start = (Math.floor(uptime / 3600) - offset) * 3600;
  return {
    boot_id: 1,
    slot_start_uptime_s: start,
    pages: pages.map((page) => ({
      page,
      status: 'ok' as const,
      fetched_at: unix(when),
      data: {
        page,
        slot_offset: offset,
        boot_id: 1,
        slot_start_uptime_s: start,
        flag_names: [...(offset === 0 ? ['SLOT_PARTIAL'] : []), ...(clock ? ['CLOCK_VALID'] : [])],
        ...(page === 0 && {
          slot_len_s: offset === 0 ? uptime - start : 3600,
          slot_start_unix: clock ? unix(BOOT) + start : 0,
          n_tx_relay_flood: 100 + offset,
          n_tx_relay_direct: 0,
        }),
      },
    })),
  };
}

function answer(
  hours: LoomGuardStatsHour[],
  last: LoomGuardStatsHour | null,
  overrides: Partial<LoomGuardStatsResponse> = {}
): LoomGuardStatsResponse {
  return {
    outcome: 'ok',
    slot_offset: (last?.pages[0].data?.slot_offset as number) ?? 1,
    boot_id: last?.boot_id ?? null,
    slot_start_uptime_s: last?.slot_start_uptime_s ?? null,
    pages: last?.pages ?? [],
    hours,
    unbuilt_pages: [],
    fetched_at: last?.pages[0].fetched_at ?? unix(BOOT),
    ...overrides,
  };
}

const starts = (
  data: LoomGuardStatsResponse | null,
  now: number,
  uptime: UptimeReading | null = null
) => hourTabs(data, uptime, now).map((tab) => tab.startMs);

describe('LoomGuard hours', () => {
  it('follows the start of the repeater, not the clock', () => {
    const current = read(0, at(18, 44));
    expect(starts(answer([current], current), at(18, 44))).toEqual([
      at(18, 25),
      at(17, 25),
      at(16, 25),
    ]);
  });

  it('moves a reading to the hour it became', () => {
    const current = read(0, at(18, 44));
    const data = answer([current], current);
    const offsetAt = (now: number) =>
      hourTabs(data, null, now).find((tab) => tab.reading != null)?.offset;
    expect(offsetAt(at(19, 20))).toBe(0);
    expect(offsetAt(at(19, 30))).toBe(1);
    expect(offsetAt(at(20, 30))).toBe(2);
    expect(offsetAt(at(21, 30))).toBeUndefined();
  });

  it('reads the times from a clock the repeater trusts, unless it cannot be right', () => {
    const last = read(1, at(18, 44), { clock: true });
    expect(starts(answer([last], last), at(18, 44))[1]).toBe(at(17, 25));
    last.pages[0].data!.slot_start_unix = unix(at(3, 0));
    expect(starts(answer([last], last), at(18, 44))).toEqual([null, null, null]);
  });

  it('reads them from the uptime of the status pane when the clock is not set', () => {
    const last = read(1, at(18, 44));
    const data = answer([last], last);
    expect(starts(data, at(18, 44))).toEqual([null, null, null]);
    const uptime = { seconds: (at(18, 40) - BOOT) / 1000, atMs: at(18, 40) };
    expect(starts(data, at(18, 44), uptime)[1]).toBe(at(17, 25));
    expect(starts(null, at(18, 44), uptime)[0]).toBe(at(18, 25));
  });

  it('still knows which hour is which without any time', () => {
    const last = read(1, at(18, 44));
    const before = read(2, at(18, 45));
    const tabs = hourTabs(answer([last, before], before), null, at(18, 46));
    expect(tabs.map((tab) => tab.reading?.slot_start_uptime_s)).toEqual([undefined, 10800, 7200]);
  });

  it('drops what was read before a restart the status pane shows', () => {
    const current = read(0, at(18, 44));
    const tabs = hourTabs(answer([current], current), { seconds: 300, atMs: at(19, 0) }, at(19, 1));
    expect(tabs.map((tab) => tab.reading)).toEqual([null, null, null]);
    expect(tabs.map((tab) => tab.missing)).toEqual([false, true, true]);
  });

  it('knows the hours before the repeater started', () => {
    const current = read(0, at(14, 50));
    const tabs = hourTabs(answer([current], current), null, at(14, 51));
    expect(tabs.map((tab) => tab.missing)).toEqual([false, true, true]);
  });

  it('shows a failure only with the hour it was about, never over a reading', () => {
    const last = read(1, at(18, 44));
    const data = answer([last], null, {
      slot_offset: 0,
      fetched_at: unix(at(18, 45)),
      pages: [{ page: 0, status: 'no_reply' }],
    });
    const tabs = hourTabs(data, null, at(18, 46));
    expect(shownHour(tabs, data, null).offset).toBe(0);
    expect(pagesOf(tabs[0], data, at(18, 46)).get(0)?.status).toBe('no_reply');
    expect(pagesOf(tabs[1], data, at(18, 46)).get(0)?.status).toBe('ok');
    expect(pagesOf(tabs[0], data, at(19, 10)).size).toBe(0);
  });

  it('reads a copy stored when one hour was kept', () => {
    const last = read(1, at(18, 44), { pages: [0, 3] });
    const { hours: _, ...old } = answer([], last);
    expect(hoursOf(old)).toEqual([last]);
    expect(readAtMs(hoursOf(old)[0])).toBe(at(18, 44));
  });
});

describe('LoomGuard hour buttons', () => {
  const idle: PaneState = { loading: false, attempt: 0, error: null };

  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['Date', 'setInterval', 'clearInterval'] });
    vi.setSystemTime(at(18, 50));
  });
  afterEach(() => vi.useRealTimers());

  function show(stats: LoomGuardStatsResponse | null, disabled = false) {
    const onLoadStats = vi.fn();
    function Harness() {
      const [hour, setHour] = useState<HourChoice | null>(null);
      return (
        <LoomGuardBlock
          stats={stats}
          statsState={idle}
          settings={null}
          settingsState={idle}
          isAdmin={false}
          hour={hour}
          showSettings={false}
          disabled={disabled}
          onLoadStats={onLoadStats}
          onSelectHour={setHour}
          onRefreshSettings={vi.fn()}
          onSaveSetting={vi.fn()}
        />
      );
    }
    render(<Harness />);
    const group = screen.getByRole('group', { name: i18n.t('loomguard.slot') });
    return { onLoadStats, buttons: () => within(group).getAllByRole('button') };
  }

  const time = (ms: number) =>
    new Date(ms).toLocaleTimeString(i18n.language, { hour: 'numeric', minute: '2-digit' });

  it('goes back to an hour already read without a request', () => {
    const current = read(0, at(18, 44));
    const last = read(1, at(18, 46));
    const { onLoadStats, buttons } = show(answer([current, last], last));
    expect(buttons()[1]).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByText('101')).toBeInTheDocument();

    fireEvent.click(buttons()[0]);
    expect(buttons()[0]).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByText('100')).toBeInTheDocument();
    expect(buttons()[0]).toHaveTextContent(i18n.t('loomguard.readAt', { time: time(at(18, 44)) }));
    fireEvent.click(buttons()[1]);
    expect(onLoadStats).not.toHaveBeenCalled();
  });

  it('asks for an hour never read, and for a refresh of the hour shown', () => {
    const current = read(0, at(18, 44));
    const { onLoadStats, buttons } = show(answer([current], current));
    expect(buttons()[2]).toHaveTextContent(i18n.t('loomguard.notRead'));
    fireEvent.click(buttons()[2]);
    expect(onLoadStats).toHaveBeenLastCalledWith({ slot_offset: 2 });
    fireEvent.click(buttons()[0]);
    expect(onLoadStats).toHaveBeenCalledTimes(1);
    fireEvent.click(
      screen.getByRole('button', {
        name: i18n.t('repeater.refreshTitle', { title: i18n.t('loomguard.title') }),
      })
    );
    expect(onLoadStats).toHaveBeenLastCalledWith({ slot_offset: 0 });
  });

  it('names the hours by their times, and says which one is in progress', () => {
    const current = read(0, at(18, 44));
    const { buttons } = show(answer([current], current));
    const range = (from: number, to: number) => `${time(from)} – ${time(to)}`;
    expect(buttons()[0]).toHaveTextContent(range(at(18, 25), at(19, 25)));
    expect(buttons()[0]).toHaveTextContent(i18n.t('loomguard.slots.0'));
    expect(buttons()[1]).toHaveTextContent(range(at(17, 25), at(18, 25)));
    expect(buttons()[2]).toHaveTextContent(range(at(16, 25), at(17, 25)));
  });

  it('falls back to words when nothing gives the time', () => {
    const { buttons } = show(null);
    [0, 1, 2].forEach((offset) =>
      expect(buttons()[offset]).toHaveTextContent(i18n.t(`loomguard.slots.${offset}`))
    );
  });

  it('follows the hour shown when it ends, without a request', () => {
    const current = read(0, at(18, 44));
    const { onLoadStats, buttons } = show(answer([current], current));
    act(() => {
      vi.setSystemTime(at(19, 30));
      vi.advanceTimersByTime(30_000);
    });
    expect(buttons()[1]).toHaveAttribute('aria-pressed', 'true');
    expect(buttons()[0]).toHaveTextContent(i18n.t('loomguard.notRead'));
    expect(
      screen.getByText(
        i18n.t('loomguard.readEarly', { time: '19\u00a0min' }).replace(/\u00a0/g, ' ')
      )
    ).toBeInTheDocument();
    expect(onLoadStats).not.toHaveBeenCalled();
  });

  it('lets an hour already read be opened while requests are held', () => {
    const current = read(0, at(18, 44));
    const last = read(1, at(18, 46));
    const { onLoadStats, buttons } = show(
      answer([current, last], last, { rate_limited_until: unix(at(19, 0)) })
    );
    expect(buttons()[2]).toBeDisabled();
    fireEvent.click(buttons()[0]);
    expect(buttons()[0]).toHaveAttribute('aria-pressed', 'true');
    expect(onLoadStats).not.toHaveBeenCalled();
  });

  it('says when a part was read apart from the summary', () => {
    const hour = read(1, at(18, 30));
    const part = read(1, at(18, 45), { pages: [3] });
    const merged = { ...hour, pages: [...hour.pages, ...part.pages] };
    show(answer([merged], merged));
    expect(
      screen.getByText(i18n.t('loomguard.partReadAt', { time: time(at(18, 45)) }))
    ).toBeInTheDocument();
  });
});
