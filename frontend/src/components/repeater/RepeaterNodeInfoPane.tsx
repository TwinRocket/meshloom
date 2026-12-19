import { useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import { cn } from '@/lib/utils';
import { RepeaterPane, NotFetched, KvRow, StaleNote, formatClockDrift } from './repeaterPaneShared';
import type { RepeaterNodeInfoResponse, PaneState } from '../../types';

export function NodeInfoPane({
  data,
  state,
  onRefresh,
  disabled,
}: {
  data: RepeaterNodeInfoResponse | null;
  state: PaneState;
  onRefresh: () => void;
  disabled?: boolean;
}) {
  const { t } = useTranslation();
  const clockUtc = data?.clock_utc;
  const stale = data?.stale ?? {};
  const clockStaleSince = stale.clock_utc;
  const positionStale = [stale.lat, stale.lon].filter((at) => at != null);
  // The drift compares the clock with the moment it was read, not with a later fetch.
  const fetchedAt = clockStaleSince != null ? clockStaleSince * 1000 : state.fetched_at;
  const clockDrift = useMemo(() => {
    if (!clockUtc) return null;
    return formatClockDrift(clockUtc, fetchedAt ?? undefined);
  }, [clockUtc, fetchedAt]);

  return (
    <RepeaterPane
      title={t('repeater.nodeInfo')}
      state={state}
      onRefresh={onRefresh}
      disabled={disabled}
    >
      {!data ? (
        <NotFetched />
      ) : (
        <div>
          <KvRow label={t('repeater.name')} value={data.name ?? '—'} staleSince={stale.name} />
          <KvRow
            label={t('repeater.latLon')}
            value={
              data.lat != null || data.lon != null ? `${data.lat ?? '—'}, ${data.lon ?? '—'}` : '—'
            }
            staleSince={positionStale.length > 0 ? Math.min(...positionStale) : undefined}
          />
          <div className="flex justify-between text-sm py-0.5">
            <span className="text-muted-foreground">{t('repeater.clockUtc')}</span>
            <span>
              {data.clock_utc ?? '—'}
              {clockDrift && (
                <span
                  className={cn(
                    'ml-2 text-xs',
                    clockDrift.isLarge ? 'text-destructive' : 'text-muted-foreground'
                  )}
                >
                  {t('repeater.clockDrift', { text: clockDrift.text })}
                </span>
              )}
              <StaleNote since={clockStaleSince} />
            </span>
          </div>
        </div>
      )}
    </RepeaterPane>
  );
}
