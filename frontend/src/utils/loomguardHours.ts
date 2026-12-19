/**
 * Which reading belongs to which hour of a LoomGuard repeater, and when that hour was.
 *
 * The repeater counts its hours from its start, not from the clock: an hour is named
 * by `(boot_id, slot_start_uptime_s)`. The offset sent in a request (0 = in progress)
 * slides as time passes, so a reading is never looked up by it: the offset is worked
 * out again from the moment the repeater started.
 *
 * Pure functions: nothing here sends a request.
 */
import type { LoomGuardStatsHour, LoomGuardStatsPage, LoomGuardStatsResponse } from '../types';
import { hasFlag, isLoaded, num, type Data } from './loomguardStats';

export const HOUR_OFFSETS = [0, 1, 2] as const;
/** What the block opens on when nothing was read yet: the last full hour. */
const DEFAULT_OFFSET = 1;
const HOUR_S = 3600;
const HOUR_MS = HOUR_S * 1000;
/** Radio delay, whole seconds, and a server and a browser clock that differ a little. */
const TOLERANCE_MS = 120_000;
/** A failed read of an hour nothing else identifies is only worth showing for so long. */
const FAILURE_SHOWN_MS = 10 * 60_000;

/** The uptime of the status pane, with the time it was read. */
export interface UptimeReading {
  seconds: number;
  atMs: number;
}

export function statusUptime(
  status: { uptime_seconds: number } | null,
  fetchedAtMs: number | null | undefined
): UptimeReading | null {
  return status?.uptime_seconds && fetchedAtMs
    ? { seconds: status.uptime_seconds, atMs: fetchedAtMs }
    : null;
}

/** The hour the user picked; `startS` names it once known, so it survives a roll-over. */
export interface HourChoice {
  offset: number;
  startS: number | null;
}

export interface HourTab {
  offset: number;
  /** Uptime at the start of this hour; null when nothing tells how long the repeater runs. */
  startS: number | null;
  /** Its start on the clock; null when it is only known to the nearest hour. */
  startMs: number | null;
  reading: LoomGuardStatsHour | null;
  /** The repeater was not running yet. */
  missing: boolean;
}

interface Boot {
  ms: number;
  /** False: the latest start the readings allow, up to an hour after the real one. */
  exact: boolean;
}

/** What the pages read say of the start of the repeater, in milliseconds. */
interface Bounds {
  low: number;
  high: number;
  newestMs: number;
}

/** The hours read. A response stored by an older Meshloom held the pages of one hour. */
export function hoursOf(data: LoomGuardStatsResponse | null): LoomGuardStatsHour[] {
  if (!data) return [];
  if (data.hours) return data.hours;
  const bySlot = new Map<string, LoomGuardStatsHour>();
  for (const page of data.pages ?? []) {
    if (!isLoaded(page)) continue;
    const boot = num(page.data, 'boot_id');
    const start = num(page.data, 'slot_start_uptime_s');
    if (boot == null || start == null || boot !== data.boot_id) continue;
    const key = `${boot}:${start}`;
    const hour = bySlot.get(key) ?? { boot_id: boot, slot_start_uptime_s: start, pages: [] };
    hour.pages.push(page);
    bySlot.set(key, hour);
  }
  return [...bySlot.values()];
}

/** Every reply bounds the start: the uptime was then `offset` to `offset + 1` hours past the hour. */
function boundsOf(hours: LoomGuardStatsHour[]): Bounds {
  const bounds = { low: -Infinity, high: Infinity, newestMs: 0 };
  for (const { slot_start_uptime_s: start, pages } of hours) {
    for (const { data, fetched_at } of pages) {
      const offset = num(data, 'slot_offset');
      if (fetched_at == null || offset == null) continue;
      const atMs = fetched_at * 1000;
      bounds.newestMs = Math.max(bounds.newestMs, atMs);
      // The hour in progress says how long it has run, which leaves no doubt.
      const length = isPartial(data) ? num(data, 'slot_len_s') : null;
      const least = length ?? HOUR_S * offset;
      const most = length ?? HOUR_S * (offset + 1);
      bounds.low = Math.max(bounds.low, atMs - (start + most) * 1000);
      bounds.high = Math.min(bounds.high, atMs - (start + least) * 1000);
    }
  }
  return bounds;
}

