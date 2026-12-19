import { useEffect, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import i18n from '../../i18n';
import { cn } from '../../lib/utils';
import type {
  LoomGuardStatsPage,
  LoomGuardStatsRequest,
  LoomGuardStatsResponse,
  PaneState,
} from '../../types';
import { formatNumber } from '../../utils/formatNumber';
import {
  directMessagesExempt,
  limiterModeLabel,
  loomGuardLot,
  measuresOtherRepeaters,
  refusesManagement,
} from '../../utils/loomguard';
import {
  candidateTotal,
  candidatesOf,
  formatSeconds,
  formatShare,
  hasFeature,
  hasFlag,
  hexByte,
  isLoaded,
  mapOf,
  num,
  readOrigins,
  readOverview,
  readTypes,
  rowsOf,
  verdictOf,
  type Data,
  type Overview,
} from '../../utils/loomguardStats';
import {
  hourTabs,
  isLastRead,
  isPartial,
  offsetNow,
  pagesOf,
  readAtMs,
  shownHour,
  type HourChoice,
  type HourTab,
  type UptimeReading,
} from '../../utils/loomguardHours';
import { LearnMoreLink } from '../settings/LearnMoreLink';
import { Button } from '../ui/button';
import { NotFetched, RepeaterPane } from './repeaterPaneShared';

const DOCS_PAGE = 'deep/loomguard';
const ADMIN_PAGES = new Set([2, 8]);
/** An administrator's refresh reads every part within this time. */
const READ_APART_S = 120;
/** How often the hours are worked out again: they slide as time passes. */
const CLOCK_TICK_MS = 30_000;
const MAX_NAMES = 3;

// --- Small pieces -----------------------------------------------------------

function Note({ children }: { children: ReactNode }) {
  return <p className="text-xs text-muted-foreground">{children}</p>;
}

function Heading({ children }: { children: ReactNode }) {
  return <h4 className="pt-1 text-xs font-medium">{children}</h4>;
}

/** A label that may wrap and a figure that never does, for phone widths. */
function Row({ label, value }: { label: ReactNode; value: ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-3 py-0.5 text-sm">
      <span className="min-w-0 break-words text-muted-foreground">{label}</span>
      <span className="shrink-0 whitespace-nowrap text-right font-medium tabular-nums">
        {value}
      </span>
    </div>
  );
}

/** One line: a label, its figures, and a thin bar for its share of the biggest line. */
function BarRow({
  label,
  detail,
  value,
  share,
}: {
  label: ReactNode;
  detail?: ReactNode;
  value: ReactNode;
  share: number;
}) {
  const width = Math.max(0, Math.min(1, Number.isFinite(share) ? share : 0)) * 100;
  return (
    <li className="py-1">
      <div className="flex items-baseline justify-between gap-3 text-sm">
        <span className="min-w-0 break-words">{label}</span>
        <span className="shrink-0 text-right font-medium tabular-nums">{value}</span>
      </div>
      <div aria-hidden="true" className="mt-0.5 h-1 overflow-hidden rounded-full bg-muted">
        <div
          className="h-full rounded-full bg-primary"
          style={{ width: `${width}%`, minWidth: width > 0 ? 2 : 0 }}
        />
      </div>
      {detail && <p className="mt-0.5 text-xs text-muted-foreground">{detail}</p>}
    </li>
  );
}

/** Joins the parts that have something to say. */
function details(...parts: (string | null | false)[]): string | undefined {
  const kept = parts.filter(Boolean);
  return kept.length > 0 ? kept.join(' · ') : undefined;
}

type NameOf = (row: Data, role: string, hash: string) => string;

/** Who a hash may stand for, or the hash itself: "Alice, Bob, Carol or 2 others". */
function useNameOf(): NameOf {
  const { t } = useTranslation();
  return (row, role, hash) => {
    const names = candidatesOf(row, role);
    if (names.length === 0) return t('loomguard.unknownNode', { hash });
    const shown = names.slice(0, MAX_NAMES).join(', ');
    const more = candidateTotal(row, role) - MAX_NAMES;
    return more > 0 ? t('loomguard.moreNames', { names: shown, count: more }) : shown;
  };
}

/** "The list is cut" or "approximate", when the page says so. */
function ListNotes({ data, errorDs }: { data: Data; errorDs?: number | null }) {
  const { t } = useTranslation();
  return (
    <>
      {hasFlag(data, 'TRUNCATED') && <Note>{t('loomguard.truncated')}</Note>}
      {hasFlag(data, 'APPROX') && (
        <Note>
          {errorDs
            ? t('loomguard.approxBy', { time: formatSeconds(errorDs / 10) })
            : t('loomguard.approx')}
        </Note>
      )}
    </>
  );
}

// --- Summary ----------------------------------------------------------------

function clockTime(ms: number): string {
  // "7:36 PM" stays on one line in the narrow buttons.
  return new Date(ms)
    .toLocaleTimeString(i18n.language, { hour: 'numeric', minute: '2-digit' })
    .replace(/\s/g, '\u00a0');
}

/** "18:25 – 19:25", in the local time of the browser. */
function hourRange(startMs: number): string {
  return `${clockTime(startMs)} – ${clockTime(startMs + 3_600_000)}`;
}

/** The hour in full above the summary, or what is known of it without its time. */
function hourLine(tab: HourTab, page0: LoomGuardStatsPage): string {
  if (tab.startMs != null) {
    return i18n.t('loomguard.hourRange', {
      day: new Date(tab.startMs).toLocaleDateString(i18n.language, {
        weekday: 'long',
        day: 'numeric',
        month: 'long',
      }),
      from: clockTime(tab.startMs),
      to: clockTime(tab.startMs + 3_600_000),
    });
  }
  const before = num(page0.data, 'slot_offset') === 2 ? 2 : 1;
  return i18n.t(`loomguard.hourBefore.${before}`, {
    time: clockTime((page0.fetched_at ?? 0) * 1000),
  });
}

function Tile({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="rounded-md border border-border px-2.5 py-2">
      <p className="text-xs text-muted-foreground">{label}</p>
      <p className="text-lg font-semibold leading-tight">{value}</p>
      {hint && <p className="text-[0.6875rem] leading-snug text-muted-foreground">{hint}</p>}
    </div>
  );
}

function count(value: number | null): string {
  return value == null ? '—' : formatNumber(value);
}

/** How busy the channel was: time spent sending, then hearing, over the hour. */
function ChannelMeter({ o }: { o: Overview }) {
  const { t } = useTranslation();
  if (o.busyShare == null || !o.lengthS) return null;
  const width = (s: number | null) => `${Math.min(100, ((s ?? 0) / (o.lengthS ?? 1)) * 100)}%`;
  return (
    <div className="rounded-md border border-border px-2.5 py-2">
      <div className="flex items-baseline justify-between gap-2">
        <p className="text-xs text-muted-foreground">{t('loomguard.tiles.busy')}</p>
        <p className="text-lg font-semibold leading-tight">{formatShare(o.busyShare)}</p>
      </div>
      <div
        aria-hidden="true"
        className="my-1.5 flex h-2 gap-0.5 overflow-hidden rounded-full bg-muted"
      >
        <div className="h-full bg-primary" style={{ width: width(o.sentS) }} />
        <div className="h-full bg-info" style={{ width: width(o.heardS) }} />
      </div>
      <div className="flex flex-wrap gap-x-4 gap-y-0.5 text-xs text-muted-foreground">
        <span>
          <span aria-hidden="true" className="mr-1 inline-block size-2 rounded-full bg-primary" />
          {t('loomguard.tiles.sent', { time: formatSeconds(o.sentS) })}
        </span>
        <span>
          <span aria-hidden="true" className="mr-1 inline-block size-2 rounded-full bg-info" />
          {t('loomguard.tiles.heard', { time: formatSeconds(o.heardS) })}
        </span>
      </div>
    </div>
  );
}

function Summary({
  page,
  tab,
  limiterOff,
}: {
  page: LoomGuardStatsPage & { data: Data };
  tab: HourTab;
  limiterOff: boolean;
}) {
  const { t } = useTranslation();
  const { data } = page;
  const o = readOverview(data);
  const verdict = verdictOf(o);
  const missing = o.lost + o.sendFailures;
  return (
    <div className="space-y-2">
      <div>
        <p className="text-xs text-muted-foreground">
          {hourLine(tab, page)}
          {o.partial &&
            tab.offset === 0 &&
            ` · ${t('loomguard.partial', { time: formatSeconds(o.lengthS) })}`}
        </p>
        {o.partial && tab.offset !== 0 && (
          <Note>{t('loomguard.readEarly', { time: formatSeconds(o.lengthS) })}</Note>
        )}
        <p className="flex items-center gap-2 text-sm font-medium">
          <span
            aria-hidden="true"
            className={cn(
              'size-2 shrink-0 rounded-full',
              verdict === 'manyLost'
                ? 'bg-warning'
                : verdict === 'healthy' || verdict === 'someLost'
                  ? 'bg-success'
                  : 'bg-muted-foreground'
            )}
          />
          {t(`loomguard.verdict.${verdict}`, { count: missing })}
        </p>
      </div>
      <ChannelMeter o={o} />
      <div className="grid grid-cols-2 gap-2">
        <Tile
          label={t('loomguard.tiles.relayed')}
          value={count(o.relayed)}
          hint={
            o.heardPackets == null
              ? undefined
              : t('loomguard.tiles.relayedHint', { count: o.heardPackets })
          }
        />
        <Tile
          label={t('loomguard.tiles.refused')}
          value={count(o.refused)}
          hint={t(
            limiterOff && !o.refused ? 'loomguard.tiles.refusedOff' : 'loomguard.tiles.refusedHint'
          )}
        />
        <Tile
          label={t('loomguard.tiles.lost')}
          value={count(o.lost)}
          hint={t('loomguard.tiles.lostHint')}
        />
        <Tile
          label={t('loomguard.tiles.failed')}
          value={count(o.sendFailures)}
          hint={t('loomguard.tiles.failedHint')}
        />
      </div>
      {o.losses.length > 0 && (
        <div>
          <Heading>{t('loomguard.lossTitle')}</Heading>
          {o.losses.map((loss) => (
            <Row
              key={loss.reason}
              label={t(`loomguard.loss.${loss.reason}`)}
              value={formatNumber(loss.count)}
            />
          ))}
        </div>
      )}
      <PowerRows data={data} />
      {hasFlag(data, 'CONFIG_CHANGED') && <Note>{t('loomguard.configChanged')}</Note>}
    </div>
  );
}

function PowerRows({ data }: { data: Data }) {
  const { t } = useTranslation();
  const min = num(data, 'batt_min_mv');
  const max = num(data, 'batt_max_mv');
  const volts = (mv: number) =>
    formatNumber(mv / 1000, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const onOff = (value: boolean) => t(value ? 'loomguard.on' : 'loomguard.off');
  const saving = hasFeature(data, 'powersaving');
  const gps = hasFeature(data, 'gps_sched');
  return (
    <div>
      <Row
        label={t('loomguard.power.battery')}
        value={
          !min || !max
            ? t('loomguard.power.notMeasured')
            : min === max
              ? `${volts(min)}\u00a0V`
              : t('loomguard.power.range', { min: volts(min), max: volts(max) })
        }
      />
      {saving != null && <Row label={t('loomguard.power.saving')} value={onOff(saving)} />}
      {gps != null && <Row label={t('loomguard.power.gps')} value={onOff(gps)} />}
    </div>
  );
}

// --- Details: what takes the airtime (page 3) ---------------------------------

function TypesView({ data }: { data: Data }) {
  const { t } = useTranslation();
  const types = readTypes(data);
  const channels = rowsOf(data, 'channels').filter((row) => (num(row, 'dem_ds') ?? 0) > 0);
  if (types.length === 0) return <Note>{t('loomguard.empty.traffic')}</Note>;
  const total = types.reduce((sum, row) => sum + row.seconds, 0);
  const topChannel = Math.max(...channels.map((row) => num(row, 'dem_ds') ?? 0), 0);
  return (
    <>
      <Note>{t('loomguard.help.types')}</Note>
      <ul>
        {types.map((row) => (
          <BarRow
            key={row.key}
            label={t(`loomguard.types.${row.key}`, { defaultValue: t('loomguard.types.12') })}
            value={`${formatShare(total > 0 ? row.seconds / total : null)} · ${formatSeconds(row.seconds)}`}
            share={row.seconds / (types[0]?.seconds || 1)}
            detail={row.notSent > 0 && t('loomguard.notSent', { count: row.notSent })}
          />
        ))}
      </ul>
      {channels.length > 0 && (
        <>
          <Heading>{t('loomguard.headings.channels')}</Heading>
          <ul>
            {channels.map((row, i) => {
              const names = candidatesOf(row, 'channel');
              const ds = num(row, 'dem_ds') ?? 0;
              return (
                <BarRow
                  key={i}
                  label={
                    names.length > 0
                      ? names.join(', ')
                      : t('loomguard.unknownChannel', { hash: hexByte(num(row, 'chan_hash')) })
                  }
                  value={formatSeconds(ds / 10)}
                  share={ds / topChannel}
                  detail={t(row.kind === 'GRP_DATA' ? 'loomguard.types.6' : 'loomguard.types.5')}
                />
              );
            })}
          </ul>
        </>
      )}
      <ListNotes data={data} errorDs={num(data, 'chan_err_ds')} />
    </>
  );
}

// --- Details: who sends the most (pages 8 and 2, admin) -------------------------

/** The sender bytes of a talker key, whose layout depends on the packet type. */
function talkerLine(
  talker: Data,
  nameOf: NameOf,
  t: ReturnType<typeof useTranslation>['t']
): string {
  const type = num(talker, 'payload_type');
  const key = String(talker.key ?? '');
  const pathBytes = (num(talker, 'path_hash_size') ?? 0) * 2;
  const via = (hash: string) =>
    hash
      ? t('loomguard.talkers.via', { name: nameOf(talker, 'first_repeater', hash) })
      : t('loomguard.talkers.nearby');
  if (type === 4) return nameOf(talker, 'node', key);
  if (type === 5 || type === 6) {
    const names = candidatesOf(talker, 'channel');
    const channel =
      names.length > 0
        ? names.join(', ')
        : t('loomguard.unknownChannel', { hash: key.slice(0, 2) });
    return type === 5 ? `${channel}, ${via(key.slice(2, 2 + pathBytes))}` : channel;
  }
  if (type === 0 || type === 1 || type === 2 || type === 7 || type === 8) {
    return t('loomguard.talkers.fromTo', {
      from: nameOf(talker, 'source', key.slice(2)),
      to: nameOf(talker, 'destination', key.slice(0, 2)),
    });
  }
  return via(key.slice(0, pathBytes));
}

function TalkersView({ data }: { data: Data }) {
  const { t } = useTranslation();
  const nameOf = useNameOf();
  const talkers = rowsOf(data, 'talkers');
  if (talkers.length === 0) return <Note>{t('loomguard.empty.talkers')}</Note>;
  const total = num(data, 'total_ds') ?? 0;
  const top = num(talkers[0], 'dem_ds') || 1;
  return (
    <>
      <Note>{t('loomguard.help.talkers')}</Note>
      <ul>
        {talkers.map((talker, i) => {
          const ds = num(talker, 'dem_ds') ?? 0;
          const over = num(talker, 'oop') ?? 0;
          const type = num(talker, 'payload_type') ?? 12;
          return (
            <BarRow
              key={i}
              label={talkerLine(talker, nameOf, t)}
              value={`${total > 0 ? `${formatShare(ds / total)} · ` : ''}${formatSeconds(ds / 10)}`}
              share={ds / top}
              detail={details(
                t(`loomguard.types.${Math.min(type, 12)}`),
                t('loomguard.packets', { count: num(talker, 'pkts') ?? 0 }),
                over > 0 && t('loomguard.talkers.over', { count: over })
              )}
            />
          );
        })}
      </ul>
      <ListNotes data={data} errorDs={num(data, 'err_bound_ds')} />
    </>
  );
}

function AdvertsView({ data }: { data: Data }) {
  const { t } = useTranslation();
  const nameOf = useNameOf();
  const adverts = rowsOf(data, 'adverts');
  const requests = rowsOf(data, 'reqs');
  const intervals = Object.entries(mapOf(data, 'advert_intervals')).filter(
    ([, row]) => (num(row, 'count') ?? 0) > 0
  );
  return (
    <>
      <Heading>{t('loomguard.headings.adverts')}</Heading>
      {adverts.length === 0 ? (
        <Note>{t('loomguard.empty.adverts')}</Note>
      ) : (
        adverts.map((row, i) => (
          <Row
            key={i}
            label={nameOf(row, 'node', String(row.pubkey_prefix ?? ''))}
            value={t('loomguard.times', { count: num(row, 'count') ?? 0 })}
          />
        ))
      )}
      {intervals.length > 0 && (
        <>
          <Heading>{t('loomguard.headings.intervals')}</Heading>
          {intervals.map(([key, row]) => (
            <Row
              key={key}
              label={t(`loomguard.intervals.${key}`)}
              value={t('loomguard.adverts', { count: num(row, 'count') ?? 0 })}
            />
          ))}
        </>
      )}
      {requests.length > 0 && (
        <>
          <Heading>{t('loomguard.headings.requests')}</Heading>
          {requests.map((row, i) => (
            <Row
              key={i}
              label={t('loomguard.talkers.fromTo', {
                from: nameOf(row, 'source', hexByte(num(row, 'src_hash'))),
                to: nameOf(row, 'destination', hexByte(num(row, 'dst_hash'))),
              })}
              value={t('loomguard.times', { count: num(row, 'count') ?? 0 })}
            />
          ))}
        </>
      )}
      <ListNotes data={data} />
    </>
  );
}

// --- Details: where the packets come from (pages 1 and 4) -----------------------

function OriginsView({ data }: { data: Data }) {
  const { t } = useTranslation();
  const hops = readOrigins(data, 'by_hops');
  const scopes = readOrigins(data, 'by_scope');
  if (hops.length === 0 && scopes.length === 0) return <Note>{t('loomguard.empty.traffic')}</Note>;
  const top = Math.max(...hops.map((row) => row.seconds), 0.1);
  // Without regions there is a single line, which says nothing.
  const showScopes = scopes.some((row) => row.key !== 'UNSCOPED');
  const topScope = Math.max(...scopes.map((row) => row.seconds), 0.1);
  return (
    <>
      <Note>{t('loomguard.help.origins')}</Note>
      <ul>
        {hops.map((row) => (
          <BarRow
            key={row.key}
            label={t(`loomguard.hops.${row.key}`)}
            value={t('loomguard.packets', { count: row.packets })}
            share={row.seconds / top}
            detail={details(
              formatSeconds(row.seconds),
              row.notSent > 0 && t('loomguard.notSent', { count: row.notSent }),
              row.waitS > 0 && t('loomguard.waited', { time: formatSeconds(row.waitS) })
            )}
          />
        ))}
      </ul>
      {showScopes && (
        <>
          <Heading>{t('loomguard.headings.scopes')}</Heading>
          <ul>
            {scopes.map((row) => (
              <BarRow
                key={row.key}
                label={t(`loomguard.scopes.${row.key}`)}
                value={t('loomguard.packets', { count: row.packets })}
                share={row.seconds / topScope}
                detail={details(
                  formatSeconds(row.seconds),
                  row.notSent > 0 && t('loomguard.notSent', { count: row.notSent })
                )}
              />
            ))}
          </ul>
        </>
      )}
      <ListNotes data={data} />
    </>
  );
}

function EntriesView({ data }: { data: Data }) {
  const { t } = useTranslation();
  const nameOf = useNameOf();
  const entries = rowsOf(data, 'entries');
  if (entries.length === 0) return <Note>{t('loomguard.empty.entries')}</Note>;
  const top = num(entries[0], 'dem_ds') || 1;
  return (
    <>
      <Heading>{t('loomguard.headings.entries')}</Heading>
      <Note>{t('loomguard.help.entries')}</Note>
      <ul>
        {entries.map((row, i) => {
          const ds = num(row, 'dem_ds') ?? 0;
          return (
            <BarRow
              key={i}
              label={nameOf(row, 'first_repeater', String(row.hash ?? ''))}
              value={formatSeconds(ds / 10)}
              share={ds / top}
            />
          );
        })}
      </ul>
      <ListNotes data={data} errorDs={num(data, 'err_bound_ds')} />
    </>
  );
}

// --- Details: the limiter (page 5) ----------------------------------------------

function CountRow({ label, packets, ds }: { label: string; packets: number; ds: number | null }) {
  const { t } = useTranslation();
  return (
    <Row
      label={label}
      value={details(
        t('loomguard.packets', { count: packets }),
        ds != null && ds > 0 && formatSeconds(ds / 10)
      )}
    />
  );
}

const LIMITER_COUNTS = ['in_profile', 'out_profile', 'exempt', 'strict_dropped'];

function LimiterView({
  data,
  mode,
  directExempt,
  version,
}: {
  data: Data;
  mode: string | null;
  /** The repeater never refuses direct messages (`flood.limit.dm off`). */
  directExempt: boolean;
  version: string | null | undefined;
}) {
  const { t } = useTranslation();
  const lot = loomGuardLot(version);
  const bucket = num(data, 'cfg_bucket_s');
  const refill = num(data, 'cfg_refill_s');
  // The fallback wait exists up to -lg.2 only: it tells the two meanings of "exempt".
  const older = lot != null ? lot < 3 : (num(data, 'cfg_wait_pct') ?? 0) > 0;
  const row = (label: string, field: string, always = false) => {
    const packets = num(data, field);
    if (packets == null || (packets === 0 && !always)) return null;
    return <CountRow label={t(label)} packets={packets} ds={num(data, `${field}_ds`)} />;
  };
  const kinds = Object.entries(mapOf(data, 'oop_by_kind')).filter(
    ([, kind]) => (num(kind, 'count') ?? 0) > 0
  );
  const active = num(data, 'flows_max');
  const over = num(data, 'flows_limited');
  // The mode is the one at the end of the hour: the limiter may have worked before.
  const counted = LIMITER_COUNTS.some((field) => (num(data, field) ?? 0) > 0);
  if (mode === 'off' && !counted) return <Note>{t('loomguard.limiter.mode.off')}</Note>;
  const modeText =
    mode === 'off'
      ? 'offNow'
      : mode === 'on' && refusesManagement(version)
        ? 'onManagement'
        : mode === 'on' && directExempt
          ? 'onExceptDirect'
          : mode;
  // Watching only: what is over the quota is relayed, and the other counters say what
  // another mode would have done. Before -lg.3 `exempt` is a row of its own.
  const watching = mode === 'observe';
  const kept = (num(data, 'out_profile') ?? 0) + (older ? 0 : (num(data, 'exempt') ?? 0));
  const keptDs = (num(data, 'out_profile_ds') ?? 0) + (older ? 0 : (num(data, 'exempt_ds') ?? 0));
  return (
    <>
      {modeText && (
        <p className="text-sm">{t(`loomguard.limiter.mode.${modeText}`, { defaultValue: '' })}</p>
      )}
      {bucket != null && refill != null && refill > 0 && (
        <Note>
          {t('loomguard.limiter.quota', {
            bucket: formatSeconds(bucket),
            refill: formatSeconds(refill),
          })}
        </Note>
      )}
      <div>
        {row('loomguard.limiter.within', 'in_profile', true)}
        {older && row('loomguard.limiter.exempt', 'exempt')}
        {watching ? (
          <CountRow label={t('loomguard.limiter.overKept')} packets={kept} ds={keptDs} />
        ) : (
          <>
            {!older && row('loomguard.limiter.overKept', 'exempt')}
            {row('loomguard.limiter.refused', 'strict_dropped', !older && mode === 'on')}
            {row('loomguard.limiter.coveredByOther', 'fallback_cancelled')}
            {row('loomguard.limiter.relayedLate', 'fallback_sent')}
          </>
        )}
      </div>
      {active != null && <Row label={t('loomguard.limiter.flows')} value={formatNumber(active)} />}
      {over != null && <Row label={t('loomguard.limiter.flowsOver')} value={formatNumber(over)} />}
      {kinds.length > 0 && (
        <>
          <Heading>{t('loomguard.headings.overKinds')}</Heading>
          {kinds.map(([key, kind]) => (
            <CountRow
              key={key}
              label={t(
                key === 'PEER' && (older || refusesManagement(version))
                  ? 'loomguard.limiter.kinds.PEER_OLD'
                  : `loomguard.limiter.kinds.${key}`
              )}
              packets={num(kind, 'count') ?? 0}
              ds={num(kind, 'ds')}
            />
          ))}
        </>
      )}
    </>
  );
}

// --- Details: busy moments (page 7) ----------------------------------------------

function BusyView({ data, summary }: { data: Data; summary: Data | null }) {
  const { t } = useTranslation();
  const modes = (summary?.modes ?? null) as Data | null;
  const time = (label: string, seconds: number | null) =>
    seconds ? <Row label={t(label)} value={formatSeconds(seconds)} /> : null;
  const packets = (label: string, field: string) => {
    const value = num(data, field);
    return value ? <Row label={t(label)} value={t('loomguard.packets', { count: value })} /> : null;
  };
  const share = (label: string, field: string) => {
    const value = num(data, field);
    return value != null ? <Row label={t(label)} value={formatShare(value / 1000)} /> : null;
  };
  const deferred = Object.entries(mapOf(data, 'shares')).filter(
    ([, row]) => (num(row, 'deferred') ?? 0) > 0
  );
  const blockedMs = num(summary, 'budget_blocked_ms');
  const rows = [
    time('loomguard.busy.lowBudget', num(data, 'budget_bite_s')),
    time('loomguard.busy.blocked', blockedMs == null ? null : Math.round(blockedMs / 1000)),
    packets('loomguard.busy.reserveUsed', 'reserve_hits'),
    packets('loomguard.busy.reserveRefused', 'reserve_refused'),
    packets('loomguard.busy.evicted', 'evicted_for_rx'),
    packets('loomguard.busy.expired', 'expiry_drops'),
    packets('loomguard.busy.shed', 'shed_did'),
    // When shedding is on, this counter includes the packets shed.
    modes?.shed === 'observe' ? packets('loomguard.busy.wouldShed', 'shed_would') : null,
  ];
  const nothing = rows.every((row) => row == null) && deferred.length === 0;
  // A packet lost to a full queue is counted in the summary only.
  const verdict =
    summary == null ? 'nothing' : readOverview(summary).lost === 0 ? 'quiet' : 'seeSummary';
  return (
    <>
      {modes?.congestion === false && <Note>{t('loomguard.busy.off')}</Note>}
      {nothing ? <p className="text-sm">{t(`loomguard.busy.${verdict}`)}</p> : <div>{...rows}</div>}
      {deferred.length > 0 && (
        <>
          <Heading>{t('loomguard.headings.deferred')}</Heading>
          {deferred.map(([key, row]) => (
            <Row
              key={key}
              label={t(`loomguard.busy.classes.${key}`)}
              value={t('loomguard.packets', { count: num(row, 'deferred') ?? 0 })}
            />
          ))}
        </>
      )}
      {share('loomguard.busy.average', 'occ_avg_permille')}
      {share('loomguard.busy.peak', 'occ_max_permille')}
    </>
  );
}

// --- Details: copies and neighbours (pages 6 and 9, up to -lg.3-rc.3) ---------------

const COPY_KEYS = ['c0', 'c1', 'c2', 'c3', 'c4', 'c5p'] as const;

function CopiesView({ data }: { data: Data }) {
  const { t } = useTranslation();
  const copies = (data.copies_before_tx ?? {}) as Data;
  const followed = num(data, 'relays_tracked');
  const bars = COPY_KEYS.map((key) => ({ key, value: num(copies, key) ?? 0 })).filter(
    (bar) => bar.value > 0
  );
  const tracked = num(data, 'taken_up_tracked');
  const takenUp = num(data, 'taken_up');
  const same = num(data, 'same_suppressed');
  if (!followed && !same) return <Note>{t('loomguard.empty.copies')}</Note>;
  return (
    <>
      <Note>{t('loomguard.help.copies')}</Note>
      <ul>
        {bars.map((bar) => (
          <BarRow
            key={bar.key}
            label={t(`loomguard.copies.${bar.key}`)}
            value={t('loomguard.packets', { count: bar.value })}
            share={followed ? bar.value / followed : 0}
          />
        ))}
      </ul>
      {tracked != null && tracked > 0 && takenUp != null && (
        <Row label={t('loomguard.copies.takenUp')} value={formatShare(takenUp / tracked)} />
      )}
      {same != null && same > 0 && (
        <Row
          label={t('loomguard.copies.leftToPeer')}
          value={t('loomguard.packets', { count: same })}
        />
      )}
    </>
  );
}

function NeighboursView({ data }: { data: Data }) {
  const { t } = useTranslation();
  const nameOf = useNameOf();
  const rows = rowsOf(data, 'nbrs');
  if (rows.length === 0) return <Note>{t('loomguard.empty.neighbours')}</Note>;
  const top = num(rows[0], 'copies') || 1;
  return (
    <>
      <Heading>{t('loomguard.headings.neighbours')}</Heading>
      <ul>
        {rows.map((row, i) => (
          <BarRow
            key={i}
            label={nameOf(row, 'node', hexByte(num(row, 'hash')))}
            value={t('loomguard.packets', { count: num(row, 'copies') ?? 0 })}
            share={(num(row, 'copies') ?? 0) / top}
            detail={details(
              t('loomguard.neighbour.signal', {
                snr: count(num(row, 'snr_avg')),
                rssi: count(num(row, 'rssi_avg')),
              }),
              row.colocated_peer === true && t('loomguard.neighbour.colocated'),
              row.bridge === true && t('loomguard.neighbour.bridge')
            )}
          />
        ))}
      </ul>
      <ListNotes data={data} />
    </>
  );
}

// --- Details: radio (page 0) ---------------------------------------------------------

function RadioView({ data }: { data: Data }) {
  const { t } = useTranslation();
  const o = readOverview(data);
  const ds = (field: string) => {
    const value = num(data, field);
    return value == null ? null : value / 10;
  };
  const noise = ['noise_avg_dbm', 'noise_min_dbm', 'noise_max_dbm'].map((key) => num(data, key));
  const packets = (label: string, field: string) => {
    const value = num(data, field);
    return value == null ? null : <Row label={t(label)} value={formatNumber(value)} />;
  };
  const waits = num(data, 'cad_events') ?? 0;
  const forced = num(data, 'cad_timeouts') ?? 0;
  const sf = num(data, 'sf');
  const bw = num(data, 'bw_khz');
  const cr = num(data, 'cr');
  return (
    <>
      <Heading>{t('loomguard.headings.sending')}</Heading>
      <Row label={t('loomguard.radio.flood')} value={formatSeconds(ds('tx_relay_flood_ds'))} />
      <Row label={t('loomguard.radio.direct')} value={formatSeconds(ds('tx_relay_direct_ds'))} />
      <Row label={t('loomguard.radio.own')} value={formatSeconds(ds('tx_self_ds'))} />
      {o.sentShare != null && o.limitShare != null && (
        <Row
          label={t('loomguard.radio.limit')}
          value={t('loomguard.radio.limitValue', {
            used: formatShare(o.sentShare),
            limit: formatShare(o.limitShare),
          })}
        />
      )}
      <Heading>{t('loomguard.headings.receiving')}</Heading>
      {packets('loomguard.radio.receivedFlood', 'rx_flood')}
      {packets('loomguard.radio.copies', 'rx_flood_dups')}
      {packets('loomguard.radio.receivedDirect', 'rx_direct')}
      {packets('loomguard.radio.unreadable', 'rx_crc_errors')}
      <Heading>{t('loomguard.headings.channel')}</Heading>
      <Row
        label={t('loomguard.radio.noise')}
        value={
          // 0 means no sample.
          noise.some((value) => !value)
            ? t('loomguard.power.notMeasured')
            : t('loomguard.radio.noiseValue', {
                avg: count(noise[0]),
                min: count(noise[1]),
                max: count(noise[2]),
              })
        }
      />
      <Row
        label={t('loomguard.radio.waits')}
        value={
          details(
            t('loomguard.times', { count: waits }),
            waits > 0 && formatSeconds(ds('cad_wait_ds'))
          ) ?? ''
        }
      />
      {forced > 0 && (
        <Row label={t('loomguard.radio.forced')} value={t('loomguard.times', { count: forced })} />
      )}
      {packets('loomguard.radio.queue', 'queue_max')}
      {sf != null && bw != null && cr != null && (
        <Row
          label={t('loomguard.radio.settings')}
          value={`SF${sf} · ${formatNumber(bw)}\u00a0kHz · CR 4/${cr}`}
        />
      )}
    </>
  );
}

// --- Sections ------------------------------------------------------------------------

function statusKey(page: LoomGuardStatsPage): string {
  return page.status === 'skipped'
    ? `loomguard.skip.${page.skip_reason ?? 'stopped'}`
    : `loomguard.status.${page.status}`;
}

interface SectionPage {
  page: number;
  render: (data: Data) => ReactNode;
}

/** One question, answered by one or two pages. A missing page says so and can be loaded. */
function Section({
  title,
  parts,
  pages,
  summaryAt,
  over,
  busy,
  open,
  onLoad,
}: {
  title: string;
  parts: SectionPage[];
  pages: Map<number, LoomGuardStatsPage>;
  /** When the summary was read, in Unix seconds: a part read apart says its own time. */
  summaryAt: number | null;
  /** The hour has ended: a part read before that is not whole. */
  over: boolean;
  busy: boolean;
  open?: boolean;
  onLoad: (pages: number[]) => void;
}) {
  const { t } = useTranslation();
  const missing = parts.filter(({ page }) => !isLoaded(pages.get(page)));
  const reasons = [
    ...new Set(
      missing
        .map(({ page }) => pages.get(page))
        .filter((page) => page != null)
        .map((page) => t(statusKey(page)))
    ),
  ];
  const loadLabel = t(reasons.length > 0 ? 'loomguard.retryPage' : 'loomguard.loadPage');
  return (
    <details open={open} className="rounded-md border border-border">
      <summary className="cursor-pointer px-2.5 py-2 text-sm font-medium">{title}</summary>
      <div className="space-y-2 px-2.5 pb-2.5">
        {parts.map(({ page, render }) => {
          const loaded = pages.get(page);
          if (!isLoaded(loaded)) return null;
          return (
            <div key={page} className="space-y-1">
              {/* No body: the repeater had no room for this page on this route. */}
              {hasBody(loaded.data) ? render(loaded.data) : <Note>{t('loomguard.truncated')}</Note>}
              {loaded.fetched_at != null &&
                page !== 0 &&
                (summaryAt == null || Math.abs(loaded.fetched_at - summaryAt) >= READ_APART_S) && (
                  <Note>
                    {t(
                      over && isPartial(loaded.data)
                        ? 'loomguard.partReadEarly'
                        : 'loomguard.partReadAt',
                      { time: clockTime(loaded.fetched_at * 1000) }
                    )}
                  </Note>
                )}
            </div>
          );
        })}
        {missing.length > 0 && (
          <div className="flex flex-wrap items-center gap-2">
            {reasons.map((reason) => (
              <Note key={reason}>{reason}</Note>
            ))}
            <Button
              variant="outline"
              size="sm"
              className="h-7 px-2 text-xs"
              disabled={busy}
              aria-label={`${loadLabel} · ${title}`}
              onClick={() => onLoad(missing.map(({ page }) => page))}
            >
              {loadLabel}
            </Button>
          </div>
        )}
      </div>
    </details>
  );
}

/** A reply cut down to its header carries `TRUNCATED` and no field at all. */
function hasBody(data: Data): boolean {
  return num(data, 'body_len') !== 0;
}

export function LoomGuardStatsPane({
  data,
  state,
  isAdmin,
  firmwareVersion,
  uptime,
  hour,
  disabled,
  onLoad,
  onSelectHour,
}: {
  data: LoomGuardStatsResponse | null;
  state: PaneState;
  /**
   * Admin session from the confirmed login role; `null` when no role is known, and
   * then the last reply's ADMIN_VIEW flag decides.
   */
  isAdmin: boolean | null;
  /** Firmware version, to read the `lg_modes` limiter value (2 is `on` from `-lg.3`). */
  firmwareVersion?: string | null;
  /** Uptime of the status pane, when it was read. */
  uptime?: UptimeReading | null;
  /** The hour picked; `null` shows the one last read. */
  hour: HourChoice | null;
  disabled?: boolean;
  onLoad: (request: LoomGuardStatsRequest) => void;
  onSelectHour: (hour: HourChoice) => void;
}) {
  const { t } = useTranslation();
  const [tick, setNow] = useState(() => Date.now());
  // A read that just came in is never in the future.
  const now = Math.max(tick, (data?.fetched_at ?? 0) * 1000);
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), CLOCK_TICK_MS);
    return () => window.clearInterval(timer);
  }, []);
  const heldUntil = data?.rate_limited_until ? data.rate_limited_until * 1000 : null;
  const held = heldUntil != null && heldUntil > now;
  useEffect(() => {
    if (!held || heldUntil == null) return;
    const timer = window.setTimeout(() => setNow(Date.now()), heldUntil - Date.now() + 500);
    return () => window.clearTimeout(timer);
  }, [held, heldUntil]);

  const started = uptime ?? null;
  const tabs = hourTabs(data, started, now);
  const shown = shownHour(tabs, data, hour);
  const slot = shown.offset;
  // A confirmed role wins: a guest login after an admin one must not be offered
  // pages 2 and 8 on the strength of a remembered ADMIN_VIEW.
  const admin = isAdmin ?? data?.admin_view === true;
  const pages = pagesOf(shown, data, started, now);
  const unbuilt = new Set(data?.unbuilt_pages ?? []);
  const page0 = pages.get(0);
  const summary = isLoaded(page0) && hasBody(page0.data) ? page0.data : null;
  const busy = disabled || state.loading || held;

  const load = (tab: HourTab, wanted?: number[]) => {
    setNow(() => Date.now());
    const offset = offsetNow(tab, data, started);
    if (offset != null) onLoad({ slot_offset: offset, ...(wanted && { pages: wanted }) });
  };

  const modes = (summary?.modes ?? null) as Data | null;
  const limit = modes ? limiterModeLabel(modes.limit, firmwareVersion) : null;
  const mode = typeof limit === 'string' ? limit : null;

  const sections: { key: string; parts: SectionPage[]; open?: boolean }[] = [
    {
      key: 'airtime',
      open: true,
      parts: [{ page: 3, render: (d) => <TypesView data={d} /> }],
    },
    {
      key: 'senders',
      parts: [
        { page: 8, render: (d) => <TalkersView data={d} /> },
        { page: 2, render: (d) => <AdvertsView data={d} /> },
      ],
    },
    {
      key: 'limiter',
      parts: [
        {
          page: 5,
          render: (d) => (
            <LimiterView
              data={d}
              mode={mode}
              directExempt={directMessagesExempt(num(summary, 'lg_modes'))}
              version={firmwareVersion}
            />
          ),
        },
      ],
    },
    {
      key: 'origins',
      parts: [
        { page: 1, render: (d) => <OriginsView data={d} /> },
        { page: 4, render: (d) => <EntriesView data={d} /> },
      ],
    },
    { key: 'busy', parts: [{ page: 7, render: (d) => <BusyView data={d} summary={summary} /> }] },
    {
      key: 'copies',
      // Not offered to a firmware without these pages: asking costs guest answers.
      parts: measuresOtherRepeaters(firmwareVersion)
        ? [
            { page: 6, render: (d) => <CopiesView data={d} /> },
            { page: 9, render: (d) => <NeighboursView data={d} /> },
          ]
        : [],
    },
  ];

  let body: ReactNode;
  if (shown.missing || (!shown.reading && page0?.status === 'slot_missing')) {
    body = <p className="text-sm text-muted-foreground">{t('loomguard.slotMissing')}</p>;
  } else if (!shown.reading && pages.size === 0) {
    body = <NotFetched />;
  } else if (!shown.reading && page0?.status === 'no_reply') {
    body = <p className="text-sm text-muted-foreground">{t('loomguard.noReply')}</p>;
  } else {
    body = (
      <>
        {data?.outcome === 'no_reply' && isLastRead(shown, data, started, now) && (
          <Note>{t('loomguard.noReply')}</Note>
        )}
        {summary && isLoaded(page0) ? (
          <Summary page={page0} tab={shown} limiterOff={mode === 'off'} />
        ) : (
          <Note>
            {t(
              !page0
                ? 'loomguard.summaryNotRead'
                : isLoaded(page0)
                  ? 'loomguard.truncated'
                  : statusKey(page0)
            )}
          </Note>
        )}
        <div className="space-y-1.5">
          {sections.map(({ key, parts, open }) => {
            const offered = parts.filter(
              ({ page }) => !unbuilt.has(page) && (admin || !ADMIN_PAGES.has(page))
            );
            if (offered.length === 0) return null;
            return (
              <Section
                key={key}
                title={t(`loomguard.sections.${key}`)}
                parts={offered}
                pages={pages}
                summaryAt={page0?.fetched_at ?? null}
                busy={busy}
                open={open && offered.some(({ page }) => isLoaded(pages.get(page)))}
                over={slot !== 0}
                onLoad={(wanted) => load(shown, wanted)}
              />
            );
          })}
          {summary && (
            <Section
              title={t('loomguard.sections.radio')}
              parts={[{ page: 0, render: (d) => <RadioView data={d} /> }]}
              pages={pages}
              summaryAt={null}
              busy={busy}
              over={slot !== 0}
              onLoad={() => load(shown)}
            />
          )}
        </div>
      </>
    );
  }

  return (
    <RepeaterPane
      title={t('loomguard.title')}
      headerNote={t('loomguard.note')}
      // The hour shown may have been read long before the last request.
      state={{ ...state, fetched_at: readAtMs(shown.reading) }}
      onRefresh={() => load(shown)}
      disabled={busy}
    >
      <div className="space-y-3">
        <div className="grid grid-cols-3 gap-1.5" role="group" aria-label={t('loomguard.slot')}>
          {tabs.map((tab) => {
            const readAt = readAtMs(tab.reading);
            const selected = tab.offset === slot;
            const known = tab.reading != null || tab.missing;
            return (
              <Button
                key={tab.offset}
                variant={selected ? 'default' : 'outline'}
                size="sm"
                className="h-auto min-h-11 min-w-0 flex-col gap-0 whitespace-normal px-1 py-1 text-center text-xs leading-tight"
                aria-pressed={selected}
                // Going back to an hour already read sends nothing, so it stays possible.
                disabled={state.loading || (busy && !known)}
                onClick={() => {
                  onSelectHour({ offset: tab.offset, startS: tab.startS });
                  if (!known) load(tab);
                }}
              >
                <span className="tabular-nums">
                  {tab.startMs != null
                    ? hourRange(tab.startMs)
                    : t(`loomguard.slots.${tab.offset}`)}
                </span>
                <span className="text-[0.6875rem] font-normal opacity-80">
                  {details(
                    tab.startMs != null && tab.offset === 0 && t('loomguard.slots.0'),
                    tab.missing
                      ? t('loomguard.slotOff')
                      : readAt != null
                        ? t('loomguard.readAt', { time: clockTime(readAt) })
                        : t('loomguard.notRead')
                  )}
                </span>
              </Button>
            );
          })}
        </div>

        {held && heldUntil != null && (
          <p role="status" className="rounded-md bg-muted px-2 py-1.5 text-xs">
            {t('loomguard.rateLimited', {
              time: new Date(heldUntil).toLocaleTimeString(i18n.language, {
                hour: '2-digit',
                minute: '2-digit',
              }),
            })}
          </p>
        )}

        {body}
        <p className="text-xs text-muted-foreground">
          <LearnMoreLink page={DOCS_PAGE} />
        </p>
      </div>
    </RepeaterPane>
  );
}
