import { StrictMode, createElement, type ReactNode } from 'react';
import { describe, it, expect, vi, beforeEach, type Mock } from 'vitest';
import { renderHook, act, waitFor } from '@testing-library/react';
import {
  REPEATER_CONSOLE_HISTORY_KEY_PREFIX,
  resetRepeaterDashboardCacheForTests,
  useRepeaterDashboard,
} from '../hooks/useRepeaterDashboard';
import type { Conversation } from '../types';
import i18n from '../i18n';
import fEn from '../i18n/locales/slices/f.en.json';
import fFr from '../i18n/locales/slices/f.fr.json';

i18n.addResourceBundle('en', 'translation', fEn, true, true);
i18n.addResourceBundle('fr', 'translation', fFr, true, true);

// Mock the api module
vi.mock('../api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api')>()),
  api: {
    repeaterLogin: vi.fn(),
    repeaterStatus: vi.fn(),
    repeaterNodeInfo: vi.fn(),
    // Reading the server-side cache is a plain GET; the dashboard hydrates from it
    // on mount, so every test needs it present.
    repeaterPaneCache: vi.fn().mockResolvedValue({}),
    repeaterNeighbors: vi.fn(),
    repeaterAcl: vi.fn(),
    repeaterRadioSettings: vi.fn(),
    repeaterAdvertIntervals: vi.fn(),
    repeaterOwnerInfo: vi.fn(),
    repeaterLppTelemetry: vi.fn(),
    repeaterRegions: vi.fn(),
    repeaterLoomGuardStats: vi.fn(),
    repeaterLoomGuardSettings: vi.fn(),
    repeaterLoomGuardSetSetting: vi.fn(),
    sendRepeaterCommand: vi.fn(),
  },
}));

// Mock sonner toast
vi.mock('../components/ui/sonner', () => ({
  toast: {
    success: vi.fn(),
    error: vi.fn(),
    warning: vi.fn(),
  },
}));

// Get mock reference — cast to Record<string, Mock> for type-safe mock method access
const { api: _rawApi } = await import('../api');
const mockApi = _rawApi as unknown as Record<string, Mock>;
const { ApiError } = await import('../api');
const { toast } = await import('../components/ui/sonner');
const mockToast = toast as unknown as Record<string, Mock>;

const REPEATER_KEY = 'aa'.repeat(32);

const repeaterConversation: Conversation = {
  type: 'contact',
  id: REPEATER_KEY,
  name: 'TestRepeater',
};

