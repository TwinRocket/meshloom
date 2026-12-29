import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import type {
  Contact,
  DirectoryResolveHopsResponse,
  MeshTestResponse,
  MeshTestScope,
  PacketObserverReachResponse,
} from '../types';
import { CONTACT_TYPE_REPEATER } from '../types';
import { MESH_TEST_RUN_KEY } from '../utils/meshTest';
import i18n from '../i18n';

const toastMocks = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }));
vi.mock('../components/ui/sonner', () => ({ toast: toastMocks }));

const apiMocks = vi.hoisted(() => ({
  runMeshTest: vi.fn<(scope: MeshTestScope) => Promise<MeshTestResponse>>(),
  getPacketObserverReach: vi.fn<(hash: string) => Promise<PacketObserverReachResponse>>(),
  resolveDirectoryHops: vi.fn<(hops: string[]) => Promise<DirectoryResolveHopsResponse>>(
    async () => ({ resolved: {} })
  ),
}));

vi.mock('../api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api')>()),
  api: {
    runMeshTest: (scope: MeshTestScope) => apiMocks.runMeshTest(scope),
    getPacketObserverReach: (hash: string) => apiMocks.getPacketObserverReach(hash),
    resolveDirectoryHops: (hops: string[]) => apiMocks.resolveDirectoryHops(hops),
  },
}));

vi.mock('../components/MeshTestMap', () => ({
  MeshTestMap: ({
    observers,
  }: {
    observers: { path: { prefix: string; lat: number | null }[] }[];
  }) => <div data-testid="mesh-test-map" data-hop-count={observers[0]?.path.length ?? 0} />,
}));

import { ApiError } from '../api';
import { MeshTestView } from '../components/MeshTestView';
import { setCommunityStatus } from '../stores/communityStore';

