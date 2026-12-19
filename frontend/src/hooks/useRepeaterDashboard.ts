import { useState, useCallback, useRef, useEffect } from 'react';
import { ApiError, api, formatApiError, getApiErrorCode } from '../api';
import { toast } from '../components/ui/sonner';
import i18n from '../i18n';
import { loadPersistedDashboard, persistDashboard } from '../utils/repeaterDashboardStore';
import {
  forgetRepeaterSession,
  hasRememberedRepeaterSession,
  rememberRepeaterSession,
} from '../utils/repeaterSession';
import type {
  Conversation,
  PaneName,
  PaneState,
  RepeaterStatusResponse,
  RepeaterNeighborsResponse,
  RepeaterAclResponse,
  RepeaterNodeInfoResponse,
  RepeaterRadioSettingsResponse,
  RepeaterAdvertIntervalsResponse,
  RepeaterOwnerInfoResponse,
  RepeaterLppTelemetryResponse,
  RepeaterRegionsResponse,
  LoomGuardStatsRequest,
  LoomGuardStatsResponse,
  LoomGuardSettingsResponse,
  LoomGuardSettingUpdateResponse,
  CommandResponse,
  ServerLoginRole,
} from '../types';
import {
  buildServerLoginAttemptFromError,
  buildServerLoginAttemptFromResponse,
  isKnownNonAdminRole,
  parseServerLoginRole,
  sessionRoleFromResponse,
  type ServerLoginAttemptState,
} from '../utils/serverLoginState';
import { detectedFirmwareVersion, isLoomGuardFirmware } from '../utils/loomguard';
import { hourTabs, shownHour, statusUptime, type HourChoice } from '../utils/loomguardHours';

const MAX_RETRIES = 3;
// Panes sent once, never retried. Each LoomGuard stats request spends the
// repeater's guest budget (a few replies, shared by every guest).
const SINGLE_ATTEMPT_PANES: ReadonlySet<PaneName> = new Set<PaneName>(['loomguardStats']);
const RETRY_DELAY_MS = 2000;
const MAX_CACHED_REPEATERS = 20;

/** The API names panes in snake_case; the dashboard state uses camelCase. */
const API_PANE_TO_STATE: Record<string, PaneName | undefined> = {
  status: 'status',
  node_info: 'nodeInfo',
  neighbors: 'neighbors',
  acl: 'acl',
  radio_settings: 'radioSettings',
  advert_intervals: 'advertIntervals',
  owner_info: 'ownerInfo',
  lpp_telemetry: 'lppTelemetry',
  regions: 'regions',
  loomguard_stats: 'loomguardStats',
  loomguard_settings: 'loomguardSettings',
};
const MAX_STORED_CONSOLE_ENTRIES = 100;

/**
 * Panes the firmware answers only for an admin login: three are CLI batches and
 * the ACL is a request `simple_repeater` serves to admins only. A guest gets no
 * reply, so each used to wait out its timeouts. With a known non-admin role they
 * fail at once with a hint instead of reaching the radio. Owner info and regions
 * stay: their main request works for guests, and the backend skips their CLI part.
 * LoomGuard settings are CLI keys too; LoomGuard stats follow the guest rules.
 */
export const ADMIN_ONLY_PANES: ReadonlySet<PaneName> = new Set<PaneName>([
  'nodeInfo',
  'radioSettings',
  'advertIntervals',
  'acl',
  'loomguardSettings',
]);

const PANE_NAMES: readonly PaneName[] = [
  'status',
  'nodeInfo',
  'neighbors',
  'acl',
  'radioSettings',
  'advertIntervals',
  'ownerInfo',
  'lppTelemetry',
  'regions',
  'loomguardStats',
  'loomguardSettings',
];

export const REPEATER_CONSOLE_HISTORY_KEY_PREFIX = 'meshloom-repeater-console-history';

interface ConsoleEntry {
  command: string;
  response: string;
  timestamp: number;
  outgoing: boolean;
}

function consoleHistoryStorageKey(publicKey: string): string {
  return `${REPEATER_CONSOLE_HISTORY_KEY_PREFIX}:${publicKey}`;
}

function isConsoleEntry(value: unknown): value is ConsoleEntry {
  if (!value || typeof value !== 'object') return false;
  const entry = value as Record<string, unknown>;
  return (
    typeof entry.command === 'string' &&
    typeof entry.response === 'string' &&
    typeof entry.timestamp === 'number' &&
    typeof entry.outgoing === 'boolean'
  );
}