describe('useRepeaterDashboard', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    resetRepeaterDashboardCacheForTests();
    localStorage.clear();
  });

  it('starts with logged out state', () => {
    const { result } = renderHook(() => useRepeaterDashboard(repeaterConversation));
    expect(result.current.loggedIn).toBe(false);
    expect(result.current.loginLoading).toBe(false);
    expect(result.current.loginError).toBe(null);
  });

  it('login sets loggedIn on success', async () => {
    mockApi.repeaterLogin.mockResolvedValueOnce({
      status: 'ok',
      authenticated: true,
      message: null,
    });

    const { result } = renderHook(() => useRepeaterDashboard(repeaterConversation));

    await act(async () => {
      await result.current.login('secret');
    });

    expect(result.current.loggedIn).toBe(true);
    expect(result.current.loginError).toBe(null);
    expect(result.current.lastLoginAttempt?.heardBack).toBe(true);
    expect(result.current.lastLoginAttempt?.outcome).toBe('confirmed');
    expect(mockApi.repeaterLogin).toHaveBeenCalledWith(REPEATER_KEY, 'secret');
  });

  it('login sets error on failure', async () => {
    mockApi.repeaterLogin.mockResolvedValueOnce({
      status: 'error',
      authenticated: false,
      message: 'Auth failed',
    });

    const { result } = renderHook(() => useRepeaterDashboard(repeaterConversation));

    await act(async () => {
      await result.current.login('bad');
    });

    expect(result.current.loggedIn).toBe(true);
    expect(result.current.loginError).toBe('Auth failed');
    expect(result.current.lastLoginAttempt?.heardBack).toBe(true);
    expect(result.current.lastLoginAttempt?.outcome).toBe('not_confirmed');
    expect(mockToast.error).toHaveBeenCalledWith(i18n.t('toast.loginNotConfirmed'), {
      description: 'Auth failed',
    });
  });

  it('loginAsGuest calls login with empty password', async () => {
    mockApi.repeaterLogin.mockResolvedValueOnce({
      status: 'ok',
      authenticated: true,
      message: null,
    });

    const { result } = renderHook(() => useRepeaterDashboard(repeaterConversation));

    await act(async () => {
      await result.current.loginAsGuest();
    });

    expect(mockApi.repeaterLogin).toHaveBeenCalledWith(REPEATER_KEY, '');
    expect(result.current.loggedIn).toBe(true);
  });

  it('login still opens dashboard when request rejects', async () => {
    mockApi.repeaterLogin.mockRejectedValueOnce(new Error('Network error'));

    const { result } = renderHook(() => useRepeaterDashboard(repeaterConversation));

    await act(async () => {
      await result.current.login('secret');
    });

    expect(result.current.loggedIn).toBe(true);
    expect(result.current.loginError).toBe('Network error');
    expect(result.current.lastLoginAttempt?.heardBack).toBe(false);
    expect(result.current.lastLoginAttempt?.outcome).toBe('request_failed');
    expect(mockToast.error).toHaveBeenCalledWith(i18n.t('toast.loginRequestFailed'), {
      description: i18n.t('toast.loginRequestFailedDetail', { message: 'Network error' }),
    });
  });

  it('refreshPane stores data on success', async () => {
    const statusData = {
      battery_volts: 4.2,
      tx_queue_len: 0,
      noise_floor_dbm: -120,
      last_rssi_dbm: -85,
      last_snr_db: 7.5,
      packets_received: 100,
      packets_sent: 50,
      airtime_seconds: 600,
      rx_airtime_seconds: 1200,
      uptime_seconds: 86400,
      sent_flood: 10,
      sent_direct: 40,
      recv_flood: 30,
      recv_direct: 70,
      flood_dups: 1,
      direct_dups: 0,
      full_events: 0,
    };
    mockApi.repeaterStatus.mockResolvedValueOnce(statusData);

    const { result } = renderHook(() => useRepeaterDashboard(repeaterConversation));

    await act(async () => {
      await result.current.refreshPane('status');
    });

    expect(result.current.paneData.status).toEqual(statusData);
    expect(result.current.paneStates.status.loading).toBe(false);
    expect(result.current.paneStates.status.error).toBe(null);
    expect(result.current.paneStates.status.fetched_at).toEqual(expect.any(Number));
  });

  it('refreshPane still issues requests under StrictMode remount probing', async () => {
    const statusData = { battery_volts: 4.2 };
    mockApi.repeaterStatus.mockResolvedValueOnce(statusData);

    const wrapper = ({ children }: { children: ReactNode }) =>
      createElement(StrictMode, null, children);

    const { result } = renderHook(() => useRepeaterDashboard(repeaterConversation), { wrapper });

    await act(async () => {
      await result.current.refreshPane('status');
    });

    expect(mockApi.repeaterStatus).toHaveBeenCalledTimes(1);
    expect(result.current.paneData.status).toEqual(statusData);
  });

  it('refreshPane retries up to 3 times', async () => {
    mockApi.repeaterStatus.mockRejectedValueOnce(new Error('fail1'));
    mockApi.repeaterStatus.mockRejectedValueOnce(new Error('fail2'));
    mockApi.repeaterStatus.mockRejectedValueOnce(new Error('fail3'));

    const { result } = renderHook(() => useRepeaterDashboard(repeaterConversation));

    await act(async () => {
      await result.current.refreshPane('status');
    });

    expect(mockApi.repeaterStatus).toHaveBeenCalledTimes(3);
    expect(result.current.paneStates.status.error).toBe('fail3');
    expect(result.current.paneData.status).toBe(null);
  });

  it('refreshPane does not retry a 422 mesh timeout', async () => {
    mockApi.repeaterStatus.mockRejectedValue(new ApiError('No telemetry response', 422));

    const { result } = renderHook(() => useRepeaterDashboard(repeaterConversation));

    await act(async () => {
      await result.current.refreshPane('status');
    });

    expect(mockApi.repeaterStatus).toHaveBeenCalledTimes(1);
    expect(result.current.paneStates.status.error).toBe('No telemetry response');
  });

  it('refreshPane succeeds on second attempt', async () => {
    const statusData = { battery_volts: 3.7 };
    mockApi.repeaterStatus.mockRejectedValueOnce(new Error('fail1'));
    mockApi.repeaterStatus.mockResolvedValueOnce(statusData);

    const { result } = renderHook(() => useRepeaterDashboard(repeaterConversation));

    await act(async () => {
      await result.current.refreshPane('status');
    });

    expect(mockApi.repeaterStatus).toHaveBeenCalledTimes(2);
    expect(result.current.paneData.status).toEqual(statusData);
    expect(result.current.paneStates.status.error).toBe(null);
  });

  it('sendConsoleCommand adds entries to console history', async () => {
    mockApi.sendRepeaterCommand.mockResolvedValueOnce({
      command: 'ver',
      response: 'v2.1.0',
      sender_timestamp: 1000,
    });

    const { result } = renderHook(() => useRepeaterDashboard(repeaterConversation));

    await act(async () => {
      await result.current.sendConsoleCommand('ver');
    });

    expect(result.current.consoleHistory).toHaveLength(2);
    expect(result.current.consoleHistory[0].outgoing).toBe(true);
    expect(result.current.consoleHistory[0].command).toBe('ver');
    expect(result.current.consoleHistory[1].outgoing).toBe(false);
    expect(result.current.consoleHistory[1].response).toBe('v2.1.0');
  });

  it('sendConsoleCommand adds error entry on failure', async () => {
    mockApi.sendRepeaterCommand.mockRejectedValueOnce(new Error('Network error'));

    const { result } = renderHook(() => useRepeaterDashboard(repeaterConversation));

    await act(async () => {
      await result.current.sendConsoleCommand('ver');
    });

    expect(result.current.consoleHistory).toHaveLength(2);
    expect(result.current.consoleHistory[0].outgoing).toBe(true);
    expect(result.current.consoleHistory[0].command).toBe('ver');
    expect(result.current.consoleHistory[1].outgoing).toBe(false);
    expect(result.current.consoleHistory[1].response).toBe(
      i18n.t('repeater.consoleError', { message: 'Network error' })
    );
    expect(result.current.consoleLoading).toBe(false);
  });

  it('sendZeroHopAdvert sends "advert.zerohop" command', async () => {
    mockApi.sendRepeaterCommand.mockResolvedValueOnce({
      command: 'advert.zerohop',
      response: 'ok',
      sender_timestamp: 1000,
    });

    const { result } = renderHook(() => useRepeaterDashboard(repeaterConversation));

    await act(async () => {
      await result.current.sendZeroHopAdvert();
    });

    expect(mockApi.sendRepeaterCommand).toHaveBeenCalledWith(REPEATER_KEY, 'advert.zerohop');
  });

  it('sendFloodAdvert sends "advert" command', async () => {
    mockApi.sendRepeaterCommand.mockResolvedValueOnce({
      command: 'advert',
      response: 'ok',
      sender_timestamp: 1000,
    });

    const { result } = renderHook(() => useRepeaterDashboard(repeaterConversation));

    await act(async () => {
      await result.current.sendFloodAdvert();
    });

    expect(mockApi.sendRepeaterCommand).toHaveBeenCalledWith(REPEATER_KEY, 'advert');
  });

  it('rebootRepeater sends "reboot" command', async () => {
    mockApi.sendRepeaterCommand.mockResolvedValueOnce({
      command: 'reboot',
      response: 'ok',
      sender_timestamp: 1000,
    });

    const { result } = renderHook(() => useRepeaterDashboard(repeaterConversation));

    await act(async () => {
      await result.current.rebootRepeater();
    });

    expect(mockApi.sendRepeaterCommand).toHaveBeenCalledWith(REPEATER_KEY, 'reboot');
  });

  it('syncClock sends "time <epoch>" command', async () => {
    const dateNowSpy = vi.spyOn(Date, 'now').mockReturnValue(1_700_000_000_000);
    mockApi.sendRepeaterCommand.mockResolvedValueOnce({
      command: 'time 1700000000',
      response: 'ok',
      sender_timestamp: 1000,
    });

    const { result } = renderHook(() => useRepeaterDashboard(repeaterConversation));

    await act(async () => {
      await result.current.syncClock();
    });

    expect(mockApi.sendRepeaterCommand).toHaveBeenCalledWith(REPEATER_KEY, 'time 1700000000');
    dateNowSpy.mockRestore();
  });

  it('loadAll calls refreshPane for all panes serially', async () => {
    mockApi.repeaterStatus.mockResolvedValueOnce({ battery_volts: 4.0 });
    mockApi.repeaterNodeInfo.mockResolvedValueOnce({
      name: null,
      lat: null,
      lon: null,
      clock_utc: null,
    });
    mockApi.repeaterRadioSettings.mockResolvedValueOnce({
      firmware_version: 'v1.0',
      radio: null,
      tx_power: null,
      airtime_factor: null,
      duty_cycle_limit: null,
      repeat_enabled: null,
      flood_max: null,
    });
    mockApi.repeaterNeighbors.mockResolvedValueOnce({ neighbors: [] });
    mockApi.repeaterAcl.mockResolvedValueOnce({ acl: [] });
    mockApi.repeaterAdvertIntervals.mockResolvedValueOnce({
      advert_interval: null,
      flood_advert_interval: null,
    });
    mockApi.repeaterOwnerInfo.mockResolvedValueOnce({
      owner_info: null,
      firmware_version: null,
      name: null,
      guest_password: null,
    });
    mockApi.repeaterLppTelemetry.mockResolvedValueOnce({ sensors: [] });
    mockApi.repeaterRegions.mockResolvedValueOnce({
      regions: [],
      raw: null,
      truncated: false,
      source: 'cli',
    });

    const { result } = renderHook(() => useRepeaterDashboard(repeaterConversation));

    await act(async () => {
      await result.current.loadAll();
    });

    expect(mockApi.repeaterStatus).toHaveBeenCalledTimes(1);
    expect(mockApi.repeaterNodeInfo).toHaveBeenCalledTimes(1);
    expect(mockApi.repeaterNeighbors).toHaveBeenCalledTimes(1);
    expect(mockApi.repeaterAcl).toHaveBeenCalledTimes(1);
    expect(mockApi.repeaterRadioSettings).toHaveBeenCalledTimes(1);
    expect(mockApi.repeaterAdvertIntervals).toHaveBeenCalledTimes(1);
    expect(mockApi.repeaterOwnerInfo).toHaveBeenCalledTimes(1);
    expect(mockApi.repeaterLppTelemetry).toHaveBeenCalledTimes(1);
    expect(mockApi.repeaterRegions).toHaveBeenCalledTimes(1);
    // An official firmware: the LoomGuard panes are never asked.
    expect(mockApi.repeaterLoomGuardStats).not.toHaveBeenCalled();
    expect(mockApi.repeaterLoomGuardSettings).not.toHaveBeenCalled();
  });

  it('refreshing neighbors fetches node info first', async () => {
    mockApi.repeaterNodeInfo.mockResolvedValueOnce({
      name: 'Repeater',
      lat: '-31.9523',
      lon: '115.8613',
      clock_utc: null,
    });
    mockApi.repeaterNeighbors.mockResolvedValueOnce({ neighbors: [] });

    const { result } = renderHook(() => useRepeaterDashboard(repeaterConversation));

    await act(async () => {
      await result.current.refreshPane('neighbors');
    });

    expect(mockApi.repeaterNodeInfo).toHaveBeenCalledTimes(1);
    expect(mockApi.repeaterNeighbors).toHaveBeenCalledTimes(1);
    expect(mockApi.repeaterNodeInfo.mock.invocationCallOrder[0]).toBeLessThan(
      mockApi.repeaterNeighbors.mock.invocationCallOrder[0]
    );
    expect(result.current.paneData.nodeInfo?.lat).toBe('-31.9523');
    expect(result.current.paneData.neighbors).toEqual({ neighbors: [] });
  });

  it('refreshing neighbors reuses already-fetched node info', async () => {
    mockApi.repeaterNodeInfo.mockResolvedValueOnce({
      name: 'Repeater',
      lat: '-31.9523',
      lon: '115.8613',
      clock_utc: null,
    });
    mockApi.repeaterNeighbors.mockResolvedValueOnce({ neighbors: [] });
    mockApi.repeaterNeighbors.mockResolvedValueOnce({ neighbors: [] });

    const { result } = renderHook(() => useRepeaterDashboard(repeaterConversation));

    await act(async () => {
      await result.current.refreshPane('neighbors');
    });
    await act(async () => {
      await result.current.refreshPane('neighbors');
    });

    expect(mockApi.repeaterNodeInfo).toHaveBeenCalledTimes(1);
    expect(mockApi.repeaterNeighbors).toHaveBeenCalledTimes(2);
  });

  it('refreshing neighbors skips node info prefetch when advert location already exists', async () => {
    mockApi.repeaterNeighbors.mockResolvedValueOnce({ neighbors: [] });

    const { result } = renderHook(() =>
      useRepeaterDashboard(repeaterConversation, { hasAdvertLocation: true })
    );

    await act(async () => {
      await result.current.refreshPane('neighbors');
    });

    expect(mockApi.repeaterNodeInfo).not.toHaveBeenCalled();
    expect(mockApi.repeaterNeighbors).toHaveBeenCalledTimes(1);
    expect(result.current.paneData.neighbors).toEqual({ neighbors: [] });
  });

  it('restores dashboard state when navigating away and back to the same repeater', async () => {
    const statusData = { battery_volts: 4.2 };
    mockApi.repeaterLogin.mockResolvedValueOnce({
      status: 'ok',
      authenticated: true,
      message: null,
    });
    mockApi.repeaterStatus.mockResolvedValueOnce(statusData);
    mockApi.sendRepeaterCommand.mockResolvedValueOnce({
      command: 'ver',
      response: 'v2.1.0',
      sender_timestamp: 1000,
    });

    const firstMount = renderHook(() => useRepeaterDashboard(repeaterConversation));

    await act(async () => {
      await firstMount.result.current.login('secret');
      await firstMount.result.current.refreshPane('status');
      await firstMount.result.current.sendConsoleCommand('ver');
    });

    expect(firstMount.result.current.loggedIn).toBe(true);
    expect(firstMount.result.current.paneData.status).toEqual(statusData);
    expect(firstMount.result.current.consoleHistory).toHaveLength(2);

    firstMount.unmount();

    const secondMount = renderHook(() => useRepeaterDashboard(repeaterConversation));

    expect(secondMount.result.current.loggedIn).toBe(true);
    expect(secondMount.result.current.loginError).toBe(null);
    expect(secondMount.result.current.paneData.status).toEqual(statusData);
    expect(secondMount.result.current.paneStates.status.loading).toBe(false);
    expect(secondMount.result.current.consoleHistory).toHaveLength(2);
    expect(secondMount.result.current.consoleHistory[1].response).toBe('v2.1.0');
  });

  it('persists console history to localStorage and restores it after cache reset', async () => {
    mockApi.sendRepeaterCommand.mockResolvedValueOnce({
      command: 'ver',
      response: 'v2.1.0',
      sender_timestamp: 1000,
    });

    const firstMount = renderHook(() => useRepeaterDashboard(repeaterConversation));

    await act(async () => {
      await firstMount.result.current.sendConsoleCommand('ver');
    });

    const stored = localStorage.getItem(`${REPEATER_CONSOLE_HISTORY_KEY_PREFIX}:${REPEATER_KEY}`);
    expect(stored).toBeTruthy();
    expect(JSON.parse(stored as string)).toHaveLength(2);

    firstMount.unmount();
    resetRepeaterDashboardCacheForTests();

    const secondMount = renderHook(() => useRepeaterDashboard(repeaterConversation));
    expect(secondMount.result.current.consoleHistory).toHaveLength(2);
    expect(secondMount.result.current.consoleHistory[0].command).toBe('ver');
    expect(secondMount.result.current.consoleHistory[1].response).toBe('v2.1.0');
  });

  it('ignores invalid stored console history', () => {
    localStorage.setItem(`${REPEATER_CONSOLE_HISTORY_KEY_PREFIX}:${REPEATER_KEY}`, '{not-json');

    const { result } = renderHook(() => useRepeaterDashboard(repeaterConversation));
    expect(result.current.consoleHistory).toEqual([]);
  });
  describe('session role', () => {
    const guestLogin = { status: 'ok', authenticated: true, message: null, role: 'guest' };
    const adminLogin = { status: 'ok', authenticated: true, message: null, role: 'admin' };

    it('keeps the role a confirmed login granted', async () => {
      mockApi.repeaterLogin.mockResolvedValueOnce(guestLogin);
      const { result } = renderHook(() => useRepeaterDashboard(repeaterConversation));

      await act(async () => {
        await result.current.loginAsGuest();
      });

      expect(result.current.sessionRole).toBe('guest');
    });

    it('fails an admin-only pane at once for a guest, without reaching the radio', async () => {
      mockApi.repeaterLogin.mockResolvedValueOnce(guestLogin);
      mockApi.repeaterStatus.mockResolvedValueOnce({ battery_volts: 4.0 });
      const { result } = renderHook(() => useRepeaterDashboard(repeaterConversation));

      await act(async () => {
        await result.current.loginAsGuest();
      });
      await act(async () => {
        await result.current.refreshPane('nodeInfo');
        await result.current.refreshPane('acl');
        await result.current.refreshPane('status');
      });

      expect(mockApi.repeaterNodeInfo).not.toHaveBeenCalled();
      expect(mockApi.repeaterAcl).not.toHaveBeenCalled();
      expect(result.current.paneStates.nodeInfo.error).toBe(i18n.t('repeater.adminRequired'));
      expect(result.current.paneStates.acl.error).toBe(i18n.t('repeater.adminRequired'));
      expect(mockApi.repeaterStatus).toHaveBeenCalledTimes(1);
      expect(mockToast.error).not.toHaveBeenCalled();
    });

    it('takes the role the server learnt when a resumed session turns out to be a guest', async () => {
      mockApi.repeaterNodeInfo.mockRejectedValueOnce(
        new ApiError('refused', 403, {
          code: 'repeater_admin_required',
          message: 'refused',
          params: { role: 'guest' },
        })
      );
      const { result } = renderHook(() => useRepeaterDashboard(repeaterConversation));
      expect(result.current.sessionRole).toBe(null);

      await act(async () => {
        await result.current.refreshPane('nodeInfo');
        await result.current.refreshPane('radioSettings');
      });

      expect(result.current.sessionRole).toBe('guest');
      expect(result.current.paneStates.nodeInfo.error).toBe(
        i18n.t('errors.repeater_admin_required')
      );
      expect(result.current.paneStates.radioSettings.error).toBe(i18n.t('repeater.adminRequired'));
      expect(mockApi.repeaterRadioSettings).not.toHaveBeenCalled();
    });

    it('says a silent repeater did not answer, once, and spares the neighbours prefetch', async () => {
      mockApi.repeaterNodeInfo.mockRejectedValue(
        new ApiError('silent', 422, { code: 'repeater_cli_no_reply', message: 'silent' })
      );
      mockApi.repeaterNeighbors.mockResolvedValueOnce({ neighbors: [] });
      const { result } = renderHook(() => useRepeaterDashboard(repeaterConversation));

      await act(async () => {
        await result.current.refreshPane('nodeInfo');
        await result.current.refreshPane('neighbors');
      });

      expect(result.current.paneStates.nodeInfo.error).toBe(i18n.t('errors.repeater_cli_no_reply'));
      expect(result.current.sessionRole).toBe(null);
      expect(mockApi.repeaterNodeInfo).toHaveBeenCalledTimes(1);
      expect(mockApi.repeaterNeighbors).toHaveBeenCalledTimes(1);
    });

    it('tries the node info prefetch again after a login', async () => {
      mockApi.repeaterNodeInfo.mockRejectedValue(
        new ApiError('silent', 422, { code: 'repeater_cli_no_reply', message: 'silent' })
      );
      mockApi.repeaterNeighbors.mockResolvedValue({ neighbors: [] });
      mockApi.repeaterLogin.mockResolvedValueOnce(adminLogin);
      const { result } = renderHook(() => useRepeaterDashboard(repeaterConversation));

      await act(async () => {
        await result.current.refreshPane('nodeInfo');
        await result.current.login('secret');
        await result.current.refreshPane('neighbors');
      });

      expect(mockApi.repeaterNodeInfo).toHaveBeenCalledTimes(2);
    });

    it('skips the node info prefetch of neighbours for a guest', async () => {
      mockApi.repeaterLogin.mockResolvedValueOnce(guestLogin);
      mockApi.repeaterNeighbors.mockResolvedValueOnce({ neighbors: [] });
      const { result } = renderHook(() => useRepeaterDashboard(repeaterConversation));

      await act(async () => {
        await result.current.loginAsGuest();
      });
      await act(async () => {
        await result.current.refreshPane('neighbors');
      });

      expect(mockApi.repeaterNodeInfo).not.toHaveBeenCalled();
      expect(mockApi.repeaterNeighbors).toHaveBeenCalledTimes(1);
    });

    it('does not send console commands for a guest', async () => {
      mockApi.repeaterLogin.mockResolvedValueOnce(guestLogin);
      const { result } = renderHook(() => useRepeaterDashboard(repeaterConversation));

      await act(async () => {
        await result.current.loginAsGuest();
      });
      await act(async () => {
        await result.current.sendConsoleCommand('ver');
      });

      expect(mockApi.sendRepeaterCommand).not.toHaveBeenCalled();
      expect(
        result.current.consoleHistory[result.current.consoleHistory.length - 1]?.response
      ).toBe(i18n.t('repeater.consoleAdminRequired'));
    });

    it('fetches admin panes for an admin', async () => {
      mockApi.repeaterLogin.mockResolvedValueOnce(adminLogin);
      mockApi.repeaterNodeInfo.mockResolvedValueOnce({ name: 'R', lat: null, lon: null });
      const { result } = renderHook(() => useRepeaterDashboard(repeaterConversation));

      await act(async () => {
        await result.current.login('secret');
      });
      await act(async () => {
        await result.current.refreshPane('nodeInfo');
      });

      expect(result.current.sessionRole).toBe('admin');
      expect(mockApi.repeaterNodeInfo).toHaveBeenCalledTimes(1);
    });

    it('still sends when the repeater did not report a role', async () => {
      mockApi.repeaterLogin.mockResolvedValueOnce({
        status: 'ok',
        authenticated: true,
        message: null,
      });
      mockApi.repeaterNodeInfo.mockResolvedValueOnce({ name: 'R', lat: null, lon: null });
      const { result } = renderHook(() => useRepeaterDashboard(repeaterConversation));

      await act(async () => {
        await result.current.loginAsGuest();
      });
      await act(async () => {
        await result.current.refreshPane('nodeInfo');
      });

      expect(result.current.sessionRole).toBe('unknown');
      expect(mockApi.repeaterNodeInfo).toHaveBeenCalledTimes(1);
    });

    it('forgets the role when a later login is not confirmed', async () => {
      mockApi.repeaterLogin.mockResolvedValueOnce(guestLogin).mockResolvedValueOnce({
        status: 'timeout',
        authenticated: false,
        message: 'no reply',
        role: 'unknown',
      });
      const { result } = renderHook(() => useRepeaterDashboard(repeaterConversation));

      await act(async () => {
        await result.current.loginAsGuest();
      });
      await act(async () => {
        await result.current.login('secret');
      });

      expect(result.current.sessionRole).toBe(null);
    });

    it('keeps the role of a resumed session after a reload', async () => {
      mockApi.repeaterLogin.mockResolvedValueOnce(guestLogin);
      const firstMount = renderHook(() => useRepeaterDashboard(repeaterConversation));
      await act(async () => {
        await firstMount.result.current.loginAsGuest();
      });
      firstMount.unmount();
      // A reload: the in-memory cache is gone, only localStorage is left.
      resetRepeaterDashboardCacheForTests();

      const secondMount = renderHook(() => useRepeaterDashboard(repeaterConversation));

      expect(secondMount.result.current.loggedIn).toBe(true);
      expect(secondMount.result.current.lastLoginAttempt).toBe(null);
      expect(secondMount.result.current.sessionRole).toBe('guest');
      await act(async () => {
        await secondMount.result.current.refreshPane('radioSettings');
      });
      expect(mockApi.repeaterRadioSettings).not.toHaveBeenCalled();
    });

    it('drops the role on log in again', async () => {
      mockApi.repeaterLogin.mockResolvedValueOnce(guestLogin);
      const { result } = renderHook(() => useRepeaterDashboard(repeaterConversation));
      await act(async () => {
        await result.current.loginAsGuest();
      });

      act(() => {
        result.current.resetLogin();
      });

      expect(result.current.sessionRole).toBe(null);
    });
  });
  describe('LoomGuard panes', () => {
    const lgStats = {
      outcome: 'ok',
      slot_offset: 1,
      boot_id: 1,
      slot_start_uptime_s: 7200,
      spec_version: 3,
      admin_view: true,
      pages: [],
      unbuilt_pages: [],
      rate_limited_until: null,
      fetched_at: 1,
    };
    const lgSettings = {
      source: 'lg_list',
      unanswered: [],
      settings: [
        {
          key: 'flood.limit',
          group: 'limiter',
          kind: 'enum',
          value: 'soft',
          values: ['off', 'observe', 'soft', 'strict'],
          default: 'soft',
          operator_only_values: ['strict'],
          operator_only_key: false,
        },
        {
          key: 'flood.shed',
          group: 'congestion',
          kind: 'enum',
          value: 'observe',
          values: ['off', 'observe', 'on'],
          default: 'observe',
          operator_only_values: [],
          operator_only_key: false,
        },
      ],
    };

    function mockOfficialPanes(firmware: string) {
      mockApi.repeaterStatus.mockResolvedValue({ battery_volts: 4.0 });
      mockApi.repeaterNodeInfo.mockResolvedValue({
        name: null,
        lat: null,
        lon: null,
        clock_utc: null,
      });
      mockApi.repeaterRadioSettings.mockResolvedValue({ firmware_version: firmware });
      mockApi.repeaterNeighbors.mockResolvedValue({ neighbors: [] });
      mockApi.repeaterAcl.mockResolvedValue({ acl: [] });
      mockApi.repeaterAdvertIntervals.mockResolvedValue({
        advert_interval: null,
        flood_advert_interval: null,
      });
      mockApi.repeaterOwnerInfo.mockResolvedValue({
        owner_info: null,
        firmware_version: firmware,
        name: null,
        guest_password: null,
      });
      mockApi.repeaterLppTelemetry.mockResolvedValue({ sensors: [] });
      mockApi.repeaterRegions.mockResolvedValue({
        regions: [],
        raw: null,
        truncated: false,
        source: 'cli',
      });
      mockApi.repeaterLoomGuardStats.mockResolvedValue(lgStats);
      mockApi.repeaterLoomGuardSettings.mockResolvedValue(lgSettings);
    }

    it('loadAll adds both LoomGuard panes once the firmware says LoomGuard', async () => {
      mockOfficialPanes('v1.19.0-lg.1');
      const { result } = renderHook(() => useRepeaterDashboard(repeaterConversation));

      await act(async () => {
        await result.current.loadAll();
      });

      expect(mockApi.repeaterLoomGuardStats).toHaveBeenCalledWith(REPEATER_KEY, {
        slot_offset: 1,
      });
      expect(mockApi.repeaterLoomGuardSettings).toHaveBeenCalledTimes(1);
      expect(result.current.paneData.loomguardStats).toEqual(lgStats);
    });

    it('loadAll reads only the LoomGuard stats for a guest', async () => {
      mockApi.repeaterLogin.mockResolvedValueOnce({
        status: 'ok',
        authenticated: true,
        message: null,
        role: 'guest',
      });
      mockOfficialPanes('v1.19.0-lg.1');
      const { result } = renderHook(() => useRepeaterDashboard(repeaterConversation));
      await act(async () => {
        await result.current.loginAsGuest();
      });

      await act(async () => {
        await result.current.loadAll();
      });

      expect(mockApi.repeaterLoomGuardStats).toHaveBeenCalledTimes(1);
      expect(mockApi.repeaterLoomGuardSettings).not.toHaveBeenCalled();
    });

    it('loadAll never retries the LoomGuard stats after a server error', async () => {
      mockOfficialPanes('v1.19.0-lg.1');
      mockApi.repeaterLoomGuardStats.mockReset();
      mockApi.repeaterLoomGuardStats
        .mockRejectedValueOnce(new ApiError('Radio disconnected', 503))
        .mockResolvedValue(lgStats);
      const { result } = renderHook(() => useRepeaterDashboard(repeaterConversation));

      await act(async () => {
        await result.current.loadAll();
      });

      expect(mockApi.repeaterLoomGuardStats).toHaveBeenCalledTimes(1);
      expect(result.current.paneStates.loomguardStats.error).toBe('Radio disconnected');
      expect(result.current.paneData.loomguardStats).toBe(null);
    });

    it('refreshPane sends the LoomGuard stats once, even on a network error', async () => {
      mockApi.repeaterLoomGuardStats.mockRejectedValueOnce(new Error('network'));
      const { result } = renderHook(() => useRepeaterDashboard(repeaterConversation));

      await act(async () => {
        await result.current.refreshPane('loomguardStats');
      });

      expect(mockApi.repeaterLoomGuardStats).toHaveBeenCalledTimes(1);
      expect(result.current.paneStates.loomguardStats.error).toBe('network');
    });

    it('refreshes the LoomGuard hour shown, then shows the one just read', async () => {
      mockApi.repeaterLoomGuardStats.mockResolvedValue(lgStats);
      const { result } = renderHook(() => useRepeaterDashboard(repeaterConversation));
      act(() => result.current.selectLoomGuardHour({ offset: 2, startS: null }));
      expect(mockApi.repeaterLoomGuardStats).not.toHaveBeenCalled();

      await act(async () => {
        await result.current.refreshPane('loomguardStats');
      });

      expect(mockApi.repeaterLoomGuardStats).toHaveBeenCalledWith(REPEATER_KEY, {
        slot_offset: 2,
      });
      expect(result.current.loomGuardHour).toBe(null);
    });

    it('stays on the LoomGuard hour asked when nothing came back', async () => {
      mockApi.repeaterLoomGuardStats.mockResolvedValue({
        ...lgStats,
        outcome: 'no_reply',
        slot_start_uptime_s: null,
      });
      const { result } = renderHook(() => useRepeaterDashboard(repeaterConversation));
      await act(async () => {
        await result.current.loadLoomGuardStats({ slot_offset: 2 });
      });
      expect(result.current.loomGuardHour?.offset).toBe(2);
    });

    it('loadAll reads the LoomGuard hour picked', async () => {
      mockOfficialPanes('v1.19.0-lg.1');
      const { result } = renderHook(() => useRepeaterDashboard(repeaterConversation));
      act(() => result.current.selectLoomGuardHour({ offset: 2, startS: null }));
      await act(async () => {
        await result.current.loadAll();
      });
      expect(mockApi.repeaterLoomGuardStats).toHaveBeenCalledWith(REPEATER_KEY, {
        slot_offset: 2,
      });
    });

    it('takes the LoomGuard hours of the server when they are the later ones', async () => {
      mockApi.repeaterLoomGuardStats.mockResolvedValue(lgStats);
      const first = renderHook(() => useRepeaterDashboard(repeaterConversation));
      await act(async () => {
        await first.result.current.refreshPane('loomguardStats');
      });
      first.unmount();

      const entry = (fetchedAt: number, slot: number) => ({
        loomguard_stats: { data: { ...lgStats, slot_offset: slot }, fetched_at: fetchedAt },
      });
      const now = Math.floor(Date.now() / 1000);
      mockApi.repeaterPaneCache.mockResolvedValueOnce(entry(now - 60, 2));
      const older = renderHook(() => useRepeaterDashboard(repeaterConversation));
      await act(async () => {});
      expect(older.result.current.paneData.loomguardStats?.slot_offset).toBe(1);
      older.unmount();

      mockApi.repeaterPaneCache.mockResolvedValueOnce(entry(now + 60, 0));
      const later = renderHook(() => useRepeaterDashboard(repeaterConversation));
      await waitFor(() =>
        expect(later.result.current.paneData.loomguardStats?.slot_offset).toBe(0)
      );
    });

    it('loads one stats request without retrying', async () => {
      mockApi.repeaterLoomGuardStats.mockRejectedValueOnce(new Error('boom'));
      const { result } = renderHook(() => useRepeaterDashboard(repeaterConversation));

      await act(async () => {
        await result.current.loadLoomGuardStats({ slot_offset: 2, pages: [3] });
      });

      expect(mockApi.repeaterLoomGuardStats).toHaveBeenCalledTimes(1);
      expect(mockApi.repeaterLoomGuardStats).toHaveBeenCalledWith(REPEATER_KEY, {
        slot_offset: 2,
        pages: [3],
      });
      expect(result.current.paneStates.loomguardStats.error).toBe('boom');
    });

    it('drops a setting the firmware turns out not to know', async () => {
      mockOfficialPanes('v1.19.0-lg.1');
      mockApi.repeaterLoomGuardSetSetting.mockResolvedValueOnce({
        key: 'flood.shed',
        outcome: 'absent',
        message: 'unknown config: flood.shed',
        settings: [],
      });
      const { result } = renderHook(() => useRepeaterDashboard(repeaterConversation));
      await act(async () => {
        await result.current.refreshPane('loomguardSettings');
      });

      await act(async () => {
        await result.current.setLoomGuardSetting('flood.shed', 'on');
      });

      expect(result.current.paneData.loomguardSettings?.settings.map((s) => s.key)).toEqual([
        'flood.limit',
      ]);
    });

    it('opens a dashboard stored before the LoomGuard panes existed', () => {
      const states = Object.fromEntries(
        [
          'status',
          'nodeInfo',
          'neighbors',
          'acl',
          'radioSettings',
          'advertIntervals',
          'ownerInfo',
          'lppTelemetry',
          'regions',
        ].map((pane) => [pane, { loading: false, attempt: 0, error: null, fetched_at: null }])
      );
      const data = Object.fromEntries(Object.keys(states).map((pane) => [pane, null]));
      localStorage.setItem(
        `meshloom-repeater-dashboard:${REPEATER_KEY}`,
        JSON.stringify({
          savedAt: Date.now(),
          loggedIn: true,
          role: 'admin',
          paneData: data,
          paneStates: states,
        })
      );

      const { result } = renderHook(() => useRepeaterDashboard(repeaterConversation));

      expect(result.current.paneData.loomguardStats).toBe(null);
      expect(result.current.paneStates.loomguardStats.loading).toBe(false);
      expect(result.current.paneStates.loomguardSettings.error).toBe(null);
    });
  });
});
