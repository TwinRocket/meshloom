import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { ServerLoginStatusBanner } from '../components/ServerLoginStatusBanner';
import i18n from '../i18n';
import fEn from '../i18n/locales/slices/f.en.json';
import fFr from '../i18n/locales/slices/f.fr.json';
import type { ServerLoginRole } from '../types';
import {
  isKnownNonAdminRole,
  parseServerLoginRole,
  sessionRoleFromResponse,
  type ServerLoginAttemptState,
} from '../utils/serverLoginState';

i18n.addResourceBundle('en', 'translation', fEn, true, true);
i18n.addResourceBundle('fr', 'translation', fFr, true, true);

const confirmed: ServerLoginAttemptState = {
  method: 'password',
  outcome: 'confirmed',
  summary: 'ok',
  details: null,
  heardBack: true,
  at: 0,
};

function renderBanner(
  attempt: ServerLoginAttemptState | null,
  role: ServerLoginRole | null,
  entity: 'repeater' | 'room' = 'repeater'
) {
  const onReenterPassword = vi.fn();
  render(
    <ServerLoginStatusBanner
      attempt={attempt}
      loading={false}
      canRetryPassword={false}
      onRetryPassword={vi.fn()}
      onRetryBlank={vi.fn()}
      onReenterPassword={onReenterPassword}
      role={role}
      entity={entity}
    />
  );
  return { onReenterPassword };
}

describe('server login role helpers', () => {
  it('takes the role of a confirmed login only', () => {
    expect(
      sessionRoleFromResponse({ status: 'ok', authenticated: true, message: null, role: 'guest' })
    ).toBe('guest');
    expect(sessionRoleFromResponse({ status: 'ok', authenticated: true, message: null })).toBe(
      'unknown'
    );
    expect(
      sessionRoleFromResponse({
        status: 'timeout',
        authenticated: false,
        message: null,
        role: 'admin',
      })
    ).toBe(null);
  });

  it('treats only guest, read-only and read-write as refused CLI', () => {
    expect(isKnownNonAdminRole('guest')).toBe(true);
    expect(isKnownNonAdminRole('read_only')).toBe(true);
    expect(isKnownNonAdminRole('read_write')).toBe(true);
    expect(isKnownNonAdminRole('admin')).toBe(false);
    expect(isKnownNonAdminRole('unknown')).toBe(false);
    expect(isKnownNonAdminRole(null)).toBe(false);
  });

  it('reads back a stored role and nothing else', () => {
    expect(parseServerLoginRole('read_only')).toBe('read_only');
    expect(parseServerLoginRole('root')).toBe(null);
    expect(parseServerLoginRole(undefined)).toBe(null);
  });
});

describe('ServerLoginStatusBanner', () => {
  it('keeps showing a confirmed admin login with a way to log in again', () => {
    const { onReenterPassword } = renderBanner(confirmed, 'admin');

    expect(screen.getByText(i18n.t('repeater.roleAdmin'))).toBeInTheDocument();
    expect(screen.queryByRole('link')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: i18n.t('repeater.logInAgain') }));
    expect(onReenterPassword).toHaveBeenCalledTimes(1);
  });

  it('says a guest login cannot reach the settings, with a docs link', () => {
    renderBanner(confirmed, 'guest');

    expect(screen.getByTestId('server-login-role')).toHaveTextContent(i18n.t('repeater.roleGuest'));
    expect(
      screen.getByRole('link', { name: i18n.t('settings.common.learnMore') })
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: i18n.t('repeater.logInAgain') })).toBeInTheDocument();
  });

  it('shows the role of a resumed session', () => {
    renderBanner(null, 'read_only');
    expect(screen.getByTestId('server-login-role')).toHaveTextContent(
      i18n.t('repeater.roleReadOnly')
    );
  });

  it('falls back to the resumed-session line when no role was kept', () => {
    renderBanner(null, null);
    expect(screen.getByText(i18n.t('repeater.sessionResumed'))).toBeInTheDocument();
  });

  it('says when the server did not report the role', () => {
    renderBanner(confirmed, 'unknown');
    expect(screen.getByText(i18n.t('repeater.roleUnknown'))).toBeInTheDocument();
  });

  it('uses the room wording for a room server', () => {
    renderBanner(confirmed, 'guest', 'room');
    expect(screen.getByTestId('server-login-role')).toHaveTextContent(i18n.t('room.roleGuest'));
  });

  it('has its copy in both languages', () => {
    for (const key of [
      'repeater.roleAdmin',
      'repeater.roleGuest',
      'repeater.roleReadOnly',
      'repeater.roleReadWrite',
      'repeater.roleUnknown',
      'repeater.adminRequired',
      'repeater.consoleAdminRequired',
      'room.roleGuest',
      'room.adminRequired',
      'room.consoleAdminRequired',
    ]) {
      expect(i18n.getFixedT('en')(key)).not.toBe(key);
      expect(i18n.getFixedT('fr')(key)).not.toBe(key);
      expect(i18n.getFixedT('fr')(key)).not.toBe(i18n.getFixedT('en')(key));
    }
  });
});