function loadStoredConsoleHistory(publicKey: string): ConsoleEntry[] {
  try {
    const raw = localStorage.getItem(consoleHistoryStorageKey(publicKey));
    if (!raw) return [];
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed.filter(isConsoleEntry).slice(-MAX_STORED_CONSOLE_ENTRIES);
  } catch {
    return [];
  }
}

function saveStoredConsoleHistory(publicKey: string, history: ConsoleEntry[]): void {
  try {
    localStorage.setItem(
      consoleHistoryStorageKey(publicKey),
      JSON.stringify(history.slice(-MAX_STORED_CONSOLE_ENTRIES))
    );
  } catch {
    // localStorage may be unavailable
  }
}

interface PaneData {
  status: RepeaterStatusResponse | null;
  nodeInfo: RepeaterNodeInfoResponse | null;
  neighbors: RepeaterNeighborsResponse | null;
  acl: RepeaterAclResponse | null;
  radioSettings: RepeaterRadioSettingsResponse | null;
  advertIntervals: RepeaterAdvertIntervalsResponse | null;
  ownerInfo: RepeaterOwnerInfoResponse | null;
  lppTelemetry: RepeaterLppTelemetryResponse | null;
  regions: RepeaterRegionsResponse | null;
  loomguardStats: LoomGuardStatsResponse | null;
  loomguardSettings: LoomGuardSettingsResponse | null;
}

interface RepeaterDashboardCacheEntry {
  loggedIn: boolean;
  sessionRole: ServerLoginRole | null;
  loginError: string | null;
  lastLoginAttempt: ServerLoginAttemptState | null;
  paneData: PaneData;
  paneStates: Record<PaneName, PaneState>;
  consoleHistory: ConsoleEntry[];
}

const INITIAL_PANE_STATE: PaneState = { loading: false, attempt: 0, error: null, fetched_at: null };

function createInitialPaneStates(): Record<PaneName, PaneState> {
  return Object.fromEntries(PANE_NAMES.map((pane) => [pane, { ...INITIAL_PANE_STATE }])) as Record<
    PaneName,
    PaneState
  >;
}

function createInitialPaneData(): PaneData {
  return {
    status: null,
    nodeInfo: null,
    neighbors: null,
    acl: null,
    radioSettings: null,
    advertIntervals: null,
    ownerInfo: null,
    lppTelemetry: null,
    regions: null,
    loomguardStats: null,
    loomguardSettings: null,
  };
}

const repeaterDashboardCache = new Map<string, RepeaterDashboardCacheEntry>();

function getLoginToastTitle(status: string): string {
  switch (status) {
    case 'timeout':
      return i18n.t('toast.loginNotHeard');
    case 'error':
      return i18n.t('toast.loginNotConfirmed');
    default:
      return i18n.t('toast.repeaterLoginNotConfirmed');
  }
}

const PANE_LABEL_KEYS: Record<PaneName, string> = {
  status: 'repeater.telemetry',
  nodeInfo: 'repeater.nodeInfo',
  neighbors: 'repeater.neighbors',
  radioSettings: 'repeater.radioSettings',
  acl: 'repeater.acl',
  advertIntervals: 'repeater.advertIntervals',
  ownerInfo: 'repeater.ownerInfo',
  lppTelemetry: 'repeater.lppSensors',
  regions: 'repeater.regions',
  loomguardStats: 'loomguard.title',
  loomguardSettings: 'loomguard.settings.title',
};

// A dashboard persisted by an older version lacks the panes added since: fill them in.
function clonePaneData(data: Partial<PaneData>): PaneData {
  return { ...createInitialPaneData(), ...data };
}

function normalizePaneStates(
  paneStates: Partial<Record<PaneName, PaneState>>
): Record<PaneName, PaneState> {
  return Object.fromEntries(
    PANE_NAMES.map((pane) => [pane, { ...INITIAL_PANE_STATE, ...paneStates[pane], loading: false }])
  ) as Record<PaneName, PaneState>;
}

function cloneConsoleHistory(consoleHistory: ConsoleEntry[]): ConsoleEntry[] {
  return consoleHistory.map((entry) => ({ ...entry }));
}

