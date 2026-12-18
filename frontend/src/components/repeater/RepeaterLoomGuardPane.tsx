import { useEffect, useMemo, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { formatApiError } from '../../api';
import { cn } from '../../lib/utils';
import type {
  LoomGuardSetting,
  LoomGuardSettingGroup,
  LoomGuardSettingUpdateResponse,
  LoomGuardSettingsResponse,
  LoomGuardStatsPage,
  LoomGuardStatsRequest,
  LoomGuardStatsResponse,
  PaneState,
} from '../../types';
import { limiterModeLabel, PAYLOAD_TYPE_NAMES } from '../../utils/loomguard';
import { LearnMoreLink } from '../settings/LearnMoreLink';
import { Button } from '../ui/button';
import { KvRow, NotFetched, RepeaterPane } from './repeaterPaneShared';

const DOCS_PAGE = 'deep/loomguard';
const DETAIL_PAGES = [1, 2, 3, 4, 5, 6, 7, 8, 9] as const;
const ADMIN_PAGES = new Set([2, 8]);
const SLOT_OFFSETS = [0, 1, 2] as const;
const SETTING_GROUPS: LoomGuardSettingGroup[] = [
  'limiter',
  'redundancy',
  'congestion',
  'dedup',
  'stats',
  'energy',
];

type Data = Record<string, unknown>;

function num(data: Data | null | undefined, key: string): number | null {
  const value = data?.[key];
  return typeof value === 'number' ? value : null;
}

function seconds(value: number | null, divisor: number): string {
  return value == null ? '—' : `${(value / divisor).toFixed(1)} s`;
}

function flagNames(data: Data | null | undefined): string[] {
  const names = data?.flag_names;
  return Array.isArray(names) ? (names as string[]) : [];
}

/** A value as the page gives it, with the units the specification uses in names. */
function formatField(key: string, value: unknown): string {
  if (typeof value === 'number') {
    // One-byte repeater and channel hashes, in hex like the keys of the top talkers.
    if ((key === 'hash' || key.endsWith('_hash')) && Number.isInteger(value))
      return value.toString(16).padStart(2, '0');
    if (key.endsWith('_ds')) return `${(value / 10).toFixed(1)} s`;
    if (key.endsWith('_ms')) return `${(value / 1000).toFixed(1)} s`;
    if (key.endsWith('_permille')) return `${(value / 10).toFixed(1)} %`;
    return String(value);
  }
  if (typeof value === 'boolean') return value ? '✓' : '—';
  if (Array.isArray(value)) return value.map((v) => String(v)).join(', ');
  return value == null ? '—' : String(value);
}

const HEADER_KEYS = new Set([
  'tag',
  'magic',
  'version',
  'page',
  'slot_offset',
  'body_len',
  'flags',
  'flag_names',
  'boot_id',
  'slot_start_uptime_s',
  'parts',
]);

/** Generic view of a decoded page: spec field names, values with their units. */
function FieldTree({ data, depth = 0 }: { data: Data; depth?: number }) {
  const entries = Object.entries(data).filter(([key]) => depth > 0 || !HEADER_KEYS.has(key));
  return (
    <div className={cn('space-y-0.5', depth > 0 && 'border-l border-border pl-2')}>
      {entries.map(([key, value]) => {
        if (Array.isArray(value) && value.some((v) => v && typeof v === 'object')) {
          return (
            <div key={key}>
              <p className="font-mono text-xs text-muted-foreground">{key}</p>
              <RowsTable rows={value as Data[]} />
            </div>
          );
        }
        if (value && typeof value === 'object' && !Array.isArray(value)) {
          return (
            <div key={key}>
              <p className="font-mono text-xs text-muted-foreground">{key}</p>
              <FieldTree data={value as Data} depth={depth + 1} />
            </div>
          );
        }
        return (
          <KvRow
            key={key}
            label={<span className="font-mono text-xs">{key}</span>}
            value={formatField(key, value)}
          />
        );
      })}
    </div>
  );
}

function RowsTable({ rows }: { rows: Data[] }) {
  const columns = useMemo(() => {
    const keys: string[] = [];
    for (const row of rows)
      for (const key of Object.keys(row)) if (!keys.includes(key)) keys.push(key);
    return keys;
  }, [rows]);
  if (rows.length === 0) return <p className="text-xs text-muted-foreground">—</p>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-xs">
        <thead>
          <tr className="text-muted-foreground">
            {columns.map((c) => (
              <th key={c} className="px-1 text-left font-mono font-normal">
                {c}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={i} className="border-t border-border/50">
              {columns.map((c) => (
                <td key={c} className="px-1 font-mono">
                  {formatField(c, row[c])}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

interface Candidate {
  name: string;
  public_key?: string;
}

function TalkersTable({ data }: { data: Data }) {
  const { t } = useTranslation();
  const talkers = (Array.isArray(data.talkers) ? data.talkers : []) as Data[];
  if (talkers.length === 0) return <p className="text-sm text-muted-foreground">—</p>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-xs">
        <thead>
          <tr className="text-muted-foreground">
            <th className="px-1 text-left font-normal">{t('loomguard.talkers.type')}</th>
            <th className="px-1 text-left font-normal">{t('loomguard.talkers.key')}</th>
            <th className="px-1 text-right font-normal">{t('loomguard.talkers.packets')}</th>
            <th className="px-1 text-right font-normal">{t('loomguard.talkers.airtime')}</th>
            <th className="px-1 text-left font-normal">{t('loomguard.talkers.maybe')}</th>
          </tr>
        </thead>
        <tbody>
          {talkers.map((talker, i) => {
            const type = num(talker, 'payload_type');
            const candidates = (talker.candidates ?? {}) as Record<string, Candidate[]>;
            const named = Object.entries(candidates).filter(([, list]) => list.length > 0);
            return (
              <tr key={i} className="border-t border-border/50 align-top">
                <td className="px-1 font-mono">
                  {type == null ? '—' : (PAYLOAD_TYPE_NAMES[type] ?? String(type))}
                  {talker.limited === true && (
                    <span className="ml-1 text-warning" title={t('loomguard.talkers.limited')}>
                      ●
                    </span>
                  )}
                </td>
                <td className="px-1 font-mono">{String(talker.key ?? '')}</td>
                <td className="px-1 text-right tabular-nums">{formatField('pkts', talker.pkts)}</td>
                <td className="px-1 text-right tabular-nums">
                  {formatField('dem_ds', talker.dem_ds)}
                </td>
                <td className="px-1">
                  {named.length === 0
                    ? '—'
                    : named.map(([role, list]) => (
                        <div key={role}>
                          <span className="text-muted-foreground">
                            {t(`loomguard.talkers.roles.${role}`)}
                          </span>{' '}
                          {list.map((c) => c.name).join(', ')}
                        </div>
                      ))}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function Summary({
  page,
  firmwareVersion,
}: {
  page: LoomGuardStatsPage;
  firmwareVersion?: string | null;
}) {
  const { t } = useTranslation();
  const data = page.data ?? {};
  const flags = flagNames(data);
  if (page.status === 'slot_missing') {
    return <p className="text-sm text-muted-foreground">{t('loomguard.slotMissing')}</p>;
  }
  const start = num(data, 'slot_start_unix');
  const duty = num(data, 'duty_permille');
  const drops = [
    'drop_expired',
    'drop_rx_pool_full',
    'drop_self_alloc',
    'drop_class_quota',
    'drop_pool_evicted',
    'tx_fail',
  ].reduce((sum, key) => sum + (num(data, key) ?? 0), 0);
  const battMin = num(data, 'batt_min_mv');
  const battMax = num(data, 'batt_max_mv');
  const modes = (data.modes ?? null) as Record<string, unknown> | null;
  const withheld = num(data, 'lg_withheld');
  return (
    <div className="space-y-0.5">
      {start != null && flags.includes('CLOCK_VALID') && (
        <KvRow
          label={t('loomguard.summary.hour')}
          value={new Date(start * 1000).toLocaleString(undefined, {
            dateStyle: 'short',
            timeStyle: 'short',
          })}
        />
      )}
      {flags.includes('SLOT_PARTIAL') && (
        <p className="text-xs text-muted-foreground">{t('loomguard.summary.partial')}</p>
      )}
      <KvRow
        label={t('loomguard.summary.airtime')}
        value={`${seconds(num(data, 'tx_air_ms'), 1000)} / ${seconds(num(data, 'rx_air_ms'), 1000)}`}
      />
      {duty != null && (
        <KvRow label={t('loomguard.summary.duty')} value={`${(duty / 10).toFixed(1)} %`} />
      )}
      <KvRow
        label={t('loomguard.summary.relayed')}
        value={`${num(data, 'n_tx_relay_flood') ?? '—'} / ${num(data, 'n_tx_relay_direct') ?? '—'}`}
      />
      <KvRow
        label={t('loomguard.summary.received')}
        value={`${num(data, 'rx_flood') ?? '—'} / ${num(data, 'rx_direct') ?? '—'}`}
      />
      <KvRow label={t('loomguard.summary.duplicates')} value={num(data, 'rx_flood_dups') ?? '—'} />
      {withheld != null && <KvRow label={t('loomguard.summary.withheld')} value={withheld} />}
      <KvRow label={t('loomguard.summary.drops')} value={drops} />
      <KvRow
        label={t('loomguard.summary.noise')}
        value={`${num(data, 'noise_min_dbm') ?? '—'} / ${num(data, 'noise_avg_dbm') ?? '—'} / ${
          num(data, 'noise_max_dbm') ?? '—'
        } dBm`}
      />
      {battMin != null && battMax != null && battMax > 0 && (
        <KvRow
          label={t('loomguard.summary.battery')}
          value={`${(battMin / 1000).toFixed(2)}–${(battMax / 1000).toFixed(2)} V`}
        />
      )}
      {modes && (
        <KvRow
          label={t('loomguard.summary.modes')}
          value={
            <span className="font-mono text-xs">
              {Object.entries(modes)
                .map(
                  ([k, v]) =>
                    `${k}=${formatField(k, k === 'limit' ? limiterModeLabel(v, firmwareVersion) : v)}`
                )
                .join(' ')}
            </span>
          }
        />
      )}
    </div>
  );
}

function PageStatusLine({ page }: { page: LoomGuardStatsPage }) {
  const { t } = useTranslation();
  const key =
    page.status === 'skipped'
      ? `loomguard.skip.${page.skip_reason ?? 'stopped'}`
      : `loomguard.status.${page.status}`;
  return <p className="text-xs text-muted-foreground">{t(key)}</p>;
}

export function LoomGuardStatsPane({
  data,
  state,
  isAdmin,
  firmwareVersion,
  disabled,
  onLoad,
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
  disabled?: boolean;
  onLoad: (request: LoomGuardStatsRequest) => void;
}) {
  const { t } = useTranslation();
  const [now, setNow] = useState(() => Date.now());
  const heldUntil = data?.rate_limited_until ? data.rate_limited_until * 1000 : null;
  const held = heldUntil != null && heldUntil > now;
  useEffect(() => {
    if (!held || heldUntil == null) return;
    const timer = window.setTimeout(() => setNow(Date.now()), heldUntil - Date.now() + 500);
    return () => window.clearTimeout(timer);
  }, [held, heldUntil]);

  const slot = data?.slot_offset ?? 1;
  // A confirmed role wins: a guest login after an admin one must not be offered
  // pages 2 and 8 on the strength of a remembered ADMIN_VIEW.
  const admin = isAdmin ?? data?.admin_view === true;
  const pages = new Map((data?.pages ?? []).map((p) => [p.page, p]));
  const unbuilt = new Set(data?.unbuilt_pages ?? []);
  const page0 = pages.get(0);
  const busy = disabled || state.loading || held;

  return (
    <RepeaterPane
      title={t('loomguard.title')}
      headerNote={t('loomguard.note')}
      state={state}
      onRefresh={() => onLoad({ slot_offset: slot })}
      disabled={busy}
    >
      <div className="space-y-3">
        <div
          className="flex flex-wrap items-center gap-1.5"
          role="group"
          aria-label={t('loomguard.slot')}
        >
          {SLOT_OFFSETS.map((offset) => (
            <Button
              key={offset}
              variant={offset === slot && data ? 'default' : 'outline'}
              size="sm"
              className="h-7 px-2 text-xs"
              aria-pressed={offset === slot && data != null}
              disabled={busy}
              onClick={() => onLoad({ slot_offset: offset })}
            >
              {t(`loomguard.slots.${offset}`)}
            </Button>
          ))}
        </div>

        {held && heldUntil != null && (
          <p role="status" className="rounded-md bg-warning/10 px-2 py-1.5 text-xs text-warning">
            {t('loomguard.rateLimited', {
              time: new Date(heldUntil).toLocaleTimeString(undefined, {
                hour: '2-digit',
                minute: '2-digit',
              }),
            })}
          </p>
        )}

        {!data ? (
          <NotFetched />
        ) : data.outcome === 'no_reply' && !page0?.data ? (
          <p className="text-sm text-muted-foreground">{t('loomguard.noReply')}</p>
        ) : (
          <>
            {page0 && page0.status !== 'ok' && page0.status !== 'slot_missing' ? (
              <PageStatusLine page={page0} />
            ) : (
              page0 && <Summary page={page0} firmwareVersion={firmwareVersion} />
            )}
            <div className="space-y-1">
              {DETAIL_PAGES.filter((n) => !unbuilt.has(n) && (admin || !ADMIN_PAGES.has(n))).map(
                (n) => {
                  const page = pages.get(n);
                  const loaded = page?.status === 'ok' && page.data;
                  return (
                    <details key={n} className="rounded-md border border-border px-2 py-1">
                      <summary className="cursor-pointer text-sm">
                        {t(`loomguard.pages.${n}`)}
                      </summary>
                      <div className="pt-1.5">
                        {loaded && page.data ? (
                          n === 8 ? (
                            <TalkersTable data={page.data} />
                          ) : (
                            <FieldTree data={page.data} />
                          )
                        ) : (
                          <div className="flex flex-wrap items-center gap-2">
                            {page && <PageStatusLine page={page} />}
                            <Button
                              variant="outline"
                              size="sm"
                              className="h-7 px-2 text-xs"
                              disabled={busy}
                              onClick={() => onLoad({ slot_offset: slot, pages: [n] })}
                            >
                              {t('loomguard.loadPage')}
                            </Button>
                          </div>
                        )}
                      </div>
                    </details>
                  );
                }
              )}
            </div>
          </>
        )}
        <p className="text-xs text-muted-foreground">
          <LearnMoreLink page={DOCS_PAGE} />
        </p>
      </div>
    </RepeaterPane>
  );
}

function formValue(setting: LoomGuardSetting): string {
  // `get gps.sched` answers `auto (on)`: the setting is the first word.
  return setting.key === 'gps.sched' ? (setting.value.split(' ')[0] ?? '') : setting.value;
}

/** Local check mirroring the server's, so a typo never reaches the radio. */
export function settingValueError(setting: LoomGuardSetting, value: string): string | null {
  const text = value.trim().toLowerCase();
  if (setting.kind === 'enum') return setting.values.includes(text) ? null : 'enum';
  if (setting.kind === 'int' || setting.kind === 'int0') {
    if (!/^\d{1,6}$/.test(text)) return 'number';
    const n = Number(text);
    if (setting.kind === 'int0' && n === 0) return null;
    if (setting.minimum != null && n < setting.minimum) return 'range';
    if (setting.maximum != null && n > setting.maximum) return 'range';
    return null;
  }
  if (setting.kind === 'list') {
    if (text === 'none') return null;
    const items = text.split(',');
    return items.length >= 1 &&
      items.length <= 6 &&
      items.every((i) => /^([0-9a-f]{2}){1,3}$/.test(i))
      ? null
      : 'list';
  }
  return 'readOnly';
}

function SettingRow({
  setting,
  disabled,
  onSave,
}: {
  setting: LoomGuardSetting;
  disabled?: boolean;
  onSave: (key: string, value: string) => Promise<LoomGuardSettingUpdateResponse>;
}) {
  const { t } = useTranslation();
  const current = formValue(setting);
  const [draft, setDraft] = useState(current);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  const [prevCurrent, setPrevCurrent] = useState(current);
  if (current !== prevCurrent) {
    setPrevCurrent(current);
    setDraft(current);
  }
  const error = setting.kind === 'ro' ? null : settingValueError(setting, draft);
  const operatorOnly =
    setting.operator_only_key || setting.operator_only_values.includes(draft.trim().toLowerCase());
  const help = t(`loomguard.settings.help.${setting.key.replace(/\./g, '_')}`, {
    defaultValue: '',
  });
  const id = `lg-setting-${setting.key.replace(/\./g, '-')}`;

  const save = async () => {
    setSaving(true);
    setMessage(null);
    try {
      const result = await onSave(setting.key, draft.trim());
      const text =
        result.message ??
        t(`loomguard.settings.outcome.${result.outcome}`, { defaultValue: result.outcome });
      setMessage({ ok: result.outcome === 'ok', text });
    } catch (err) {
      setMessage({ ok: false, text: formatApiError(err, t) });
    } finally {
      setSaving(false);
    }
  };

  const range =
    setting.kind === 'int' || setting.kind === 'int0'
      ? t(setting.kind === 'int0' ? 'loomguard.settings.range0' : 'loomguard.settings.range', {
          min: setting.minimum,
          max: setting.maximum,
          unit: setting.unit ?? '',
        })
      : null;

  return (
    <div className="space-y-0.5 py-1">
      <div className="flex flex-wrap items-center gap-2">
        <label htmlFor={id} className="min-w-40 flex-1 font-mono text-xs">
          {setting.key}
        </label>
        {setting.kind === 'ro' ? (
          <span className="font-mono text-xs">{setting.value}</span>
        ) : setting.kind === 'enum' ? (
          <select
            id={id}
            value={draft}
            disabled={disabled || saving}
            onChange={(e) => setDraft(e.target.value)}
            className="h-7 rounded-md border border-input bg-background px-1.5 text-xs"
          >
            {!setting.values.includes(draft) && <option value={draft}>{draft}</option>}
            {setting.values.map((v) => (
              <option key={v} value={v}>
                {v}
                {setting.operator_only_values.includes(v) ? ' *' : ''}
              </option>
            ))}
          </select>
        ) : (
          <input
            id={id}
            value={draft}
            inputMode={setting.kind === 'list' ? 'text' : 'numeric'}
            disabled={disabled || saving}
            onChange={(e) => setDraft(e.target.value)}
            aria-invalid={error != null}
            className="h-7 w-28 rounded-md border border-input bg-background px-1.5 font-mono text-xs"
          />
        )}
        {setting.kind !== 'ro' && (
          <Button
            size="sm"
            variant="outline"
            className="h-7 px-2 text-xs"
            disabled={disabled || saving || error != null || draft.trim() === current}
            onClick={() => void save()}
          >
            {saving ? t('loomguard.settings.saving') : t('loomguard.settings.save')}
          </Button>
        )}
      </div>
      {(range || setting.default) && (
        <p className="text-[0.6875rem] text-muted-foreground">
          {range}
          {range && setting.default ? ' · ' : ''}
          {setting.default ? t('loomguard.settings.default', { value: setting.default }) : ''}
        </p>
      )}
      {error && draft.trim() !== current && (
        <p className="text-[0.6875rem] text-destructive">
          {t(`loomguard.settings.invalid.${error}`)}
        </p>
      )}
      {help && <p className="text-[0.6875rem] text-muted-foreground">{help}</p>}
      {operatorOnly && (
        <p className="text-[0.6875rem] text-warning">{t('loomguard.settings.operatorOnly')}</p>
      )}
      {message && (
        <p
          role="status"
          className={cn('text-[0.6875rem]', message.ok ? 'text-success' : 'text-destructive')}
        >
          {message.text}
        </p>
      )}
    </div>
  );
}

export function LoomGuardSettingsPane({
  data,
  state,
  disabled,
  onRefresh,
  onSave,
}: {
  data: LoomGuardSettingsResponse | null;
  state: PaneState;
  disabled?: boolean;
  onRefresh: () => void;
  onSave: (key: string, value: string) => Promise<LoomGuardSettingUpdateResponse>;
}) {
  const { t } = useTranslation();
  let body: ReactNode;
  if (!data) {
    body = <NotFetched />;
  } else if (data.settings.length === 0) {
    body = <p className="text-sm text-muted-foreground">{t('loomguard.settings.none')}</p>;
  } else {
    body = (
      <div className="space-y-3">
        {SETTING_GROUPS.map((group) => {
          const settings = data.settings.filter((s) => s.group === group);
          if (settings.length === 0) return null;
          return (
            <div key={group}>
              <h4 className="text-xs font-medium text-muted-foreground">
                {t(`loomguard.settings.groups.${group}`)}
              </h4>
              <div className="divide-y divide-border/50">
                {settings.map((setting) => (
                  <SettingRow
                    key={setting.key}
                    setting={setting}
                    disabled={disabled}
                    onSave={onSave}
                  />
                ))}
              </div>
            </div>
          );
        })}
      </div>
    );
  }
  return (
    <RepeaterPane
      title={t('loomguard.settings.title')}
      headerNote={t('loomguard.settings.note')}
      state={state}
      onRefresh={onRefresh}
      disabled={disabled}
    >
      {body}
      <p className="mt-2 text-xs text-muted-foreground">
        <LearnMoreLink page={DOCS_PAGE} />
      </p>
    </RepeaterPane>
  );
}

/** The LoomGuard block: statistics for any session, settings for an admin one. */
export function LoomGuardBlock({
  stats,
  statsState,
  settings,
  settingsState,
  isAdmin,
  firmwareVersion,
  showSettings,
  disabled,
  onLoadStats,
  onRefreshSettings,
  onSaveSetting,
}: {
  stats: LoomGuardStatsResponse | null;
  statsState: PaneState;
  settings: LoomGuardSettingsResponse | null;
  settingsState: PaneState;
  /** Confirmed login role is admin; `null` when no role is known. */
  isAdmin: boolean | null;
  firmwareVersion?: string | null;
  showSettings: boolean;
  disabled?: boolean;
  onLoadStats: (request: LoomGuardStatsRequest) => void;
  onRefreshSettings: () => void;
  onSaveSetting: (key: string, value: string) => Promise<LoomGuardSettingUpdateResponse>;
}) {
  return (
    <section data-testid="loomguard-block" className="repeater-dashboard-grid">
      <div className="flex flex-col gap-4">
        <LoomGuardStatsPane
          data={stats}
          state={statsState}
          isAdmin={isAdmin}
          firmwareVersion={firmwareVersion}
          disabled={disabled}
          onLoad={onLoadStats}
        />
      </div>
      {showSettings && (
        <div className="flex flex-col gap-4">
          <LoomGuardSettingsPane
            data={settings}
            state={settingsState}
            disabled={disabled}
            onRefresh={onRefreshSettings}
            onSave={onSaveSetting}
          />
        </div>
      )}
    </section>
  );
}
