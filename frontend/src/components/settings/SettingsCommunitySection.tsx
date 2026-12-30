import { useCallback, useEffect, useId, useRef, useState } from 'react';
import { Trans, useTranslation } from 'react-i18next';
import { toast } from '../ui/sonner';
import { api, ApiError, formatApiError, getApiErrorCode } from '../../api';
import type {
  CommunityIataBindResult,
  CommunityIataSuggestion,
  CommunityMeStats,
  CommunityPublicStats,
  CommunityStatus,
} from '../../types';
import { cn } from '../../lib/utils';
import { Button } from '../ui/button';
import { Input } from '../ui/input';
import { Label } from '../ui/label';
import { Separator } from '../ui/separator';
import { SettingsGroupHeader } from './settingsPrimitives';
import { isRadioKeyError } from '../../utils/radioKeyError';
import { LearnMoreLink } from './LearnMoreLink';
import { formatNumber } from '../../utils/formatNumber';
import {
  communityStatusActive,
  communityWaitingForPosition,
  loadCommunityStatus,
  setCommunityStatus,
  useCommunityStatus,
} from '../../stores/communityStore';
import { useCommunityPositionPicker } from '../CommunityPositionPicker';
import { useCommunityLeave } from '../../hooks/useCommunityLeave';

const IATA_RE = /^[A-Za-z]{3}$/;
// The address the opt-out dialog gives too (CommunityLeaveDialog).
const COMMUNITY_CONTACT_EMAIL = 'ban@meshloom.app';
const IATA_DIRECTORY_URL = 'https://www.iata.org/en/publications/directories/code-search/';

function normalizeIata(raw: string): string {
  return raw
    .toUpperCase()
    .replace(/[^A-Z]/g, '')
    .slice(0, 3);
}

function concordanceBucket(value: string): 'ok' | 'warn' | 'mismatch' | 'unknown' {
  const bucket = value.trim().toLowerCase();
  if (bucket === 'ok' || bucket === 'match' || bucket === 'consistent') return 'ok';
  if (bucket === 'warn') return 'warn';
  if (bucket === 'mismatch') return 'mismatch';
  return 'unknown';
}

function needsOverride(concordance: string): boolean {
  const bucket = concordanceBucket(concordance);
  return bucket === 'warn' || bucket === 'mismatch';
}

function concordanceMessageKey(
  concordance: string
):
  | 'settings.community.concordanceOk'
  | 'settings.community.concordanceWarn'
  | 'settings.community.concordanceMismatch'
  | 'settings.community.concordanceUnknown' {
  const bucket = concordanceBucket(concordance);
  if (bucket === 'ok') return 'settings.community.concordanceOk';
  if (bucket === 'warn') return 'settings.community.concordanceWarn';
  if (bucket === 'mismatch') return 'settings.community.concordanceMismatch';
  return 'settings.community.concordanceUnknown';
}

function IataHelp() {
  const { t } = useTranslation();
  return (
    <p className="text-[0.8125rem] text-muted-foreground">
      {t('settings.community.iataHelp')}{' '}
      <a
        href={IATA_DIRECTORY_URL}
        target="_blank"
        rel="noreferrer"
        className="cursor-pointer underline underline-offset-2 hover:text-primary transition-colors"
      >
        {t('settings.community.iataDirectory')}
      </a>
    </p>
  );
}

type SuggestionChip = {
  code: string;
  reason:
    | 'settings.community.suggest.neighbors'
    | 'settings.community.suggest.nearest'
    | 'settings.community.suggest.both';
};

function suggestionChips(suggestion: CommunityIataSuggestion | null): SuggestionChip[] {
  const neighbors = suggestion?.neighbors ?? null;
  const nearest = suggestion?.nearest_airport ?? null;
  if (neighbors && neighbors === nearest) {
    return [{ code: neighbors, reason: 'settings.community.suggest.both' }];
  }
  const chips: SuggestionChip[] = [];
  if (neighbors) chips.push({ code: neighbors, reason: 'settings.community.suggest.neighbors' });
  if (nearest) chips.push({ code: nearest, reason: 'settings.community.suggest.nearest' });
  return chips;
}