function getCachedState(publicKey: string | null): RepeaterDashboardCacheEntry | null {
  if (!publicKey) return null;
  const cached = repeaterDashboardCache.get(publicKey);
  if (!cached) {
    // Cold cache — a reload, typically. Reopen on what the repeater last told us
    // rather than on nine empty panes.
    const persisted = loadPersistedDashboard<
      RepeaterDashboardCacheEntry['paneData'],
      RepeaterDashboardCacheEntry['paneStates']
    >(publicKey);
    if (!persisted) return null;
    return {
      loggedIn: persisted.loggedIn,
      sessionRole: persisted.role,
      loginError: null,
      lastLoginAttempt: null,
      paneData: clonePaneData(persisted.paneData),
      paneStates: normalizePaneStates(persisted.paneStates),
      // The console keeps its own store; going through the cache must not shadow it.
      consoleHistory: loadStoredConsoleHistory(publicKey),
    };
  }

  repeaterDashboardCache.delete(publicKey);
  repeaterDashboardCache.set(publicKey, cached);

  return {
    loggedIn: cached.loggedIn,
    sessionRole: cached.sessionRole,
    loginError: cached.loginError,
    lastLoginAttempt: cached.lastLoginAttempt,
    paneData: clonePaneData(cached.paneData),
    paneStates: normalizePaneStates(cached.paneStates),
    consoleHistory: cloneConsoleHistory(cached.consoleHistory),
  };
}

function cacheState(publicKey: string, entry: RepeaterDashboardCacheEntry) {
  // Pane values only: the console history already has its own storage.
  persistDashboard(publicKey, {
    loggedIn: entry.loggedIn,
    role: entry.sessionRole,
    paneData: entry.paneData,
    paneStates: entry.paneStates,
  });
  repeaterDashboardCache.delete(publicKey);
  repeaterDashboardCache.set(publicKey, {
    loggedIn: entry.loggedIn,
    sessionRole: entry.sessionRole,
    loginError: entry.loginError,
    lastLoginAttempt: entry.lastLoginAttempt,
    paneData: clonePaneData(entry.paneData),
    paneStates: normalizePaneStates(entry.paneStates),
    consoleHistory: cloneConsoleHistory(entry.consoleHistory),
  });

  if (repeaterDashboardCache.size > MAX_CACHED_REPEATERS) {
    const lruKey = repeaterDashboardCache.keys().next().value as string | undefined;
    if (lruKey) {
      repeaterDashboardCache.delete(lruKey);
    }
  }
}

export function resetRepeaterDashboardCacheForTests() {
  repeaterDashboardCache.clear();
}

// Maps pane name to the API call
function fetchPaneData(publicKey: string, pane: Exclude<PaneName, 'loomguardStats'>) {
  switch (pane) {
    case 'status':
      return api.repeaterStatus(publicKey);
    case 'nodeInfo':
      return api.repeaterNodeInfo(publicKey);
    case 'neighbors':
      return api.repeaterNeighbors(publicKey);
    case 'acl':
      return api.repeaterAcl(publicKey);
    case 'radioSettings':
      return api.repeaterRadioSettings(publicKey);
    case 'advertIntervals':
      return api.repeaterAdvertIntervals(publicKey);
    case 'ownerInfo':
      return api.repeaterOwnerInfo(publicKey);
    case 'lppTelemetry':
      return api.repeaterLppTelemetry(publicKey);
    case 'regions':
      return api.repeaterRegions(publicKey);
    case 'loomguardSettings':
      return api.repeaterLoomGuardSettings(publicKey);
  }
}

export interface UseRepeaterDashboardResult {
  loggedIn: boolean;
  /** Role granted by the last confirmed login, kept with the session; `null` if unknown. */
  sessionRole: ServerLoginRole | null;
  loginLoading: boolean;
  loginError: string | null;
  lastLoginAttempt: ServerLoginAttemptState | null;
  paneData: PaneData;
  paneStates: Record<PaneName, PaneState>;
  consoleHistory: ConsoleEntry[];
  consoleLoading: boolean;
  login: (password: string) => Promise<void>;
  loginAsGuest: () => Promise<void>;
  resetLogin: () => void;
  refreshPane: (pane: PaneName) => Promise<void>;
  loadAll: () => Promise<void>;
  cancelLoadAll: () => void;
  queuedPanes: PaneName[];
  loadAllProgress: { done: number; total: number } | null;
  sendConsoleCommand: (command: string) => Promise<void>;
  sendZeroHopAdvert: () => Promise<void>;
  sendFloodAdvert: () => Promise<void>;
  rebootRepeater: () => Promise<void>;
  syncClock: () => Promise<void>;
  /** LG_STATS pages of one hour; pages omitted reads page 0, then all for an admin. */
  loadLoomGuardStats: (request: LoomGuardStatsRequest) => Promise<void>;
  /** The LoomGuard hour picked, `null` for the one last read. */
  loomGuardHour: HourChoice | null;
  selectLoomGuardHour: (hour: HourChoice | null) => void;
  setLoomGuardSetting: (key: string, value: string) => Promise<LoomGuardSettingUpdateResponse>;
}

