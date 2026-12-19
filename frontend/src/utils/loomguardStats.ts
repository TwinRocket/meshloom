/**
 * What the LoomGuard pages say, from the decoded `LG_STATS` fields.
 *
 * Pure functions: the components only see these shapes, never a field name of the
 * specification. A field the firmware does not send is `null` here, never 0.
 */
import type { LoomGuardStatsPage } from '../types';
import { formatNumber } from './formatNumber';

export type Data = Record<string, unknown>;

export function num(data: Data | null | undefined, key: string): number | null {
  const value = data?.[key];
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

export function rowsOf(data: Data | null | undefined, key: string): Data[] {
  const value = data?.[key];
  return Array.isArray(value) ? (value as Data[]) : [];
}

export function mapOf(data: Data | null | undefined, key: string): Record<string, Data> {
  const value = data?.[key];
  return value && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, Data>)
    : {};
}

export function hasFlag(data: Data | null | undefined, flag: string): boolean {
  const names = data?.flag_names;
  return Array.isArray(names) && names.includes(flag);
}

export function hasFeature(data: Data | null | undefined, feature: string): boolean | null {
  const names = data?.feature_names;
  return Array.isArray(names) ? names.includes(feature) : null;
}

// --- Units ------------------------------------------------------------------

/** 4.2 s, 41 s, 2 min 8 s, 1 h 3 min. The unit symbols are the same in every language. */
export function formatSeconds(seconds: number | null): string {
  if (seconds == null) return '—';
  if (seconds < 59.95) {
    const digits = seconds < 10 ? 1 : 0;
    return `${formatNumber(seconds, { maximumFractionDigits: digits })}\u00a0s`;
  }
  const whole = Math.round(seconds);
  const h = Math.floor(whole / 3600);
  const m = Math.floor((whole % 3600) / 60);
  const s = whole % 60;
  if (h > 0) return m > 0 ? `${h}\u00a0h ${m}\u00a0min` : `${h}\u00a0h`;
  return s > 0 ? `${m}\u00a0min ${s}\u00a0s` : `${m}\u00a0min`;
}

/** A share of 1, as a percentage. A non-zero share never reads as 0 %. */
export function formatShare(share: number | null): string {
  if (share == null || !Number.isFinite(share)) return '—';
  const options = { style: 'percent', maximumFractionDigits: share < 0.1 ? 1 : 0 } as const;
  if (share > 0 && share < 0.001) return `< ${formatNumber(0.001, options)}`;
  return formatNumber(share, options);
}

// --- Page 0 -----------------------------------------------------------------

export type LossReason = 'expired' | 'receiveFull' | 'ownFull' | 'gaveWay' | 'evicted';

export interface Overview {
  /** Seconds the statistics cover (3600 once the hour is over). */
  lengthS: number | null;
  startUnix: number | null;
  partial: boolean;
  forwardingOff: boolean;
  sentS: number | null;
  heardS: number | null;
  /** Share of the hour with a packet sent or decoded, 0 to 1. */
  busyShare: number | null;
  sentShare: number | null;
  limitShare: number | null;
  /** Packets heard, copies of flood packets left out. */
  heardPackets: number | null;
  relayed: number | null;
  ownSent: number | null;
  /** Relays LoomGuard chose not to send. */
  refused: number | null;
  refusedS: number | null;
  losses: { reason: LossReason; count: number }[];
  lost: number;
  sendFailures: number;
}

const LOSS_FIELDS: [LossReason, string[]][] = [
  ['receiveFull', ['drop_rx_pool_full']],
  ['ownFull', ['drop_self_alloc']],
  // Version 2 calls the same counter `drop_data_quota`.
  ['gaveWay', ['drop_class_quota', 'drop_data_quota']],
  ['evicted', ['drop_pool_evicted']],
  ['expired', ['drop_expired']],
];

function sum(...values: (number | null)[]): number | null {
  return values.some((v) => v == null)
    ? null
    : values.reduce<number>((total, v) => total + (v ?? 0), 0);
}