const startOf = (uptime: UptimeReading) => uptime.atMs - uptime.seconds * 1000;

/**
 * When the repeater started. Exact from the latest of the two measures of its uptime (the
 * status pane, the length of its hour in progress), else from its clock when it trusts it.
 * Otherwise the latest start the readings allow, so that no hour is said to be over before
 * it surely is. Null when nothing was read.
 */
function bootOf(
  hours: LoomGuardStatsHour[],
  { low, high, newestMs }: Bounds,
  uptime: UptimeReading | null
): Boot | null {
  const fits = (ms: number) => ms >= low - TOLERANCE_MS && ms <= high + TOLERANCE_MS;
  let measured: { ms: number; atMs: number } | null = null;
  let clock: number | null = null;
  for (const { slot_start_uptime_s: start, pages } of hours) {
    for (const { data, fetched_at } of pages) {
      if (!data || fetched_at == null) continue;
      const atMs = fetched_at * 1000;
      const length = num(data, 'slot_len_s');
      if (length != null && isPartial(data) && (!measured || atMs > measured.atMs)) {
        measured = { ms: atMs - (start + length) * 1000, atMs };
      }
      const startUnix = num(data, 'slot_start_unix');
      if (startUnix && hasFlag(data, 'CLOCK_VALID')) clock = (startUnix - start) * 1000;
    }
  }
  if (uptime && fits(startOf(uptime)) && uptime.atMs >= (measured?.atMs ?? 0)) {
    // Older than the readings, it counts only if the repeater surely ran already: it may
    // have restarted in between.
    if (uptime.atMs >= newestMs || high <= uptime.atMs) return { ms: startOf(uptime), exact: true };
  }
  if (measured) return { ms: measured.ms, exact: true };
  if (clock != null && fits(clock)) return { ms: clock, exact: true };
  return Number.isFinite(high) ? { ms: high, exact: false } : null;
}

/** True when a status read after these hours shows another start than theirs. */
function restarted({ high, newestMs }: Bounds, uptime: UptimeReading | null): boolean {
  return uptime != null && uptime.atMs > newestMs && startOf(uptime) > high + TOLERANCE_MS;
}

/** True when the last reply, "no such hour", shows a restart after the status was read. */
function outdated(data: LoomGuardStatsResponse | null, uptime: UptimeReading): boolean {
  if (!data || data.fetched_at * 1000 < uptime.atMs) return false;
  const uptimeS = (data.fetched_at * 1000 - startOf(uptime)) / 1000;
  return (data.pages ?? []).some((page) => {
    const offset = num(page.data, 'slot_offset') ?? data.slot_offset;
    return page.status === 'slot_missing' && uptimeS >= offset * HOUR_S + TOLERANCE_MS / 1000;
  });
}

