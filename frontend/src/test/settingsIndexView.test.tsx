import { render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { SettingsIndexView } from '../components/SettingsIndexView';
import {
  SETTINGS_SECTION_LABELS,
  SETTINGS_SECTION_ORDER,
} from '../components/settings/settingsConstants';
import i18n from '../i18n';

describe('SettingsIndexView', () => {
  it('badges Updates when an update is available, not About', () => {
    render(<SettingsIndexView onSelectSection={vi.fn()} updateAvailable />);

    const updatesRow = screen.getByRole('button', {
      name: new RegExp(i18n.t(SETTINGS_SECTION_LABELS.updates), 'i'),
    });
    expect(within(updatesRow).getByText(i18n.t('updates.badgeLabel'))).toBeInTheDocument();

    const aboutRow = screen.getByRole('button', {
      name: i18n.t(SETTINGS_SECTION_LABELS.about),
    });
    expect(within(aboutRow).queryByText(i18n.t('updates.badgeLabel'))).not.toBeInTheDocument();
  });

  it('does not badge Updates when no update is available', () => {
    render(<SettingsIndexView onSelectSection={vi.fn()} />);
    expect(screen.queryByText(i18n.t('updates.badgeLabel'))).not.toBeInTheDocument();
  });

  it('lists alerts in the Radio group after radio-app', () => {
    render(<SettingsIndexView onSelectSection={vi.fn()} />);
    const radioHeading = screen.getByRole('heading', {
      name: i18n.t('settingsIndex.groupRadio'),
    });
    const group = radioHeading.closest('section');
    expect(group).not.toBeNull();
    const labels = within(group!)
      .getAllByRole('button')
      .map((button) => button.textContent ?? '');
    const radioAppIdx = labels.findIndex((label) =>
      label.includes(i18n.t(SETTINGS_SECTION_LABELS['radio-app']))
    );
    const alertsIdx = labels.findIndex((label) =>
      label.includes(i18n.t(SETTINGS_SECTION_LABELS.alerts))
    );
    expect(radioAppIdx).toBeGreaterThanOrEqual(0);
    expect(alertsIdx).toBe(radioAppIdx + 1);
  });

  it('lists every settings section once, Share right after Community', () => {
    render(<SettingsIndexView onSelectSection={vi.fn()} />);
    const labels = screen.getAllByRole('button').map((button) => button.textContent ?? '');
    for (const section of SETTINGS_SECTION_ORDER) {
      const label = i18n.t(SETTINGS_SECTION_LABELS[section]);
      expect(
        labels.filter((text) => text.includes(label)),
        section
      ).toHaveLength(1);
    }
    const communityIdx = labels.findIndex((text) =>
      text.includes(i18n.t(SETTINGS_SECTION_LABELS.community))
    );
    const shareIdx = labels.findIndex((text) =>
      text.includes(i18n.t(SETTINGS_SECTION_LABELS.share))
    );
    expect(shareIdx).toBe(communityIdx + 1);
  });

  it('badges Remote, Links and integrations as beta, no other section', () => {
    render(<SettingsIndexView onSelectSection={vi.fn()} />);
    for (const section of ['remote', 'share', 'fanout'] as const) {
      const row = screen.getByRole('button', {
        name: new RegExp(i18n.t(SETTINGS_SECTION_LABELS[section]), 'i'),
      });
      expect(within(row).getByTestId('beta-badge')).toBeInTheDocument();
    }
    expect(screen.getAllByTestId('beta-badge')).toHaveLength(3);
  });
});
