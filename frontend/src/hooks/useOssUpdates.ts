import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';

import { ApiError, api } from '../api';
import { toast } from '../components/ui/sonner';
import i18n from '../i18n';
import type {
  OssUpdateChannel,
  OssUpdateJob,
  OssUpdateJobPhase,
  OssUpdateSettingsPatch,
  OssUpdateStatus,
} from '../types';
import { updateErrorText } from '../utils/updateError';
import { updateHoldNeedsAttention } from '../utils/updateHold';
import { getSettingsHash } from '../utils/urlHash';

/** Reads the backend's cached status (it asks Community every 6 h), so a long-lived tab notices. */
export const OSS_UPDATE_POLL_MS = 5 * 60 * 1000;
export const OSS_UPDATE_JOB_POLL_MS = 1500;
/** While the machine changes channel, then once more when the backend has read Community. */
export const OSS_UPDATE_CHANNEL_POLL_MS = 1500;
export const OSS_UPDATE_CHANNEL_SETTLE_MS = 3000;
export const OSS_UPDATE_RESTART_TIMEOUT_MS = 5 * 60 * 1000;
/**
 * The Windows updater gives the running version 90 s to stop, then the new one 10 minutes
 * to answer (a long database migration). Its own answer must come first; the backend gives
 * up on an updater that has said nothing for longer than that.
 */
export const OSS_UPDATE_RESTART_TIMEOUT_WINDOWS_MS = 15 * 60 * 1000;
/** Helper finished and the API is back, but current !== target. */
export const OSS_UPDATE_SUCCEEDED_STALE_MS = 15 * 1000;
export const OSS_UPDATE_RELOAD_FLASH_MS = 500;
export const UPDATE_TARGET_STORAGE_KEY = 'meshloom.updateTarget';
/** The install kind of that update: a tab reloaded during the restart cannot ask for it. */
export const UPDATE_KIND_STORAGE_KEY = 'meshloom.updateKind';
/** The version that ran before it: once another one runs, that update is over. */
export const UPDATE_FROM_STORAGE_KEY = 'meshloom.updateFrom';
export const UPDATE_TOAST_SEEN_KEY = 'meshloom.updateToastSeen';

/**
 * The part of the bar each phase fills. A job's `percent` is that of its phase, so it runs
 * from 0 to 100 several times in one update.
 */
const PHASE_SPAN: Record<OssUpdateJobPhase, readonly [start: number, end: number]> = {
  preparing: [2, 5],
  downloading: [5, 45],
  installing: [45, 90],
  restarting: [90, 99],
  done: [100, 100],
};

export function normalizeUpdateVersion(value: string | null | undefined): string {
  if (!value) return '';
  const text = value.trim();
  if (text.length > 1 && (text[0] === 'v' || text[0] === 'V') && /\d/.test(text[1])) {
    return text.slice(1);
  }
  return text;
}

export function versionsMatch(
  left: string | null | undefined,
  right: string | null | undefined
): boolean {
  const a = normalizeUpdateVersion(left);
  const b = normalizeUpdateVersion(right);
  return a.length > 0 && a === b;
}

export function jobProgressPercent(
  job: OssUpdateJob | null | undefined,
  fallbackPhase?: OssUpdateJobPhase | null
): number {
  const percent =
    typeof job?.percent === 'number' && Number.isFinite(job.percent)
      ? Math.max(0, Math.min(100, job.percent))
      : 0;
  const phase = job?.phase ?? fallbackPhase ?? null;
  if (phase && phase in PHASE_SPAN) {
    const [start, end] = PHASE_SPAN[phase];
    return start + ((end - start) * percent) / 100;
  }
  return percent;
}

export const ossUpdateActions = {
  reloadWindow(): void {
    window.location.reload();
  },
};

function readUpdateTarget(): string | null {
  try {
    return sessionStorage.getItem(UPDATE_TARGET_STORAGE_KEY);
  } catch {
    return null;
  }
}

function readUpdateKind(): string | null {
  try {
    return sessionStorage.getItem(UPDATE_KIND_STORAGE_KEY);
  } catch {
    return null;
  }
}

function readUpdateFrom(): string | null {
  try {
    return sessionStorage.getItem(UPDATE_FROM_STORAGE_KEY);
  } catch {
    return null;
  }
}

/**
 * The update is over: its version runs, or a third one does (a newer release came out
 * meanwhile, or the installer was run by hand).
 */
