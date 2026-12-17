import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { CommandPalette } from '../components/CommandPalette';
import i18n from '../i18n';
import { CONTACT_TYPE_REPEATER, type Contact } from '../types';

beforeEach(() => {
  Object.defineProperty(HTMLElement.prototype, 'scrollIntoView', {
    configurable: true,
    value: vi.fn(),
  });
});

const REPEATER: Contact = {
  public_key: 'bb'.repeat(32),
  name: 'Hilltop',
  type: CONTACT_TYPE_REPEATER,
  flags: 0,
  direct_path: null,
  direct_path_len: -1,
  direct_path_hash_mode: 0,
  last_advert: null,
  lat: null,
  lon: null,
  last_seen: null,
  on_radio: false,
  favorite: false,
  last_contacted: null,
  last_read_at: null,
  first_seen: null,
};

function renderPalette(contacts: Contact[] = []) {
  const onSelectConversation = vi.fn();
  const onOpenSettings = vi.fn();
  const onRepeaterAutoLogin = vi.fn();
  render(
    <CommandPalette
      contacts={contacts}
      channels={[]}
      onSelectConversation={onSelectConversation}
      onOpenSettings={onOpenSettings}
      onRepeaterAutoLogin={onRepeaterAutoLogin}
    />
  );
  return { onSelectConversation, onRepeaterAutoLogin };
}

describe('CommandPalette', () => {
  it('finds the feed by its French and English names', () => {
    const { onSelectConversation } = renderPalette();

    fireEvent.keyDown(document, { key: 'k', ctrlKey: true });
    fireEvent.click(screen.getByText(i18n.t('sidebar.feed')));
    expect(onSelectConversation).toHaveBeenCalledWith({
      type: 'feed',
      id: 'feed',
      name: i18n.t('sidebar.feed'),
    });
  });

  it('opens the Control preset of the feed', () => {
    const { onSelectConversation } = renderPalette();

    fireEvent.keyDown(document, { key: 'k', ctrlKey: true });

    fireEvent.click(screen.getByText(i18n.t('commandPalette.controlPreset')));
    expect(onSelectConversation).toHaveBeenCalledWith({
      type: 'feed',
      id: 'feed',
      name: i18n.t('commandPalette.controlPreset'),
      feedPreset: 'control',
    });
  });

  it('says the repeater action logs in as guest when no password is saved', () => {
    localStorage.clear();
    const { onRepeaterAutoLogin } = renderPalette([REPEATER]);

    fireEvent.keyDown(document, { key: 'k', ctrlKey: true });
    fireEvent.click(screen.getByText(i18n.t('commandPalette.guestLoginLoadAll')));
    expect(onRepeaterAutoLogin).toHaveBeenCalledWith(REPEATER.public_key, 'Hilltop');
  });

  it('says the repeater action uses the saved password when there is one', () => {
    localStorage.setItem(
      `meshloom-server-password:repeater:${REPEATER.public_key}`,
      JSON.stringify({ password: 'admin-pw' })
    );
    renderPalette([REPEATER]);

    fireEvent.keyDown(document, { key: 'k', ctrlKey: true });
    expect(screen.getByText(i18n.t('commandPalette.loginLoadAll'))).toBeInTheDocument();
    expect(screen.queryByText(i18n.t('commandPalette.guestLoginLoadAll'))).not.toBeInTheDocument();
    localStorage.clear();
  });
});