export function readOverview(data: Data): Overview {
  const lengthS = num(data, 'slot_len_s');
  const sentMs = num(data, 'tx_air_ms');
  const heardMs = num(data, 'rx_air_ms');
  const sentS = sentMs == null ? null : sentMs / 1000;
  const heardS = heardMs == null ? null : heardMs / 1000;
  const share = (s: number | null) => (s == null || !lengthS ? null : Math.min(1, s / lengthS));
  const duty = num(data, 'duty_permille');
  const flood = num(data, 'rx_flood');
  const copies = num(data, 'rx_flood_dups');
  const losses = LOSS_FIELDS.map(([reason, fields]) => ({
    reason,
    count: fields.reduce((total, field) => total + (num(data, field) ?? 0), 0),
  })).filter((loss) => loss.count > 0);
  // Version 2 has no general counter, only the flows its `flood.fair` limited.
  const refused = num(data, 'lg_withheld') ?? num(data, 'drop_fair');
  const refusedDs = num(data, 'lg_withheld_ds');
  const start = num(data, 'slot_start_unix');
  return {
    lengthS,
    startUnix: start != null && start > 0 && hasFlag(data, 'CLOCK_VALID') ? start : null,
    partial: hasFlag(data, 'SLOT_PARTIAL'),
    forwardingOff: hasFeature(data, 'fwd_off') === true,
    sentS,
    heardS,
    busyShare: share(sum(sentS, heardS)),
    sentShare: share(sentS),
    limitShare: duty == null ? null : duty / 1000,
    heardPackets:
      flood == null ? null : Math.max(0, flood - (copies ?? 0)) + (num(data, 'rx_direct') ?? 0),
    relayed: sum(num(data, 'n_tx_relay_flood'), num(data, 'n_tx_relay_direct')),
    ownSent: num(data, 'n_tx_self'),
    refused,
    refusedS: refusedDs == null ? null : refusedDs / 10,
    losses,
    lost: losses.reduce((total, loss) => total + loss.count, 0),
    sendFailures: num(data, 'tx_fail') ?? 0,
  };
}

export type Verdict = 'forwardingOff' | 'silent' | 'healthy' | 'someLost' | 'manyLost';

/** Above this share of packets lost, the summary asks to look at the reasons. */
export const MANY_LOST_SHARE = 0.05;

export function verdictOf(o: Overview): Verdict {
  if (o.forwardingOff) return 'forwardingOff';
  const missing = o.lost + o.sendFailures;
  if (missing > 0) {
    const handled = (o.relayed ?? 0) + (o.ownSent ?? 0) + missing;
    return missing / handled >= MANY_LOST_SHARE ? 'manyLost' : 'someLost';
  }
  return o.heardPackets === 0 ? 'silent' : 'healthy';
}

// --- Detail pages -----------------------------------------------------------

export interface AirtimeRow {
  key: string;
  seconds: number;
  /** Demanded packets not sent in the end: refused, lost or failed. */
  notSent: number;
}

/** Payload types with something to show, the biggest airtime first. Type 12 groups 12 to 15. */
export function readTypes(data: Data): AirtimeRow[] {
  return Object.entries(mapOf(data, 'by_type'))
    .map(([key, row]) => ({
      key,
      seconds: (num(row, 'dem_ds') ?? 0) / 10,
      notSent: num(row, 'lost') ?? 0,
    }))
    .filter((row) => row.seconds > 0 || row.notSent > 0)
    .sort((a, b) => b.seconds - a.seconds);
}

export interface OriginRow extends AirtimeRow {
  packets: number;
  waitS: number;
}

/** Rows of `by_hops` or `by_scope` with at least one packet, in the order sent. */
export function readOrigins(data: Data, field: 'by_hops' | 'by_scope'): OriginRow[] {
  return Object.entries(mapOf(data, field))
    .map(([key, row]) => ({
      key,
      packets: num(row, 'dem') ?? 0,
      seconds: (num(row, 'dem_ds') ?? 0) / 10,
      notSent: num(row, 'lost') ?? 0,
      waitS: (num(row, 'wait_avg_q') ?? 0) / 4,
    }))
    .filter((row) => row.packets > 0 || row.notSent > 0);
}

export interface Candidate {
  name: string;
  public_key?: string;
}

/** Names a row may stand for, by role. Absent on pages cached by an older Meshloom. */
export function candidatesOf(row: Data, role: string): string[] {
  const list = mapOf(row, 'candidates')[role] as unknown;
  return Array.isArray(list) ? (list as Candidate[]).map((c) => c.name) : [];
}

/** How many known contacts match, the names being only the first of them. */
export function candidateTotal(row: Data, role: string): number {
  return num(mapOf(row, 'candidate_totals') as Data, role) ?? candidatesOf(row, role).length;
}

export function hexByte(value: number | null): string {
  return value == null ? '' : value.toString(16).padStart(2, '0');
}

export function isLoaded(
  page: LoomGuardStatsPage | undefined
): page is LoomGuardStatsPage & { data: Data } {
  return page?.status === 'ok' && page.data != null;
}