function updateIsOver(current: string, target: string | null, from: string | null): boolean {
  return versionsMatch(current, target) || (Boolean(from) && !versionsMatch(current, from));
}

function writeUpdateTarget(latest: string, kind: string, from: string): void {
  try {
    sessionStorage.setItem(UPDATE_TARGET_STORAGE_KEY, latest);
    sessionStorage.setItem(UPDATE_KIND_STORAGE_KEY, kind);
    sessionStorage.setItem(UPDATE_FROM_STORAGE_KEY, from);
  } catch {
    // Private mode — this tab still keeps the in-memory target.
  }
}

function isApplyInProgressError(err: unknown): boolean {
  return (
    err instanceof ApiError &&
    err.status === 409 &&
    (err.detail === 'apply_in_progress' || err.message === 'apply_in_progress')
  );
}

function clearUpdateTarget(): void {
  try {
    sessionStorage.removeItem(UPDATE_TARGET_STORAGE_KEY);
    sessionStorage.removeItem(UPDATE_KIND_STORAGE_KEY);
    sessionStorage.removeItem(UPDATE_FROM_STORAGE_KEY);
  } catch {
    // ignore
  }
}

export interface UseOssUpdatesOptions {
  onSeeUpdate?: () => void;
  /** False for a role that may not read the update status (administrators only). */
  enabled?: boolean;
}

export interface UseOssUpdatesResult {
  status: OssUpdateStatus | null;
  refresh: () => Promise<void>;
  checkNow: () => Promise<void>;
  apply: () => Promise<void>;
  setAutoUpdate: (enabled: boolean) => Promise<void>;
  setUpdateSettings: (settings: OssUpdateSettingsPatch) => Promise<void>;
  setUpdateChannel: (channel: OssUpdateChannel) => Promise<void>;
  showProgress: boolean;
  applying: boolean;
  checking: boolean;
  progressPercent: number;
  progressPhase: OssUpdateJobPhase | null;
  applyError: string | null;
  dismissProgress: () => void;
}

function readToastSeen(): string | null {
  try {
    return sessionStorage.getItem(UPDATE_TOAST_SEEN_KEY);
  } catch {
    return null;
  }
}

function writeToastSeen(latest: string): void {
  try {
    sessionStorage.setItem(UPDATE_TOAST_SEEN_KEY, latest);
  } catch {
    // Private mode — this tab still keeps the in-memory seen value.
  }
}