/**
 * Up to two codes to pick from, never applied on their own. Nothing is asked
 * until the user clicks "Suggest codes": the backend then sends the radio's
 * position, rounded to about 1 km, to Community (even while off), or falls
 * back to its own airport list.
 */
function IataSuggestions({
  selected,
  disabled,
  onPick,
}: {
  selected: string;
  disabled?: boolean;
  onPick: (iata: string) => void;
}) {
  const { t } = useTranslation();
  const titleId = useId();
  const helpId = useId();
  const [phase, setPhase] = useState<'idle' | 'loading' | 'done' | 'failed'>('idle');
  const [suggestion, setSuggestion] = useState<CommunityIataSuggestion | null>(null);
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  const ask = () => {
    setPhase('loading');
    void api.suggestCommunityIata().then(
      (next) => {
        if (!mounted.current) return;
        setSuggestion(next);
        setPhase('done');
      },
      () => {
        if (!mounted.current) return;
        setSuggestion(null);
        setPhase('failed');
      }
    );
  };

  const chips = suggestionChips(suggestion);
  return (
    <div className="space-y-1.5">
      <div className="flex flex-wrap items-center gap-2">
        <Button
          type="button"
          variant="outline"
          size="sm"
          onClick={ask}
          disabled={disabled || phase === 'loading'}
          aria-describedby={helpId}
        >
          {phase === 'loading'
            ? t('settings.community.suggest.loading')
            : t('settings.community.suggest.button')}
        </Button>
        <p id={helpId} className="min-w-0 flex-1 text-[0.8125rem] text-muted-foreground">
          {t('settings.community.suggest.help')}
        </p>
      </div>
      <div aria-live="polite">
        {phase === 'done' && chips.length === 0 && (
          <p className="text-[0.8125rem] text-muted-foreground">
            {t('settings.community.suggest.none')}
          </p>
        )}
        {phase === 'failed' && (
          <p className="text-[0.8125rem] text-muted-foreground">
            {t('settings.community.suggest.failed')}
          </p>
        )}
        {phase === 'done' && chips.length > 0 && (
          <div role="group" aria-labelledby={titleId} className="space-y-1.5">
            <p id={titleId} className="text-[0.8125rem] text-muted-foreground">
              {t('settings.community.suggest.title')}
            </p>
            <div className="flex flex-wrap gap-2">
              {chips.map((chip) => (
                <Button
                  key={chip.code}
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={disabled}
                  aria-pressed={selected === chip.code}
                  onClick={() => onPick(chip.code)}
                  className="h-auto gap-2 py-1"
                >
                  <span className="font-semibold tracking-wide">{chip.code}</span>{' '}
                  <span className="font-normal text-muted-foreground">{t(chip.reason)}</span>
                </Button>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

function StatRow({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex justify-between items-center gap-4">
      <span className="text-sm text-muted-foreground">{label}</span>
      <span className="font-medium text-right">{value}</span>
    </div>
  );
}

export function SettingsCommunitySection({ className }: { className?: string }) {
  const { t } = useTranslation();
  // The store is the only copy: our answers write it, and it follows other
  // tabs and the API on its own.
  const status = useCommunityStatus();
  const [statusError, setStatusError] = useState<string | null>(null);
  const [iataDraft, setIataDraft] = useState('');
  const [bindResult, setBindResult] = useState<CommunityIataBindResult | null>(null);
  const [meStats, setMeStats] = useState<CommunityMeStats | null>(null);
  const [communityStats, setCommunityStats] = useState<CommunityPublicStats | null>(null);
  const [statsError, setStatsError] = useState<string | null>(null);
  const [statsNeedKey, setStatsNeedKey] = useState(false);
  // The radio key is not on this instance: stays on screen, with the docs link.
  const [radioKeyError, setRadioKeyError] = useState<string | null>(null);
  const [busy, setBusy] = useState<'join' | 'rejoin' | 'bind' | 'automatic' | 'override' | null>(
    null
  );
  // The user's switch between the automatic region and a code; null follows the saved mode.
  const [codeForm, setCodeForm] = useState<boolean | null>(null);
  const [retrying, setRetrying] = useState(false);
  const { requestLeave, leaveDialog } = useCommunityLeave(() => setBindResult(null));
  // Waiting for the radio's position: on, but no stats.
  const active = communityStatusActive(status);
  const waiting = communityWaitingForPosition(status);
  // Another app of this radio left Community.
  const leftElsewhere = Boolean(status?.enabled && status.left_elsewhere);
  const {
    openPicker,
    saving: savingPosition,
    picker,
  } = useCommunityPositionPicker({
    joining: true,
  });

  // The draft follows the saved IATA whenever it changes (our actions, another
  // tab, the API); typing is left alone while the saved value stays the same.
  const savedIata = status?.iata;
  const [draftSource, setDraftSource] = useState<string | undefined>(undefined);
  if (savedIata !== draftSource) {
    setDraftSource(savedIata);
    if (savedIata !== undefined) setIataDraft(savedIata);
  }
  const enabled = status?.enabled;
  const [bindResultEnabled, setBindResultEnabled] = useState(enabled);
  if (enabled !== bindResultEnabled) {
    setBindResultEnabled(enabled);
    setCodeForm(null);
    if (enabled === false) setBindResult(null);
  }

  // Promise chains rather than async/await: state is only set once the request
  // settles, which lets the mount effects below call these without a sync setState.
  const loadStatus = useCallback(
    () =>
      loadCommunityStatus().then(
        (next) => {
          setStatusError(null);
          return next;
        },
        (err: unknown) => {
          setStatusError(formatApiError(err, t));
          return null;
        }
      ),
    [t]
  );

  const loadStats = useCallback(
    (next: CommunityStatus) =>
      api
        .getCommunityStats()
        .then(async (community) => {
          setCommunityStats(community);
          // Community refuses the personal stats of a radio that left.
          if (next.iata && !next.left_elsewhere) {
            setMeStats(await api.getCommunityMeStats());
          } else {
            setMeStats(null);
          }
          setStatsError(null);
        })
        .catch((err: unknown) => {
          setStatsError(formatApiError(err, t));
          setStatsNeedKey(isRadioKeyError(err));
        }),
    [t]
  );

  useEffect(() => {
    void loadStatus();
  }, [loadStatus]);

  // Clear the stats when the community link goes inactive (adjust state during
  // render rather than in the effect).
  const statsActive = !!status && communityStatusActive(status);
  const [prevStatsActive, setPrevStatsActive] = useState(statsActive);
  if (statsActive !== prevStatsActive) {
    setPrevStatsActive(statsActive);
    if (!statsActive) {
      setMeStats(null);
      setCommunityStats(null);
      setStatsError(null);
    }
  }

  useEffect(() => {
    if (!status || !communityStatusActive(status)) return;
    void loadStats(status);
  }, [status, loadStats]);

  const handleCommunityError = (err: unknown, joining = false) => {
    if (isRadioKeyError(err)) {
      setRadioKeyError(formatApiError(err, t));
      return;
    }
    if (
      err instanceof ApiError &&
      getApiErrorCode(err.detail)?.code === 'automatic_region_unavailable'
    ) {
      // Community cannot derive a region right now: offer the code instead.
      setCodeForm(true);
    }
    if (err instanceof ApiError && err.status === 429 && err.message.includes('IATA')) {
      toast.error(
        t(joining ? 'settings.community.joinIataChangeCap' : 'settings.community.iataChangeCap')
      );
      return;
    }
    toast.error(formatApiError(err, t));
  };

  // One call for all four. Join (`enable`): the backend binds with Community first, and only
  // then turns Community on, saves the region and starts the publisher; a refused bind leaves
  // everything as it was. Without a code the region is automatic: Community derives it from the
  // radio's position, so it is known only from the answer. Rejoin binds the saved region, not
  // the draft: the bind is what lifts the opt-out made from another app.
  const bindRegion = async (
    action: 'join' | 'rejoin' | 'bind' | 'automatic',
    automatic: boolean
  ) => {
    const iata = normalizeIata(action === 'rejoin' ? (status?.iata ?? '') : iataDraft);
    if (!automatic && !IATA_RE.test(iata)) {
      toast.error(t('settings.community.iataInvalid'));
      return;
    }
    setBusy(action);
    setRadioKeyError(null);
    try {
      const result = await api.bindCommunityIata({
        ...(automatic ? {} : { iata }),
        ...(action === 'join' ? { enable: true } : {}),
      });
      setBindResult(result);
      setCodeForm(null);
      const next = await api.getCommunity();
      setCommunityStatus(next);
      await loadStats(next);
      toast.success(
        action === 'rejoin'
          ? t('settings.community.leftElsewhere.done')
          : automatic
            ? t('settings.community.region.automaticSaved', { iata: result.iata })
            : t('settings.community.bindSuccess')
      );
    } catch (err) {
      handleCommunityError(err, action === 'join' || action === 'rejoin');
      await loadStatus();
    } finally {
      setBusy(null);
    }
  };

  // Leaving is the only thing this component sends through `PATCH /api/community`
  // (after the exit dialog). Turning Community on goes through the join form,
  // which binds the IATA first.
  const handleLeave = () => {
    requestLeave();
  };

  // Manual only: the backend never retries an unconfirmed opt-out on its own.
  const handleRetryOptOut = async () => {
    setRetrying(true);
    setRadioKeyError(null);
    try {
      setCommunityStatus(await api.retryCommunityOptOut());
      toast.success(t('settings.community.optOut.retryDone'));
    } catch (err) {
      handleCommunityError(err);
      await loadStatus();
    } finally {
      setRetrying(false);
    }
  };

  const handleOverride = async () => {
    setBusy('override');
    setRadioKeyError(null);
    try {
      const result = await api.overrideCommunityIata();
      setBindResult(result);
      if (status) {
        await loadStats(status);
      }
      toast.success(t('settings.community.overrideSuccess'));
    } catch (err) {
      handleCommunityError(err);
    } finally {
      setBusy(null);
    }
  };

  const concordanceSource = bindResult?.concordance ?? meStats?.concordance ?? '';
  const showOverride = Boolean(concordanceSource) && needsOverride(concordanceSource);
  const iataValid = IATA_RE.test(normalizeIata(iataDraft));
  // Joined: the saved mode. Off: automatic, unless a chosen code is saved (left, then back).
  const automaticSaved = status?.region_mode === 'automatic';
  const showCodeForm = codeForm ?? (!automaticSaved && Boolean(status?.enabled || status?.iata));
  // Null (no radio connected) lets the backend say so.
  const needsPosition = status?.position_available === false;

  if (!status && !statusError) {
    return (
      <div className={className}>
        <p className="text-[0.8125rem] text-muted-foreground">{t('settings.community.loading')}</p>
      </div>
    );
  }

  if (!status) {
    return (
      <div className={className}>
        <p className="text-[0.8125rem] text-muted-foreground">{statusError}</p>
      </div>
    );
  }

  return (
    <div className={className}>
      <div className="space-y-1">
        <SettingsGroupHeader title={t('settings.community.joinTitle')} storedOn="server" instant />
        <p className="text-[0.8125rem] text-muted-foreground">
          {t('settings.community.intro')} <LearnMoreLink page="deep/community" />
        </p>
      </div>

      {radioKeyError && (
        <p
          role="status"
          data-testid="community-radio-key"
          className="mt-4 rounded-md border border-border/60 p-3 text-[0.8125rem] text-muted-foreground"
        >
          {radioKeyError} <LearnMoreLink page="deep/radio" />
        </p>
      )}

      {status.enabled && (
        <div className="mt-4 flex flex-wrap items-center gap-3 rounded-md border border-border/60 p-3">
          <p
            id="community-leave-help"
            className="min-w-0 flex-1 text-[0.8125rem] text-muted-foreground"
          >
            {t('settings.community.disableHelp')}
          </p>
          <Button
            type="button"
            variant="outline"
            onClick={handleLeave}
            disabled={busy !== null}
            aria-describedby="community-leave-help"
          >
            {t('settings.community.leave')}
          </Button>
        </div>
      )}

      {status.banned && (
        <div
          data-testid="community-banned"
          role="status"
          className="mt-4 space-y-1 rounded-md border border-border/60 bg-muted/30 p-3"
        >
          <p className="text-[0.8125rem] font-medium">{t('settings.community.banned.title')}</p>
          <p className="text-[0.8125rem] text-muted-foreground">
            <Trans
              i18nKey="settings.community.banned.body"
              components={{
                email: (
                  <a className="underline" href={`mailto:${COMMUNITY_CONTACT_EMAIL}`}>
                    {COMMUNITY_CONTACT_EMAIL}
                  </a>
                ),
              }}
            />
          </p>
        </div>
      )}

      {/* A ban has its own notice, and joining again would be refused. */}
      {leftElsewhere && !status.banned && (
        <div
          data-testid="community-left-elsewhere"
          role="status"
          className="mt-4 flex flex-wrap items-center gap-3 rounded-md border border-border/60 bg-muted/30 p-3"
        >
          <p id="community-left-elsewhere-text" className="min-w-0 flex-1 text-[0.8125rem]">
            {t('settings.community.leftElsewhere.body')}
          </p>
          <Button
            type="button"
            size="sm"
            onClick={() => void bindRegion('rejoin', automaticSaved)}
            disabled={busy !== null}
            aria-describedby="community-left-elsewhere-text"
          >
            {busy === 'rejoin'
              ? t('settings.community.joining')
              : t('settings.community.leftElsewhere.join')}
          </Button>
        </div>
      )}

      {!status.enabled && status.opt_out_pending && (
        <div
          data-testid="community-opt-out-pending"
          className="mt-4 space-y-2 rounded-md border border-warning/40 bg-warning/10 p-3"
        >
          <p className="text-[0.8125rem] font-medium text-warning">
            {t('settings.community.optOut.pendingTitle')}
          </p>
          <p id="community-opt-out-pending-help" className="text-[0.8125rem] text-muted-foreground">
            {t('settings.community.optOut.pendingBody')}
          </p>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => void handleRetryOptOut()}
            disabled={retrying || busy !== null}
            aria-describedby="community-opt-out-pending-help"
          >
            {retrying
              ? t('settings.community.optOut.retrying')
              : t('settings.community.optOut.retry')}
          </Button>
        </div>
      )}

      {!status.enabled && (
        <div className="mt-4 space-y-3 rounded-md border border-input bg-muted/20 p-3">
          <p className="text-[0.8125rem] text-muted-foreground">
            {t('settings.community.joinHelp')}
          </p>
          {showCodeForm ? (
            <>
              <div className="space-y-1">
                <Label htmlFor="community-join-iata">{t('settings.community.iata')}</Label>
                <Input
                  id="community-join-iata"
                  value={iataDraft}
                  maxLength={3}
                  autoCapitalize="characters"
                  autoComplete="off"
                  spellCheck={false}
                  placeholder={t('settings.community.iataPlaceholder')}
                  onChange={(event) => setIataDraft(normalizeIata(event.target.value))}
                  className="w-24 uppercase"
                />
                <IataHelp />
              </div>
              <IataSuggestions
                selected={iataDraft}
                disabled={busy !== null}
                onPick={setIataDraft}
              />
            </>
          ) : (
            <div className="space-y-1" data-testid="community-region-automatic">
              <p className="text-sm font-medium">{t('settings.community.region.automatic')}</p>
              <p className="text-[0.8125rem] text-muted-foreground">
                {t(
                  needsPosition
                    ? 'settings.community.region.needsPosition'
                    : 'settings.community.region.automaticHelp'
                )}
              </p>
            </div>
          )}
          <div className="flex flex-wrap items-center gap-2">
            {!showCodeForm && needsPosition ? (
              <Button type="button" onClick={openPicker} disabled={busy !== null || savingPosition}>
                {t('settings.community.waiting.chooseLocation')}
              </Button>
            ) : (
              <Button
                type="button"
                onClick={() => void bindRegion('join', !showCodeForm)}
                disabled={busy !== null || (showCodeForm && !iataValid)}
              >
                {busy === 'join'
                  ? t('settings.community.joining')
                  : t('settings.community.joinCta')}
              </Button>
            )}
            <Button
              type="button"
              variant="ghost"
              onClick={() => setCodeForm(!showCodeForm)}
              disabled={busy !== null}
            >
              {t(
                showCodeForm
                  ? 'settings.community.region.useAutomatic'
                  : 'settings.community.region.chooseCode'
              )}
            </Button>
          </div>
        </div>
      )}

      {status.enabled && (
        <div className="mt-4 space-y-3">
          {automaticSaved && (
            <div className="space-y-1" data-testid="community-region-automatic">
              <p className="text-sm font-medium">
                {t('settings.community.region.automaticCurrent', { iata: status.iata })}
              </p>
              <p className="text-[0.8125rem] text-muted-foreground">
                {t(
                  status.automatic_region_unavailable
                    ? 'errors.automatic_region_unavailable'
                    : 'settings.community.region.automaticFollows'
                )}
              </p>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => setCodeForm(!showCodeForm)}
                disabled={busy !== null}
                aria-expanded={showCodeForm}
              >
                {t(
                  showCodeForm
                    ? 'settings.community.region.keepAutomatic'
                    : 'settings.community.region.chooseCode'
                )}
              </Button>
            </div>
          )}
          {showCodeForm && (
            <div className="space-y-1">
              <Label htmlFor="community-iata">{t('settings.community.iata')}</Label>
              <div className="flex flex-wrap items-center gap-2">
                <Input
                  id="community-iata"
                  value={iataDraft}
                  maxLength={3}
                  autoCapitalize="characters"
                  autoComplete="off"
                  spellCheck={false}
                  placeholder={t('settings.community.iataPlaceholder')}
                  onChange={(event) => setIataDraft(normalizeIata(event.target.value))}
                  className="w-24 uppercase"
                />
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => void bindRegion('bind', false)}
                  disabled={busy !== null || !iataValid}
                >
                  {busy === 'bind' ? t('settings.community.binding') : t('settings.community.bind')}
                </Button>
              </div>
              <IataHelp />
              <IataSuggestions
                selected={iataDraft}
                disabled={busy !== null}
                onPick={setIataDraft}
              />
            </div>
          )}
          {!automaticSaved && (
            <div className="flex flex-wrap items-center gap-2">
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => void bindRegion('automatic', true)}
                disabled={busy !== null || needsPosition}
                aria-describedby="community-switch-automatic-help"
              >
                {busy === 'automatic'
                  ? t('settings.community.binding')
                  : t('settings.community.region.switchToAutomatic')}
              </Button>
              <p
                id="community-switch-automatic-help"
                className="min-w-0 flex-1 text-[0.8125rem] text-muted-foreground"
              >
                {t(
                  needsPosition
                    ? 'settings.community.region.needsPosition'
                    : 'settings.community.region.automaticHelp'
                )}
              </p>
            </div>
          )}

          {waiting && (
            <p className="text-[0.8125rem] text-warning">
              {t('settings.community.waiting.settingsNote')}
            </p>
          )}

          {!status.publisher_configured && (
            <p className="text-[0.8125rem] text-muted-foreground">
              {t('settings.community.noIataPublishOff')}
            </p>
          )}
          {status.publisher_configured && (
            <p className="text-[0.8125rem] text-muted-foreground">
              {status.publisher_connected
                ? t('settings.community.publisherConnected')
                : t('settings.community.publisherDisconnected')}
            </p>
          )}

          {/* An automatic region comes from the position: nothing to compare. */}
          {concordanceSource && !automaticSaved && !leftElsewhere && (
            <div className="space-y-2">
              <h4 className="text-sm font-semibold">{t('settings.community.concordance')}</h4>
              <p className="text-[0.8125rem] text-muted-foreground">
                {t(concordanceMessageKey(concordanceSource))}
              </p>
              {bindResult?.distance_km != null && (
                <p className="text-[0.8125rem] text-muted-foreground">
                  {t('settings.community.concordanceDistance', {
                    km: bindResult.distance_km.toFixed(1),
                  })}
                </p>
              )}
              {showOverride && (
                <div className="space-y-2">
                  <p className="text-[0.8125rem] text-muted-foreground">
                    {t('settings.community.overrideHelp')}
                  </p>
                  <Button
                    type="button"
                    variant="outline"
                    className="border-amber-500/50 text-amber-700 hover:bg-amber-500/10 dark:text-amber-400"
                    onClick={() => void handleOverride()}
                    disabled={busy !== null}
                  >
                    {busy === 'override'
                      ? t('settings.community.overriding')
                      : t('settings.community.iAmSure')}
                  </Button>
                </div>
              )}
            </div>
          )}
        </div>
      )}

      <Separator className="my-6" />

      <div className="space-y-2">
        <SettingsGroupHeader
          title={t('settings.community.privacyTitle')}
          storedOn="server"
          instant
        />
        <p className="text-[0.8125rem] text-muted-foreground">
          {t('settings.community.privacySummary')} <LearnMoreLink page="deep/community" />
        </p>
      </div>

      {active && (
        <>
          <Separator className="my-6" />
          {!leftElsewhere && (
            <div className="space-y-3">
              <SettingsGroupHeader
                title={t('settings.community.meTitle')}
                storedOn="server"
                instant
              />
              {statsError && !meStats ? (
                <p className="text-[0.8125rem] text-muted-foreground">
                  {statsError} {statsNeedKey && <LearnMoreLink page="deep/radio" />}
                </p>
              ) : meStats ? (
                <div className="space-y-2">
                  <StatRow
                    label={t('settings.community.meHashes24h')}
                    value={formatNumber(meStats.unique_hashes_24h)}
                  />
                  <StatRow
                    label={t('settings.community.meHashes7d')}
                    value={formatNumber(meStats.unique_hashes_7d)}
                  />
                  <StatRow label={t('settings.community.meIata')} value={meStats.iata || '—'} />
                  <StatRow
                    label={t('settings.community.meRank')}
                    value={
                      meStats.rank_in_iata == null
                        ? t('settings.community.meRankNone')
                        : String(meStats.rank_in_iata)
                    }
                  />
                </div>
              ) : (
                <p className="text-[0.8125rem] text-muted-foreground">
                  {t('settings.community.loading')}
                </p>
              )}
            </div>
          )}

          <div className={cn('space-y-3', !leftElsewhere && 'mt-6')}>
            <SettingsGroupHeader
              title={t('settings.community.communityTitle')}
              storedOn="server"
              instant
            />
            {statsError && !communityStats ? (
              <p className="text-[0.8125rem] text-muted-foreground">{statsError}</p>
            ) : communityStats ? (
              <div className="space-y-2">
                <StatRow
                  label={t('settings.community.observersOnline')}
                  value={formatNumber(communityStats.observers_online)}
                />
                <StatRow
                  label={t('settings.community.iataActive')}
                  value={formatNumber(communityStats.iata_active)}
                />
                <StatRow
                  label={t('settings.community.uniqueHashes24h')}
                  value={formatNumber(communityStats.unique_hashes_24h)}
                />
              </div>
            ) : (
              <p className="text-[0.8125rem] text-muted-foreground">
                {t('settings.community.loading')}
              </p>
            )}
          </div>
        </>
      )}
      {picker}
      {leaveDialog}
    </div>
  );
}