describe('MeshTestView', () => {
  beforeEach(() => {
    sessionStorage.clear();
    apiMocks.getPacketObserverReach.mockReset();
    apiMocks.resolveDirectoryHops.mockClear();
  });

  it('lists a hop that has no GPS, marked as having no position', async () => {
    sessionStorage.setItem(
      MESH_TEST_RUN_KEY,
      JSON.stringify({
        packetHash: 'abc',
        sentAt: Math.floor(Date.now() / 1000),
        floodScope: 'nl-gr',
        originLat: 48.85,
        originLon: 2.35,
      })
    );
    apiMocks.getPacketObserverReach.mockResolvedValue({
      directory_enabled: true,
      observer_count: 1,
      observers: [
        {
          name: 'Lyon',
          lat: 45.75,
          lon: 4.85,
          hops: 2,
          snr: 4.5,
          rssi: -90,
          role: 'repeater',
          path: ['aa11', 'bb22'],
        },
      ],
      origin_available: false,
      sealed: false,
    });

    render(<MeshTestView contacts={[]} knownRegions={['nl-gr']} radioConnected />);

    expect(await screen.findByText('BB22')).toBeInTheDocument();
    expect(screen.getByText('AA11')).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getAllByText(new RegExp(i18n.t('meshTest.noPosition'))).length).toBeGreaterThan(
        0
      );
    });
  });

  it('places a named repeater from the directory when the local contact has no GPS', async () => {
    sessionStorage.setItem(
      MESH_TEST_RUN_KEY,
      JSON.stringify({
        packetHash: 'abc',
        sentAt: Math.floor(Date.now() / 1000),
        floodScope: 'fr',
        originLat: 43.55,
        originLon: 7.02,
      })
    );
    const contact: Contact = {
      public_key: 'aa11' + 'ab'.repeat(30),
      name: 'FR06-CARROS-Village',
      type: CONTACT_TYPE_REPEATER,
      flags: 0,
      direct_path: null,
      direct_path_len: 0,
      direct_path_hash_mode: 0,
      route_override_path: null,
      route_override_len: null,
      route_override_hash_mode: null,
      last_advert: null,
      lat: null,
      lon: null,
      last_seen: null,
      on_radio: true,
      favorite: false,
      last_contacted: null,
      last_read_at: null,
      first_seen: null,
    };
    apiMocks.resolveDirectoryHops.mockResolvedValue({
      resolved: {
        AA11: { name: 'Directory', source: 'corescope', hash_width: 2, lat: 43.7, lon: 7.26 },
      },
    });
    apiMocks.getPacketObserverReach.mockResolvedValue({
      directory_enabled: true,
      observer_count: 1,
      observers: [
        {
          name: 'Ear',
          public_key: contact.public_key,
          lat: null,
          lon: null,
          hops: 1,
          path: ['aa11'],
        },
      ],
      origin_available: false,
      sealed: false,
    });

    render(<MeshTestView contacts={[contact]} knownRegions={['fr']} radioConnected />);

    expect(await screen.findByText(/FR06-CARROS-Village/)).toBeInTheDocument();
    await waitFor(() => {
      expect(apiMocks.resolveDirectoryHops).toHaveBeenCalledWith(['AA11']);
    });
    const hop = screen.getByText(/FR06-CARROS-Village/).closest('li');
    expect(hop?.textContent).not.toContain(i18n.t('meshTest.noPosition'));
  });

  it('marks only the members when members and upstream observers share a region', async () => {
    // Lot G: upstream observers now carry real IATAs, so a member and an
    // upstream observer can hear the same packet in the same region. Only
    // the member gets the Meshloom mark.
    setCommunityStatus({
      enabled: true,
      iata: 'NCE',
      publisher_configured: true,
      publisher_connected: true,
    });
    sessionStorage.setItem(
      MESH_TEST_RUN_KEY,
      JSON.stringify({
        packetHash: 'abc',
        sentAt: Math.floor(Date.now() / 1000),
        floodScope: 'nl-gr',
        originLat: 43.7,
        originLon: 7.26,
      })
    );
    apiMocks.getPacketObserverReach.mockResolvedValue({
      directory_enabled: true,
      observer_count: 4,
      observers: [
        { name: 'Member-Nice', public_key: 'aa'.repeat(32), lat: 43.7, lon: 7.25, isMLC: true },
        { name: 'Upstream-Nice', public_key: 'bb'.repeat(32), lat: 43.71, lon: 7.26 },
        { name: 'Upstream-Antibes', lat: 43.58, lon: 7.12, isMLC: false },
        { name: 'Member-Cannes', public_key: 'cc'.repeat(32), lat: 43.55, lon: 7.01, isMLC: true },
      ],
      origin_available: false,
      sealed: false,
    });

    render(<MeshTestView contacts={[]} knownRegions={['nl-gr']} radioConnected />);

    expect(await screen.findByText('Upstream-Nice')).toBeInTheDocument();
    const marks = screen.getAllByTestId('mesh-test-mlc-mark');
    expect(marks).toHaveLength(2);
    const marked = marks.map((mark) => mark.closest('li')?.textContent ?? '');
    expect(marked.some((text) => text.includes('Member-Nice'))).toBe(true);
    expect(marked.some((text) => text.includes('Member-Cannes'))).toBe(true);
    expect(marked.some((text) => text.includes('Upstream'))).toBe(false);
  });
});