interface UseRepeaterDashboardOptions {
  hasAdvertLocation?: boolean;
}

export function useRepeaterDashboard(
  activeConversation: Conversation | null,
  options: UseRepeaterDashboardOptions = {}
): UseRepeaterDashboardResult {
  const conversationId =
    activeConversation && activeConversation.type === 'contact' ? activeConversation.id : null;
  const cachedState = getCachedState(conversationId);

  // The in-memory cache does not survive a reload, which sent people back to the
  // login form on every refresh. Fall back to the remembered flag.
  const [loggedIn, setLoggedIn] = useState(
    cachedState?.loggedIn ?? hasRememberedRepeaterSession(conversationId)
  );
  const [sessionRole, setSessionRole] = useState<ServerLoginRole | null>(
    cachedState?.sessionRole ?? null
  );
  // Read by refreshPane and the console, which can run right after a login in
  // the same tick (the command palette's login + load all) and must see its role.
  const sessionRoleRef = useRef<ServerLoginRole | null>(cachedState?.sessionRole ?? null);
  // The repeater left a whole CLI batch unanswered, session renewal included: the
  // neighbours pane then skips its node info prefetch instead of waiting it out again.
  const cliSilentRef = useRef(false);
  const [loginLoading, setLoginLoading] = useState(false);
  const [loginError, setLoginError] = useState<string | null>(cachedState?.loginError ?? null);
  const [lastLoginAttempt, setLastLoginAttempt] = useState<ServerLoginAttemptState | null>(
    cachedState?.lastLoginAttempt ?? null
  );

  const [paneData, setPaneData] = useState<PaneData>(
    cachedState?.paneData ?? createInitialPaneData
  );
  const [paneStates, setPaneStates] = useState<Record<PaneName, PaneState>>(
    cachedState?.paneStates ?? createInitialPaneStates
  );
  const paneDataRef = useRef<PaneData>(cachedState?.paneData ?? createInitialPaneData());
  const paneStatesRef = useRef<Record<PaneName, PaneState>>(
    cachedState?.paneStates ?? createInitialPaneStates()
  );

  const [consoleHistory, setConsoleHistory] = useState<ConsoleEntry[]>(
    cachedState?.consoleHistory ?? (conversationId ? loadStoredConsoleHistory(conversationId) : [])
  );
  const [consoleLoading, setConsoleLoading] = useState(false);

  // Track which conversation we're operating on to avoid stale updates after
  // unmount. Initialised from activeConversation because the parent renders
  // <RepeaterDashboard key={id}>, so this hook only ever sees one conversation.
  const activeIdRef = useRef(activeConversation?.id ?? null);

  // Guard against setting state after unmount (retry timers firing late)
  const mountedRef = useRef(true);
  useEffect(() => {
    activeIdRef.current = conversationId;
  }, [conversationId]);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  // Hydrate from the server-side cache. This is a plain GET against the database:
  // it never reaches the radio, so the dashboard can open on what the repeater
  // last said — including the neighbours the map needs — instead of nine empty
  // panes and a mesh round trip. Panes already holding a value are left alone.
  useEffect(() => {
    if (!conversationId) return;
    let cancelled = false;

    void api
      .repeaterPaneCache(conversationId)
      .then((cached) => {
        if (cancelled || !mountedRef.current || activeIdRef.current !== conversationId) return;
        const nextData = { ...paneDataRef.current };
        const nextStates = { ...paneStatesRef.current };
        let changed = false;

        for (const [apiPane, entry] of Object.entries(cached)) {
          const pane = API_PANE_TO_STATE[apiPane];
          if (!pane) continue;
          // The server keeps the LoomGuard hours read from any device: its copy wins
          // when it is the later one, so none of them is asked again here.
          const later =
            pane === 'loomguardStats' &&
            entry.fetched_at * 1000 > (nextStates[pane].fetched_at ?? 0);
          if (nextData[pane] != null && !later) continue;
          nextData[pane] = entry.data as never;
          nextStates[pane] = {
            ...nextStates[pane],
            loading: false,
            error: null,
            fetched_at: entry.fetched_at * 1000,
          };
          changed = true;
        }

        if (!changed) return;
        paneDataRef.current = nextData;
        paneStatesRef.current = nextStates;
        setPaneData(nextData);
        setPaneStates(nextStates);
      })
      .catch(() => {
        // No cache yet, or the contact is gone: the panes stay as they were.
      });

    return () => {
      cancelled = true;
    };
  }, [conversationId]);

  useEffect(() => {
    if (!conversationId) return;
    cacheState(conversationId, {
      loggedIn,
      sessionRole,
      loginError,
      lastLoginAttempt,
      paneData,
      paneStates,
      consoleHistory,
    });
    saveStoredConsoleHistory(conversationId, consoleHistory);
  }, [
    consoleHistory,
    conversationId,
    loggedIn,
    sessionRole,
    loginError,
    lastLoginAttempt,
    paneData,
    paneStates,
  ]);

  useEffect(() => {
    paneDataRef.current = paneData;
  }, [paneData]);

  useEffect(() => {
    paneStatesRef.current = paneStates;
  }, [paneStates]);

  const getPublicKey = useCallback((): string | null => {
    if (!activeConversation || activeConversation.type !== 'contact') return null;
    return activeConversation.id;
  }, [activeConversation]);

  const login = useCallback(
    async (password: string) => {
      const publicKey = getPublicKey();
      if (!publicKey) return;
      const conversationId = publicKey;
      const method = password.trim().length > 0 ? 'password' : 'blank';

      setLoginLoading(true);
      setLoginError(null);
      try {
        const result = await api.repeaterLogin(publicKey, password);
        if (activeIdRef.current !== conversationId) return;
        cliSilentRef.current = false;
        const role = sessionRoleFromResponse(result);
        sessionRoleRef.current = role;
        setSessionRole(role);
        setLastLoginAttempt(buildServerLoginAttemptFromResponse(method, result, 'repeater'));
        setLoggedIn(true);
        rememberRepeaterSession(publicKey);
        if (!result.authenticated) {
          const msg = result.message ?? i18n.t('repeater.loginNotConfirmed');
          setLoginError(msg);
          toast.error(getLoginToastTitle(result.status), { description: msg });
        }
      } catch (err) {
        if (activeIdRef.current !== conversationId) return;
        const msg = err instanceof Error ? err.message : i18n.t('toast.loginFailed');
        sessionRoleRef.current = null;
        setSessionRole(null);
        setLastLoginAttempt(buildServerLoginAttemptFromError(method, msg, 'repeater'));
        setLoggedIn(true);
        rememberRepeaterSession(publicKey);
        setLoginError(msg);
        toast.error(i18n.t('toast.loginRequestFailed'), {
          description: i18n.t('toast.loginRequestFailedDetail', { message: msg }),
        });
      } finally {
        if (activeIdRef.current === conversationId) {
          setLoginLoading(false);
        }
      }
    },
    [getPublicKey]
  );

  const loginAsGuest = useCallback(async () => {
    await login('');
  }, [login]);

  // Return to the login form (e.g. after a mistyped password).
  const resetLogin = useCallback(() => {
    sessionRoleRef.current = null;
    setSessionRole(null);
    setLoggedIn(false);
    setLoginError(null);
    setLastLoginAttempt(null);
    forgetRepeaterSession(getPublicKey());
  }, [getPublicKey]);

  // The LoomGuard hour picked: nothing is asked for it. A read that comes back shows
  // the hour it was about, so it clears the pick.
  const [loomGuardHour, setLoomGuardHour] = useState<HourChoice | null>(null);
  const loomGuardHourRef = useRef<HourChoice | null>(null);
  const selectLoomGuardHour = useCallback((hour: HourChoice | null) => {
    loomGuardHourRef.current = hour;
    setLoomGuardHour(hour);
  }, []);
  const loomGuardTabs = useCallback(() => {
    const { loomguardStats, status } = paneDataRef.current;
    const uptime = statusUptime(status, paneStatesRef.current.status.fetched_at);
    return hourTabs(loomguardStats, uptime, Date.now());
  }, []);
  /** Load All reads the hour the block shows, wherever it has slid to since. */
  const shownLoomGuardOffset = useCallback(() => {
    const shown = shownHour(
      loomGuardTabs(),
      paneDataRef.current.loomguardStats,
      loomGuardHourRef.current
    );
    return shown.missing ? 0 : shown.offset;
  }, [loomGuardTabs]);
  /** One read. Without any figure in return, the block stays on the hour asked. */
  const readLoomGuardStats = useCallback(
    async (publicKey: string, request: LoomGuardStatsRequest) => {
      const offset = request.slot_offset ?? 1;
      const asked = { offset, startS: loomGuardTabs()[offset]?.startS ?? null };
      const data = await api.repeaterLoomGuardStats(publicKey, request);
      if (mountedRef.current && activeIdRef.current === publicKey) {
        selectLoomGuardHour(data.slot_start_uptime_s != null ? null : asked);
      }
      return data;
    },
    [loomGuardTabs, selectLoomGuardHour]
  );

  const refreshPane = useCallback(
    async (pane: PaneName) => {
      const publicKey = getPublicKey();
      if (!publicKey) return;
      const conversationId = publicKey;

      // A known guest (or read-only) session gets no reply to an admin-only pane:
      // say so at once instead of three timed-out attempts.
      const adminRefused = (pane: PaneName) =>
        ADMIN_ONLY_PANES.has(pane) && isKnownNonAdminRole(sessionRoleRef.current);

      // Retry loop for one pane. A local function (not a recursive refreshPane call)
      // so the neighbors pane can prefetch nodeInfo through it first.
      const runAttempts = async (pane: PaneName) => {
        if (adminRefused(pane)) {
          const refusedState = {
            loading: false,
            attempt: 0,
            error: i18n.t('repeater.adminRequired'),
            fetched_at: paneStatesRef.current[pane].fetched_at ?? null,
          };
          paneStatesRef.current = { ...paneStatesRef.current, [pane]: refusedState };
          setPaneStates((prev) => ({ ...prev, [pane]: refusedState }));
          return;
        }
        const maxAttempts = SINGLE_ATTEMPT_PANES.has(pane) ? 1 : MAX_RETRIES;
        for (let attempt = 1; attempt <= maxAttempts; attempt++) {
          if (!mountedRef.current || activeIdRef.current !== conversationId) return;

          const loadingState = {
            loading: true,
            attempt,
            error: null,
            fetched_at: paneStatesRef.current[pane].fetched_at ?? null,
          };
          paneStatesRef.current = {
            ...paneStatesRef.current,
            [pane]: loadingState,
          };
          setPaneStates((prev) => ({
            ...prev,
            [pane]: loadingState,
          }));

          try {
            const data = await (pane === 'loomguardStats'
              ? readLoomGuardStats(publicKey, { slot_offset: shownLoomGuardOffset() })
              : fetchPaneData(publicKey, pane));
            if (!mountedRef.current || activeIdRef.current !== conversationId) return;

            paneDataRef.current = {
              ...paneDataRef.current,
              [pane]: data,
            };
            const successState = {
              loading: false,
              attempt,
              error: null,
              fetched_at: Date.now(),
            };
            paneStatesRef.current = {
              ...paneStatesRef.current,
              [pane]: successState,
            };

            setPaneData((prev) => ({ ...prev, [pane]: data }));
            setPaneStates((prev) => ({
              ...prev,
              [pane]: successState,
            }));
            if (pane === 'nodeInfo') cliSilentRef.current = false;
            return; // Success
          } catch (err) {
            if (!mountedRef.current || activeIdRef.current !== conversationId) return;

            const msg = formatApiError(err, i18n.t) || i18n.t('toast.requestFailed');
            const coded = err instanceof ApiError ? getApiErrorCode(err.detail) : null;
            if (coded?.code === 'repeater_cli_no_reply') cliSilentRef.current = true;
            if (coded?.code === 'repeater_admin_required') {
              // A resumed session can hold a role the repeater no longer grants (or
              // none): the server has just learnt the real one.
              const role = parseServerLoginRole(coded.params.role);
              sessionRoleRef.current = role;
              setSessionRole(role);
            }
            // 4xx means the request itself failed (e.g. 422 mesh timeout); retrying
            // just floods the mesh with duplicate requests.
            const retryable = !(err instanceof ApiError && err.status >= 400 && err.status < 500);

            if (attempt === maxAttempts || !retryable) {
              const errorState = {
                loading: false,
                attempt,
                error: msg,
                fetched_at: paneStatesRef.current[pane].fetched_at ?? null,
              };
              paneStatesRef.current = {
                ...paneStatesRef.current,
                [pane]: errorState,
              };
              setPaneStates((prev) => ({
                ...prev,
                [pane]: errorState,
              }));
              toast.error(
                i18n.t('toast.fetchPaneFailed', { pane: i18n.t(PANE_LABEL_KEYS[pane]) }),
                {
                  description: msg,
                }
              );
              return;
            } else {
              // Wait before retrying
              await new Promise((r) => setTimeout(r, RETRY_DELAY_MS));
            }
          }
        }
      };

      if (
        pane === 'neighbors' &&
        !options.hasAdvertLocation &&
        !adminRefused('nodeInfo') &&
        !cliSilentRef.current
      ) {
        const nodeInfoState = paneStatesRef.current.nodeInfo;
        const nodeInfoData = paneDataRef.current.nodeInfo;
        const needsNodeInfoPrefetch =
          nodeInfoState.error !== null ||
          (nodeInfoState.fetched_at == null && nodeInfoData == null);

        if (needsNodeInfoPrefetch) {
          await runAttempts('nodeInfo');
          if (!mountedRef.current || activeIdRef.current !== conversationId) return;
        }
      }

      await runAttempts(pane);
    },
    [getPublicKey, options.hasAdvertLocation, readLoomGuardStats, shownLoomGuardOffset]
  );

  // Load-all is serial by necessity (parallel calls just queue behind the radio
  // lock), so only one pane ever spins while the rest sit at "not fetched" —
  // indistinguishable from panes where nothing was asked for. Expose what is
  // queued, how far along the run is, and a way out: nine panes times three
  // attempts times a ten-second timeout is minutes of waiting.
  const [queuedPanes, setQueuedPanes] = useState<PaneName[]>([]);
  const [loadAllProgress, setLoadAllProgress] = useState<{ done: number; total: number } | null>(
    null
  );
  const cancelLoadAllRef = useRef(false);

  const cancelLoadAll = useCallback(() => {
    cancelLoadAllRef.current = true;
  }, []);

  const loadAll = useCallback(async () => {
    const basePanes: PaneName[] = [
      'status',
      'nodeInfo',
      'neighbors',
      'radioSettings',
      'acl',
      'advertIntervals',
      'ownerInfo',
      'lppTelemetry',
      'regions',
    ];
    // The LoomGuard panes join once owner info or radio settings named a LoomGuard
    // firmware: known before the run, or learnt by the panes just read.
    const loomGuardPanes = (): PaneName[] => {
      if (!isLoomGuardFirmware(detectedFirmwareVersion(paneDataRef.current))) return [];
      return isKnownNonAdminRole(sessionRoleRef.current)
        ? ['loomguardStats']
        : ['loomguardStats', 'loomguardSettings'];
    };
    const panes: PaneName[] = [...basePanes, ...loomGuardPanes()];
    const markQueued = (pending: PaneName[]) => {
      const pendingSet = new Set(pending);
      const next = { ...paneStatesRef.current };
      for (const pane of panes) {
        next[pane] = { ...next[pane], queued: pendingSet.has(pane) };
      }
      paneStatesRef.current = next;
      setPaneStates(next);
    };

    cancelLoadAllRef.current = false;
    setQueuedPanes(panes);
    markQueued(panes);
    setLoadAllProgress({ done: 0, total: panes.length });
    try {
      for (let i = 0; i < panes.length; i++) {
        // Stopping ends the queue; it cannot recall a request already on the air.
        if (cancelLoadAllRef.current || !mountedRef.current) break;
        const pending = panes.slice(i + 1);
        setQueuedPanes(pending);
        markQueued(pending);
        await refreshPane(panes[i]);
        if (i === basePanes.length - 1 && panes.length === basePanes.length) {
          panes.push(...loomGuardPanes());
        }
        setLoadAllProgress({ done: i + 1, total: panes.length });
      }
    } finally {
      setQueuedPanes([]);
      markQueued([]);
      setLoadAllProgress(null);
      cancelLoadAllRef.current = false;
    }
  }, [refreshPane]);

  const sendConsoleCommand = useCallback(
    async (command: string) => {
      const publicKey = getPublicKey();
      if (!publicKey) return;
      const conversationId = publicKey;

      const now = Math.floor(Date.now() / 1000);

      // Add outgoing command entry
      setConsoleHistory((prev) => [
        ...prev,
        { command, response: '', timestamp: now, outgoing: true },
      ]);

      // The firmware ignores every CLI command from a non-admin login, so the
      // console would only wait out its timeout. Say so instead of sending it.
      if (isKnownNonAdminRole(sessionRoleRef.current)) {
        setConsoleHistory((prev) => [
          ...prev,
          {
            command,
            response: i18n.t('repeater.consoleAdminRequired'),
            timestamp: now,
            outgoing: false,
          },
        ]);
        return;
      }

      setConsoleLoading(true);
      try {
        const result: CommandResponse = await api.sendRepeaterCommand(publicKey, command);
        if (activeIdRef.current !== conversationId) return;

        setConsoleHistory((prev) => [
          ...prev,
          {
            command,
            response: result.response,
            timestamp: result.sender_timestamp ?? now,
            outgoing: false,
          },
        ]);
      } catch (err) {
        if (activeIdRef.current !== conversationId) return;
        const msg = err instanceof Error ? err.message : i18n.t('toast.commandFailed');
        setConsoleHistory((prev) => [
          ...prev,
          {
            command,
            response: i18n.t('repeater.consoleError', { message: msg }),
            timestamp: now,
            outgoing: false,
          },
        ]);
      } finally {
        if (activeIdRef.current === conversationId) {
          setConsoleLoading(false);
        }
      }
    },
    [getPublicKey]
  );

  const loadLoomGuardStats = useCallback(
    async (request: LoomGuardStatsRequest) => {
      const publicKey = getPublicKey();
      if (!publicKey) return;
      const conversationId = publicKey;
      const setState = (state: PaneState) => {
        paneStatesRef.current = { ...paneStatesRef.current, loomguardStats: state };
        setPaneStates((prev) => ({ ...prev, loomguardStats: state }));
      };
      const previousFetchedAt = paneStatesRef.current.loomguardStats.fetched_at ?? null;
      setState({ loading: true, attempt: 1, error: null, fetched_at: previousFetchedAt });
      try {
        // One attempt: every LG_STATS request spends the repeater's guest budget.
        const data = await readLoomGuardStats(publicKey, request);
        if (!mountedRef.current || activeIdRef.current !== conversationId) return;
        paneDataRef.current = { ...paneDataRef.current, loomguardStats: data };
        setPaneData((prev) => ({ ...prev, loomguardStats: data }));
        setState({ loading: false, attempt: 1, error: null, fetched_at: Date.now() });
      } catch (err) {
        if (!mountedRef.current || activeIdRef.current !== conversationId) return;
        const msg = err instanceof Error ? err.message : i18n.t('toast.requestFailed');
        setState({ loading: false, attempt: 1, error: msg, fetched_at: previousFetchedAt });
        toast.error(i18n.t('toast.fetchPaneFailed', { pane: i18n.t('loomguard.title') }), {
          description: formatApiError(err, i18n.t) || msg,
        });
      }
    },
    [getPublicKey, readLoomGuardStats]
  );

  const setLoomGuardSetting = useCallback(
    async (key: string, value: string): Promise<LoomGuardSettingUpdateResponse> => {
      const publicKey = getPublicKey();
      if (!publicKey) throw new Error(i18n.t('toast.requestFailed'));
      const result = await api.repeaterLoomGuardSetSetting(publicKey, key, value);
      if (activeIdRef.current !== publicKey) return result;
      const current = paneDataRef.current.loomguardSettings;
      // A key this build turns out not to know (or cannot run) leaves the form.
      const gone = result.outcome === 'absent' || result.outcome === 'unavailable';
      if (current && (gone || result.settings.length > 0)) {
        const updated = new Map(result.settings.map((setting) => [setting.key, setting]));
        const next: LoomGuardSettingsResponse = {
          ...current,
          settings: current.settings
            .filter((setting) => !(gone && setting.key === key))
            .map((setting) => updated.get(setting.key) ?? setting),
        };
        paneDataRef.current = { ...paneDataRef.current, loomguardSettings: next };
        setPaneData((prev) => ({ ...prev, loomguardSettings: next }));
      }
      return result;
    },
    [getPublicKey]
  );

  const sendZeroHopAdvert = useCallback(async () => {
    await sendConsoleCommand('advert.zerohop');
  }, [sendConsoleCommand]);

  const sendFloodAdvert = useCallback(async () => {
    await sendConsoleCommand('advert');
  }, [sendConsoleCommand]);

  const rebootRepeater = useCallback(async () => {
    await sendConsoleCommand('reboot');
  }, [sendConsoleCommand]);

  const syncClock = useCallback(async () => {
    const epochSeconds = Math.floor(Date.now() / 1000);
    await sendConsoleCommand(`time ${epochSeconds}`);
  }, [sendConsoleCommand]);

  return {
    loggedIn,
    sessionRole,
    loginLoading,
    loginError,
    lastLoginAttempt,
    paneData,
    paneStates,
    consoleHistory,
    consoleLoading,
    login,
    loginAsGuest,
    resetLogin,
    refreshPane,
    loadAll,
    cancelLoadAll,
    queuedPanes,
    loadAllProgress,
    sendConsoleCommand,
    sendZeroHopAdvert,
    sendFloodAdvert,
    rebootRepeater,
    syncClock,
    loadLoomGuardStats,
    loomGuardHour,
    selectLoomGuardHour,
    setLoomGuardSetting,
  };
}
