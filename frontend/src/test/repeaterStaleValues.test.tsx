import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { NodeInfoPane } from '../components/repeater/RepeaterNodeInfoPane';
import { RadioSettingsPane } from '../components/repeater/RepeaterRadioSettingsPane';
import { NeighborsPane } from '../components/repeater/RepeaterNeighborsPane';
import i18n from '../i18n';
import type { PaneState } from '../types';

const now = Date.now();
const state: PaneState = { loading: false, attempt: 1, error: null, fetched_at: now };
const twoHoursAgo = Math.floor(now / 1000) - 2 * 3600;
const note = i18n.t('repeater.staleValue', { relative: i18n.t('repeater.hoursAgo', { count: 2 }) });

describe('values a repeater left out of a partial answer', () => {
  it('marks only the kept values of node info, and dates the clock drift from its reading', () => {
    const read = new Date(twoHoursAgo * 1000).toISOString().slice(0, 19).replace('T', ' ');
    render(
      <NodeInfoPane
        data={{
          name: 'Fresh',
          lat: '1.5',
          lon: '2.5',
          clock_utc: read,
          stale: { lat: twoHoursAgo, clock_utc: twoHoursAgo },
        }}
        state={state}
        onRefresh={() => {}}
      />
    );
    expect(screen.getAllByText(note)).toHaveLength(2);
    expect(screen.getByText('Fresh').textContent).toBe('Fresh');
    expect(screen.getByText(i18n.t('repeater.clockDrift', { text: '0s' }))).toBeInTheDocument();
  });

  it('dates a kept position in the neighbours pane, and not a fresh one', () => {
    const pane = (stale: Record<string, number>) => (
      <NeighborsPane
        data={null}
        state={state}
        onRefresh={() => {}}
        repeaterContact={null}
        contacts={[]}
        nodeInfo={{ name: 'R', lat: '1.5', lon: '2.5', clock_utc: null, stale }}
        nodeInfoState={state}
        repeaterName="R"
      />
    );
    const { rerender } = render(pane({ lon: twoHoursAgo }));
    expect(screen.getByText(note)).toBeInTheDocument();
    rerender(pane({ name: twoHoursAgo }));
    expect(screen.queryByText(note)).toBeNull();
  });

  it('marks the kept values of radio settings and advert intervals', () => {
    render(
      <RadioSettingsPane
        data={{
          firmware_version: 'v1',
          radio: null,
          tx_power: '22',
          airtime_factor: null,
          duty_cycle_limit: null,
          repeat_enabled: 'on',
          flood_max: '8',
          stale: { tx_power: twoHoursAgo },
        }}
        state={state}
        onRefresh={() => {}}
        advertData={{
          advert_interval: '60',
          flood_advert_interval: '12',
          stale: { flood_advert_interval: twoHoursAgo },
        }}
        advertState={state}
        onRefreshAdvert={() => {}}
      />
    );
    expect(screen.getAllByText(note)).toHaveLength(2);
  });
});