describe('MeshTestView scope', () => {
  const emptyReach: PacketObserverReachResponse = {
    directory_enabled: true,
    observer_count: 0,
    observers: [],
    origin_available: false,
    sealed: false,
  };

  beforeEach(() => {
    sessionStorage.clear();
    toastMocks.error.mockReset();
    apiMocks.runMeshTest.mockReset();
    apiMocks.getPacketObserverReach.mockReset();
    apiMocks.getPacketObserverReach.mockResolvedValue(emptyReach);
  });

  const runWith = (modeKey: string, region?: string) => {
    fireEvent.click(screen.getByRole('button', { name: i18n.t('meshTest.run') }));
    fireEvent.click(screen.getByRole('radio', { name: i18n.t(modeKey) }));
    if (region !== undefined) {
      fireEvent.change(screen.getByLabelText(i18n.t('meshTest.region')), {
        target: { value: region },
      });
    }
    fireEvent.click(screen.getByRole('button', { name: i18n.t('meshTest.confirmRun') }));
  };

  it('shows that a test was sent unscoped, and still does after a reload', async () => {
    apiMocks.runMeshTest.mockResolvedValue({
      packet_hash: 'abc',
      sent_at: 1,
      scope_mode: 'unscoped',
      flood_scope: '',
      origin_lat: null,
      origin_lon: null,
    });
    const view = render(<MeshTestView contacts={[]} knownRegions={[]} radioConnected />);
    runWith('meshTest.scopeModeUnscoped');

    // The dialog offers the same words: wait until it is gone.
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(await screen.findByText(i18n.t('meshTest.scopeModeUnscoped'))).toBeInTheDocument();
    expect(apiMocks.runMeshTest).toHaveBeenCalledWith({ mode: 'unscoped', region: '' });

    view.unmount();
    render(<MeshTestView contacts={[]} knownRegions={[]} radioConnected />);
    expect(await screen.findByText(i18n.t('meshTest.scopeModeUnscoped'))).toBeInTheDocument();
  });

  it('shows the custom scope the server used', async () => {
    apiMocks.runMeshTest.mockResolvedValue({
      packet_hash: 'abc',
      sent_at: 1,
      scope_mode: 'custom',
      flood_scope: 'Secret-Zone',
      origin_lat: null,
      origin_lon: null,
    });
    render(<MeshTestView contacts={[]} knownRegions={['fr']} radioConnected />);
    runWith('meshTest.scopeModeCustom', '#Secret-Zone');

    expect(await screen.findByText('Secret-Zone')).toBeInTheDocument();
    expect(apiMocks.runMeshTest).toHaveBeenCalledWith({ mode: 'custom', region: '#Secret-Zone' });
  });

  it('says why a scope was refused and keeps the typed name', async () => {
    apiMocks.runMeshTest.mockRejectedValue(
      new ApiError('Invalid region name', 400, {
        code: 'mesh_test_scope_invalid',
        params: { limit: 30 },
      })
    );
    render(<MeshTestView contacts={[]} knownRegions={['fr']} radioConnected />);
    runWith('meshTest.scopeModeCustom', 'a b');

    await waitFor(() =>
      expect(toastMocks.error).toHaveBeenCalledWith(i18n.t('meshTest.sendFailed'), {
        description: i18n.t('errors.mesh_test_scope_invalid', { limit: 30 }),
      })
    );
    expect(screen.getByLabelText(i18n.t('meshTest.region'))).toHaveValue('a b');
  });
});

describe('MeshTestView with Community off', () => {
  beforeEach(() => {
    sessionStorage.clear();
    apiMocks.getPacketObserverReach.mockReset();
  });

  it('says Community is off and polls nothing', async () => {
    sessionStorage.setItem(
      MESH_TEST_RUN_KEY,
      JSON.stringify({
        packetHash: 'abc',
        sentAt: Math.floor(Date.now() / 1000),
        floodScope: 'nl-gr',
        originLat: 48.85,
        originLon: 2.35,
      })
    );
    setCommunityStatus({
      enabled: false,
      iata: 'LYS',
      publisher_configured: false,
      publisher_connected: false,
    });
    const onOpenCommunitySettings = vi.fn();

    render(
      <MeshTestView
        contacts={[]}
        knownRegions={['nl-gr']}
        radioConnected
        onOpenCommunitySettings={onOpenCommunitySettings}
      />
    );

    expect(await screen.findByText(i18n.t('meshTest.communityOff'))).toBeInTheDocument();
    screen.getByRole('button', { name: i18n.t('community.openSettings') }).click();
    expect(onOpenCommunitySettings).toHaveBeenCalled();
    expect(apiMocks.getPacketObserverReach).not.toHaveBeenCalled();
  });

  it('waiting for a position: asks for it, polls nothing', async () => {
    setCommunityStatus({
      enabled: true,
      iata: 'LYS',
      publisher_configured: true,
      publisher_connected: true,
      state: 'waiting_for_position',
    });

    render(<MeshTestView contacts={[]} knownRegions={['nl-gr']} radioConnected />);

    expect(
      await screen.findByText(i18n.t('settings.community.waiting.featureOff'))
    ).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: i18n.t('settings.community.waiting.chooseLocation') })
    ).toBeInTheDocument();
    expect(screen.queryByText(i18n.t('meshTest.communityOff'))).not.toBeInTheDocument();
    expect(apiMocks.getPacketObserverReach).not.toHaveBeenCalled();
  });
});
