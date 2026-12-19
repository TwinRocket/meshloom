import { useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { formatApiError } from '../../api';
import { cn } from '../../lib/utils';
import type {
  LoomGuardSetting,
  LoomGuardSettingGroup,
  LoomGuardSettingUpdateResponse,
  LoomGuardSettingsResponse,
  PaneState,
} from '../../types';
import { LearnMoreLink } from '../settings/LearnMoreLink';
import { Button } from '../ui/button';
import { NotFetched, RepeaterPane } from './repeaterPaneShared';

const DOCS_PAGE = 'deep/loomguard';
const SETTING_GROUPS: LoomGuardSettingGroup[] = [
  'limiter',
  'redundancy',
  'congestion',
  'dedup',
  'stats',
  'energy',
];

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

function settingSlug(key: string): string {
  return key.replace(/\./g, '_');
}

function settingLabel(key: string, t: ReturnType<typeof useTranslation>['t']): string {
  return t(`loomguard.settings.labels.${settingSlug(key)}`, { defaultValue: key });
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
  const slug = settingSlug(setting.key);
  // An enum value in words, with the meaning it has for this setting when it has its own.
  const valueLabel = (value: string) =>
    t([`loomguard.settings.valuesOf.${slug}.${value}`, `loomguard.settings.values.${value}`], {
      defaultValue: value,
    });
  const error = setting.kind === 'ro' ? null : settingValueError(setting, draft);
  const operatorOnly =
    setting.operator_only_key || setting.operator_only_values.includes(draft.trim().toLowerCase());
  // Before -lg.3 the limiter has modes that do not refuse.
  const helpSlug = setting.values.includes('soft') ? `${slug}_old` : slug;
  const help = t(`loomguard.settings.help.${helpSlug}`, { defaultValue: '' });
  const id = `lg-setting-${setting.key.replace(/\./g, '-')}`;

  const save = async () => {
    setSaving(true);
    setMessage(null);
    try {
      const result = await onSave(setting.key, draft.trim());
      const outcome = t(`loomguard.settings.outcome.${result.outcome}`, {
        defaultValue: result.outcome,
      });
      setMessage({
        ok: result.outcome === 'ok',
        // The repeater's own words, in English, after ours.
        text: result.message ? `${outcome} (${result.message})` : outcome,
      });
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
        <label htmlFor={id} className="min-w-40 flex-1 text-sm">
          {settingLabel(setting.key, t)}
        </label>
        {setting.kind === 'ro' ? (
          <span id={id} className="text-sm">
            {setting.value}
          </span>
        ) : setting.kind === 'enum' ? (
          <select
            id={id}
            value={draft}
            disabled={disabled || saving}
            onChange={(e) => setDraft(e.target.value)}
            className="h-7 rounded-md border border-input bg-background px-1.5 text-xs"
          >
            {!setting.values.includes(draft) && <option value={draft}>{valueLabel(draft)}</option>}
            {setting.values.map((v) => (
              <option key={v} value={v}>
                {valueLabel(v)}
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
      {help && <p className="text-xs text-muted-foreground">{help}</p>}
      <p className="text-[0.6875rem] text-muted-foreground">
        {[
          range,
          setting.default &&
            t('loomguard.settings.default', {
              value: setting.kind === 'enum' ? valueLabel(setting.default) : setting.default,
            }),
        ]
          .filter(Boolean)
          .map((part) => `${part} · `)}
        {/* The command-line name, for who follows the firmware's own documentation. */}
        <code>{setting.key}</code>
      </p>
      {error && draft.trim() !== current && (
        <p className="text-[0.6875rem] text-destructive">
          {t(`loomguard.settings.invalid.${error}`)}
        </p>
      )}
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
      {data && data.unanswered.length > 0 && (
        <p className="mt-2 text-xs text-muted-foreground">
          {t('loomguard.settings.unanswered', {
            names: data.unanswered.map((key) => settingLabel(key, t)).join(', '),
          })}
        </p>
      )}
      <p className="mt-2 text-xs text-muted-foreground">
        <LearnMoreLink page={DOCS_PAGE} />
      </p>
    </RepeaterPane>
  );
}
