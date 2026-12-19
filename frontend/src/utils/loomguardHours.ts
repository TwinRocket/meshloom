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
  /** False: an estimate that may be half an hour off, good enough for an order only. */
  exact: boolean;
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

/**
 * When the repeater started. In order: the uptime it reports (status pane, or the length
 * of its hour in progress), its own clock when it trusts it, else the middle of what the
 * requests allow. Null when nothing was read.
 */
function bootOf(hours: LoomGuardStatsHour[], uptime: UptimeReading | null): Boot | null {
  let low = -Infinity;
  let high = Infinity;
  let newestMs = 0;
  let measured: { ms: number; atMs: number } | null = null;
  let clock: number | null = null;
  for (const { slot_start_uptime_s: start, pages } of hours) {
    for (const { data, fetched_at } of pages) {
      const offset = num(data, 'slot_offset');
      if (!data || fetched_at == null || offset == null) continue;
      const atMs = fetched_at * 1000;
      newestMs = Math.max(newestMs, atMs);
      // The uptime was then between `offset` and `offset + 1` hours past this start.
      low = Math.max(low, atMs - (start + HOUR_S * (offset + 1)) * 1000);
      high = Math.min(high, atMs - (start + HOUR_S * offset) * 1000);
      const length = num(data, 'slot_len_s');
      if (length != null && hasFlag(data, 'SLOT_PARTIAL') && (!measured || atMs > measured.atMs)) {
        measured = { ms: atMs - (start + length) * 1000, atMs };
      }
      const startUnix = num(data, 'slot_start_unix');
      if (startUnix && hasFlag(data, 'CLOCK_VALID')) clock = (startUnix - start) * 1000;
    }
  }
  const fits = (ms: number) => ms >= low - TOLERANCE_MS && ms <= high + TOLERANCE_MS;
  const reported = uptime ? uptime.atMs - uptime.seconds * 1000 : null;
  if (reported != null && (fits(reported) || (uptime?.atMs ?? 0) > newestMs)) {
    return { ms: reported, exact: true };
  }
  if (measured) return { ms: measured.ms, exact: true };
  if (clock != null && fits(clock)) return { ms: clock, exact: true };
  return Number.isFinite(low) && Number.isFinite(high)
    ? { ms: (low + high) / 2, exact: false }
    : null;
}

/** True when the status pane shows the repeater restarted after these hours were read. */
function restarted(hours: LoomGuardStatsHour[], uptime: UptimeReading | null): boolean {
  if (!uptime) return false;
  return hours.some((hour) =>
    hour.pages.some(
      ({ fetched_at }) =>
        fetched_at != null &&
        fetched_at * 1000 < uptime.atMs &&
        uptime.atMs - uptime.seconds * 1000 > fetched_at * 1000 + TOLERANCE_MS
    )
  );
}

/** The three hours the repeater keeps, as of `nowMs`, each with what was read of it. */
export function hourTabs(
  data: LoomGuardStatsResponse | null,
  uptime: UptimeReading | null,
  nowMs: number
): HourTab[] {
  const all = hoursOf(data);
  const hours = restarted(all, uptime) ? [] : all;
  const boot = bootOf(hours, uptime);
  if (!boot) {
    return HOUR_OFFSETS.map((offset) => ({
      offset,
      startS: null,
      startMs: null,
      reading: null,
      missing: false,
    }));
  }
  // The repeater never answers about an hour to come, whatever the clocks say.
  const latestRead = Math.max(0, ...hours.map((hour) => hour.slot_start_uptime_s / HOUR_S));
  const current = Math.max(latestRead, Math.floor((nowMs - boot.ms) / HOUR_MS));
  return HOUR_OFFSETS.map((offset) => {
    const startS = (current - offset) * HOUR_S;
    return {
      offset,
      startS,
      startMs: boot.exact && startS >= 0 ? boot.ms + startS * 1000 : null,
      reading: hours.find((hour) => hour.slot_start_uptime_s === startS) ?? null,
      missing: startS < 0,
    };
  });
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

/** The pages to show for an hour: those read, and why the last read missed the others. */
export function pagesOf(
  tab: HourTab,
  data: LoomGuardStatsResponse | null,
  nowMs: number
): Map<number, LoomGuardStatsPage> {
  const pages = new Map<number, LoomGuardStatsPage>();
  const about =
    data != null &&
    (data.slot_start_uptime_s != null
      ? data.slot_start_uptime_s === tab.startS
      : data.slot_offset === tab.offset && nowMs - data.fetched_at * 1000 < FAILURE_SHOWN_MS);
  if (about) {
    for (const page of data.pages ?? []) if (!isLoaded(page)) pages.set(page.page, page);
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