export function useOssUpdates(options?: UseOssUpdatesOptions): UseOssUpdatesResult {
  const [status, setStatus] = useState<OssUpdateStatus | null>(null);
  const [showProgress, setShowProgress] = useState(false);
  const [applying, setApplying] = useState(false);
  const [checking, setChecking] = useState(false);
  const [progressPercent, setProgressPercent] = useState(0);
  const [progressPhase, setProgressPhase] = useState<OssUpdateJobPhase | null>(null);
  const [applyError, setApplyError] = useState<string | null>(null);

  const statusRef = useRef<OssUpdateStatus | null>(null);
  /** The last phase the job itself reported. */
  const jobPhaseRef = useRef<OssUpdateJobPhase | null>(null);
  /** The bar shows a guess made without an answer: the first phase reported replaces it. */
  const guessedRef = useRef(false);
  const onSeeUpdateRef = useRef(options?.onSeeUpdate);
  const onSeeUpdate = options?.onSeeUpdate;
  // The toast click handler runs long after render; keep the latest callback.
  useLayoutEffect(() => {
    onSeeUpdateRef.current = onSeeUpdate;
  });
  const toastSeenRef = useRef<string | null>(readToastSeen());
  const targetRef = useRef<string | null>(null);
  const fromRef = useRef<string | null>(null);
  const jobTimerRef = useRef<number | null>(null);
  const restartTimerRef = useRef<number | null>(null);
  const succeededTimerRef = useRef<number | null>(null);
  const reloadingRef = useRef(false);
  const cancelledRef = useRef(false);

  const notifyIfUpdateAvailable = (next: OssUpdateStatus) => {
    if (!next.update_available || !next.latest) return;
    // UpdateHoldBanner announces this one.
    if (updateHoldNeedsAttention(next)) return;
    const seen = toastSeenRef.current ?? readToastSeen();
    if (seen === next.latest) return;
    toastSeenRef.current = next.latest;
    writeToastSeen(next.latest);
    toast(i18n.t('updates.toastTitle'), {
      description: i18n.t('updates.toastBody', {
        current: next.current,
        latest: next.latest,
      }),
      action: {
        label: i18n.t('updates.toastSee'),
        onClick: () => {
          if (onSeeUpdateRef.current) {
            onSeeUpdateRef.current();
            return;
          }
          window.location.hash = getSettingsHash('updates');
        },
      },
    });
  };

  const persistStatus = (next: OssUpdateStatus) => {
    statusRef.current = next;
    setStatus(next);
    notifyIfUpdateAvailable(next);
  };

  const stopRestartTimeout = () => {
    if (restartTimerRef.current != null) {
      window.clearTimeout(restartTimerRef.current);
      restartTimerRef.current = null;
    }
  };

  const stopSucceededTimeout = () => {
    if (succeededTimerRef.current != null) {
      window.clearTimeout(succeededTimerRef.current);
      succeededTimerRef.current = null;
    }
  };

  const stopJobPolling = () => {
    if (jobTimerRef.current != null) {
      window.clearInterval(jobTimerRef.current);
      jobTimerRef.current = null;
    }
    stopRestartTimeout();
    stopSucceededTimeout();
  };

  const failRestartTimeout = () => {
    stopJobPolling();
    setApplying(false);
    setShowProgress(true);
    setApplyError(i18n.t('updates.restartTimeout'));
  };

  const armRestartTimeout = () => {
    if (restartTimerRef.current != null) return;
    const kind = statusRef.current?.install_kind ?? readUpdateKind();
    restartTimerRef.current = window.setTimeout(
      () => {
        restartTimerRef.current = null;
        failRestartTimeout();
      },
      kind === 'windows' ? OSS_UPDATE_RESTART_TIMEOUT_WINDOWS_MS : OSS_UPDATE_RESTART_TIMEOUT_MS
    );
  };

  const failSucceededStale = () => {
    stopJobPolling();
    setApplying(false);
    setShowProgress(true);
    setApplyError(i18n.t('updates.versionUnchanged'));
  };

  const armSucceededStaleTimeout = () => {
    if (succeededTimerRef.current != null) return;
    succeededTimerRef.current = window.setTimeout(() => {
      succeededTimerRef.current = null;
      failSucceededStale();
    }, OSS_UPDATE_SUCCEEDED_STALE_MS);
  };

  const flashAndReload = async () => {
    if (reloadingRef.current || cancelledRef.current) return;
    reloadingRef.current = true;
    stopJobPolling();
    setApplying(true);
    setShowProgress(true);
    setApplyError(null);
    setProgressPhase('done');
    setProgressPercent(100);
    await new Promise<void>((resolve) => {
      window.setTimeout(resolve, OSS_UPDATE_RELOAD_FLASH_MS);
    });
    if (!cancelledRef.current) {
      ossUpdateActions.reloadWindow();
    }
  };

  const forgetUpdate = () => {
    clearUpdateTarget();
    targetRef.current = null;
    fromRef.current = null;
  };

  const currentTarget = () =>
    targetRef.current ?? readUpdateTarget() ?? statusRef.current?.latest ?? null;

  /** Within one update the bar only moves forward. */
  const advanceProgress = (percent: number) => {
    setProgressPercent((shown) => Math.max(shown, percent));
  };

  const tickJob = async () => {
    if (reloadingRef.current || cancelledRef.current) return;
    const target = currentTarget();
    if (target) targetRef.current = target;

    try {
      if (typeof api.getUpdates !== 'function') return;
      const data = await api.getUpdates();
      if (cancelledRef.current || !data || typeof data.current !== 'string') return;
      persistStatus(data);

      if (updateIsOver(data.current, target, fromRef.current)) {
        await flashAndReload();
        return;
      }

      if (data.job?.state === 'failed') {
        stopJobPolling();
        setApplying(false);
        setShowProgress(true);
        setApplyError(updateErrorText(data, i18n.t));
        setProgressPhase(data.job.phase);
        advanceProgress(jobProgressPercent(data.job));
        return;
      }

      if (data.job?.state === 'succeeded') {
        setApplying(true);
        setShowProgress(true);
        setApplyError(null);
        setProgressPhase(data.job.phase);
        advanceProgress(jobProgressPercent(data.job));
        stopRestartTimeout();
        armSucceededStaleTimeout();
        return;
      }

      if (data.job?.state === 'applying') {
        stopSucceededTimeout();
        setApplying(true);
        setShowProgress(true);
        setApplyError(null);
        setProgressPhase(data.job.phase);
        if (guessedRef.current && data.job.phase) {
          guessedRef.current = false;
          setProgressPercent(jobProgressPercent(data.job));
        } else {
          advanceProgress(jobProgressPercent(data.job));
        }
        jobPhaseRef.current = data.job.phase;
        if (data.job.phase === 'restarting') {
          armRestartTimeout();
        } else {
          stopRestartTimeout();
        }
      }
    } catch {
      if (cancelledRef.current) return;
      stopSucceededTimeout();
      setApplying(true);
      setShowProgress(true);
      setProgressPhase('restarting');
      // One lost answer during the download is not the restart: the bar waits for the next.
      if (jobPhaseRef.current !== 'preparing' && jobPhaseRef.current !== 'downloading') {
        advanceProgress(PHASE_SPAN.restarting[0]);
      }
      armRestartTimeout();
      try {
        const health = await api.getHealth();
        if (cancelledRef.current) return;
        if (target && versionsMatch(health.app_info?.version, target)) {
          await flashAndReload();
        }
      } catch {
        // API and health are both down — keep waiting until timeout.
      }
    }
  };

  const startJobPolling = () => {
    if (jobTimerRef.current != null) {
      window.clearInterval(jobTimerRef.current);
    }
    void tickJob();
    jobTimerRef.current = window.setInterval(() => {
      void tickJob();
    }, OSS_UPDATE_JOB_POLL_MS);
  };

  const applyLoadedStatus = (data: OssUpdateStatus) => {
    if (cancelledRef.current || !data || typeof data.current !== 'string') return;
    persistStatus(data);
    const stored = readUpdateTarget();
    if (stored && updateIsOver(data.current, stored, readUpdateFrom())) {
      forgetUpdate();
      return;
    }
    if (data.job?.state === 'applying' || stored) {
      targetRef.current = stored ?? data.latest;
      fromRef.current = readUpdateFrom() ?? data.current;
      setShowProgress(true);
      setApplying(true);
      setApplyError(null);
      const fallbackPhase: OssUpdateJobPhase | null =
        data.job.phase ?? (stored ? 'restarting' : null);
      jobPhaseRef.current = data.job.phase;
      guessedRef.current = !data.job.phase;
      setProgressPhase(fallbackPhase);
      setProgressPercent(jobProgressPercent(data.job, fallbackPhase));
      startJobPolling();
    }
  };

  const handleLoadFailure = () => {
    const stored = readUpdateTarget();
    if (!stored || cancelledRef.current) return;
    targetRef.current = stored;
    fromRef.current = readUpdateFrom();
    setShowProgress(true);
    setApplying(true);
    setProgressPhase('restarting');
    setProgressPercent(PHASE_SPAN.restarting[0]);
    guessedRef.current = true;
    startJobPolling();
  };

  // A promise chain rather than async/await: state is only ever set in the
  // callbacks, after the request settles, so effects can call this directly. The
  // executor turns a synchronous throw (or a non-promise mock) into the chain, as
  // the former try/await did.
  const loadStatus = (): Promise<void> => {
    if (typeof api.getUpdates !== 'function') return Promise.resolve();
    return new Promise<OssUpdateStatus>((resolve) => resolve(api.getUpdates()))
      .then(applyLoadedStatus)
      .catch(handleLoadFailure);
  };

  const refresh = useCallback(async () => {
    await loadStatus();
    // eslint-disable-next-line react-hooks/exhaustive-deps -- the helpers only touch refs and state setters, so the first-render closures stay valid
  }, []);

  const checkNow = useCallback(async () => {
    if (typeof api.refreshUpdates !== 'function') {
      await loadStatus();
      return;
    }
    setChecking(true);
    try {
      const data = await api.refreshUpdates();
      if (cancelledRef.current || !data || typeof data.current !== 'string') return;
      persistStatus(data);
    } catch {
      // Catalogue refresh failed — keep the last known status.
    } finally {
      if (!cancelledRef.current) setChecking(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- the helpers only touch refs and state setters, so the first-render closures stay valid
  }, []);

  const apply = useCallback(async () => {
    const known = statusRef.current;
    const latest = known?.latest;
    if (latest) {
      writeUpdateTarget(latest, known.install_kind, known.current);
      targetRef.current = latest;
      fromRef.current = known.current;
    }
    setShowProgress(true);
    setApplying(true);
    setApplyError(null);
    setProgressPhase('preparing');
    setProgressPercent(PHASE_SPAN.preparing[0]);
    jobPhaseRef.current = 'preparing';
    guessedRef.current = false;
    try {
      if (typeof api.applyUpdate !== 'function') {
        startJobPolling();
        return;
      }
      const next = await api.applyUpdate();
      if (cancelledRef.current) return;
      persistStatus(next);
      if (targetRef.current && versionsMatch(next.current, targetRef.current)) {
        await flashAndReload();
        return;
      }
      if (next.job?.state === 'failed') {
        stopJobPolling();
        setApplying(false);
        setApplyError(updateErrorText(next, i18n.t));
        setProgressPhase(next.job.phase);
        advanceProgress(jobProgressPercent(next.job));
        return;
      }
      setProgressPhase(next.job?.phase ?? 'preparing');
      advanceProgress(jobProgressPercent(next.job, next.job?.phase ?? 'preparing'));
      startJobPolling();
    } catch (err) {
      if (cancelledRef.current) return;
      if (isApplyInProgressError(err)) {
        startJobPolling();
        return;
      }
      if (err instanceof ApiError && err.status >= 400 && err.status < 500) {
        // Refused: nothing started, so there is nothing to follow after a reload.
        forgetUpdate();
        setApplying(false);
        setApplyError(err.message);
        return;
      }
      setProgressPhase('restarting');
      startJobPolling();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- the helpers only touch refs and state setters, so the first-render closures stay valid
  }, []);

  const setUpdateSettings = useCallback(async (settings: OssUpdateSettingsPatch) => {
    if (typeof api.patchUpdateSettings !== 'function') return;
    const next = await api.patchUpdateSettings(settings);
    if (!cancelledRef.current) persistStatus(next);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- the helpers only touch refs and state setters, so the first-render closures stay valid
  }, []);

  const setUpdateChannel = useCallback(async (channel: OssUpdateChannel) => {
    try {
      const next = await api.changeUpdateChannel(channel);
      if (!cancelledRef.current) persistStatus(next);
    } catch {
      if (cancelledRef.current) return;
      toast.error(i18n.t('settings.updates.channel.requestFailed'), {
        description: i18n.t('settings.updates.channel.requestFailedHelp'),
      });
      void loadStatus();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- the helpers only touch refs and state setters, so the first-render closures stay valid
  }, []);

  const setAutoUpdate = useCallback(
    async (enabled: boolean) => {
      await setUpdateSettings({ auto_update: enabled });
    },
    [setUpdateSettings]
  );

  const dismissProgress = useCallback(() => {
    setShowProgress((visible) => {
      if (!visible) return false;
      return applying && !applyError ? true : false;
    });
    if (!(applying && !applyError)) {
      // Read and closed: it must not come back when the page is reloaded.
      if (applyError) forgetUpdate();
      setApplyError(null);
    }
  }, [applyError, applying]);

  const enabled = options?.enabled ?? true;
  useEffect(() => {
    if (!enabled) return;
    cancelledRef.current = false;
    void loadStatus();
    const timer = window.setInterval(() => {
      if (jobTimerRef.current != null) return;
      void loadStatus();
    }, OSS_UPDATE_POLL_MS);
    return () => {
      cancelledRef.current = true;
      window.clearInterval(timer);
      stopJobPolling();
    };
    // Polling helpers close over refs so they stay current.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [enabled]);

  const channelPending = status?.channel_change?.state === 'pending';
  useEffect(() => {
    if (!channelPending) return;
    const timer = window.setInterval(() => void loadStatus(), OSS_UPDATE_CHANNEL_POLL_MS);
    return () => {
      window.clearInterval(timer);
      window.setTimeout(() => {
        if (!cancelledRef.current) void loadStatus();
      }, OSS_UPDATE_CHANNEL_SETTLE_MS);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- the helpers only touch refs and state setters
  }, [channelPending]);

  return {
    status,
    refresh,
    checkNow,
    apply,
    setAutoUpdate,
    setUpdateSettings,
    setUpdateChannel,
    showProgress,
    applying,
    checking,
    progressPercent,
    progressPhase,
    applyError,
    dismissProgress,
  };
}