/** The three hours the repeater keeps, as of `nowMs`, each with what was read of it. */
export function hourTabs(
  data: LoomGuardStatsResponse | null,
  uptime: UptimeReading | null,
  nowMs: number
): HourTab[] {
  let hours = hoursOf(data);
  let bounds = boundsOf(hours);
  if (restarted(bounds, uptime)) {
    hours = [];
    bounds = boundsOf(hours);
  }
  const boot = bootOf(hours, bounds, uptime && !outdated(data, uptime) ? uptime : null);
  if (!boot) {
    return HOUR_OFFSETS.map((offset) => ({
      offset,
      startS: null,
      startMs: null,
      reading: null,
      missing: false,
    }));
  }
  // What the replies said was in progress when they came, whatever the clocks say.
  let current = Math.floor((Math.max(nowMs, bounds.newestMs) - boot.ms) / HOUR_MS);
  for (const hour of hours) {
    for (const { data: page } of hour.pages) {
      const offset = num(page, 'slot_offset') ?? 0;
      current = Math.max(current, hour.slot_start_uptime_s / HOUR_S + offset);
    }
  }
  current = Math.max(current, 0);
  return HOUR_OFFSETS.map((offset) => {
    const startS = (current - offset) * HOUR_S;
    return {
      offset,
      startS,
      startMs: boot.exact && startS >= 0 ? boot.ms + startS * 1000 : null,
      reading: hours.find((hour) => hour.slot_start_uptime_s === startS) ?? null,
      missing: boot.exact && startS < 0,
    };
  });
}

/**
 * The offset to ask an hour by at this very moment: it may have slid since it was drawn.
 * Null when the repeater has dropped it meanwhile, so there is nothing to ask.
 */
export function offsetNow(
  tab: HourTab,
  data: LoomGuardStatsResponse | null,
  uptime: UptimeReading | null
): number | null {
  if (tab.startS == null) return tab.offset;
  const tabs = hourTabs(data, uptime, Date.now());
  return tabs.find(({ startS }) => startS === tab.startS)?.offset ?? null;
}

/** The tab shown: the hour picked, else the one the last read was about. */
export function shownHour(
  tabs: HourTab[],
  data: LoomGuardStatsResponse | null,
  choice: HourChoice | null
): HourTab {
  const wanted = choice ?? {
    offset: data?.slot_offset ?? DEFAULT_OFFSET,
    startS: data?.slot_start_uptime_s ?? null,
  };
  return (
    (wanted.startS != null ? tabs.find((tab) => tab.startS === wanted.startS) : undefined) ??
    tabs[wanted.offset] ??
    tabs[DEFAULT_OFFSET]
  );
}

/**
 * Whether the last read was about this hour. A read without any figure names no hour: it
 * is the one its offset meant when it was sent.
 */
export function isLastRead(
  tab: HourTab,
  data: LoomGuardStatsResponse | null,
  uptime: UptimeReading | null,
  nowMs: number
): boolean {
  if (!data) return false;
  if (data.slot_start_uptime_s != null) return data.slot_start_uptime_s === tab.startS;
  const atMs = data.fetched_at * 1000;
  if (nowMs - atMs >= FAILURE_SHOWN_MS) return false;
  const asked = hourTabs(data, uptime, atMs)[data.slot_offset];
  return asked?.startS != null && tab.startS != null
    ? asked.startS === tab.startS
    : data.slot_offset === tab.offset;
}

/** The pages to show for an hour: those read, and why the last read missed the others. */
export function pagesOf(
  tab: HourTab,
  data: LoomGuardStatsResponse | null,
  uptime: UptimeReading | null,
  nowMs: number
): Map<number, LoomGuardStatsPage> {
  const pages = new Map<number, LoomGuardStatsPage>();
  if (isLastRead(tab, data, uptime, nowMs)) {
    for (const page of data?.pages ?? []) if (!isLoaded(page)) pages.set(page.page, page);
  }
  for (const page of tab.reading?.pages ?? []) pages.set(page.page, page);
  return pages;
}

/** When the summary of an hour was read, or failing that its latest part. */
export function readAtMs(reading: LoomGuardStatsHour | null): number | null {
  if (!reading) return null;
  const times = reading.pages.map((page) => page.fetched_at ?? 0);
  const summary = reading.pages.find((page) => page.page === 0)?.fetched_at;
  const at = summary ?? Math.max(0, ...times);
  return at > 0 ? at * 1000 : null;
}

/** An hour read before it ended: its figures stop at that moment. */
export function isPartial(data: Data | null | undefined): boolean {
  return hasFlag(data, 'SLOT_PARTIAL');
}
