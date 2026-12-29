import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { ApiError, api } from '../api';
import type { AuthSettings, AuthUserRow } from '../auth/types';
import { SettingsAccessSection } from '../components/settings/SettingsAccessSection';
import { SettingsConnectionSection } from '../components/settings/SettingsConnectionSection';
import {
  AccessSecurityNoticeBanner,
  AccessTrustedNetworksPanel,
} from '../components/settings/AccessTrustedNetworksPanel';
import { AccessUsersPanel } from '../components/settings/AccessUsersPanel';
import { toast } from '../components/ui/sonner';
import i18n from '../i18n';
import { requestSettingsAnchor } from '../utils/urlHash';

vi.mock('../components/ui/sonner', () => ({
  toast: Object.assign(vi.fn(), { error: vi.fn(), success: vi.fn(), warning: vi.fn() }),
  Toaster: () => null,
}));

// The test language is the app default (French): assertions go through the same i18n.
const t = i18n.t.bind(i18n);

const user = (over: Partial<AuthUserRow>): AuthUserRow => ({
  id: 2,
  username: 'tablet',
  display_name: '',
  role: 'kiosk',
  provider: 'local',
  disabled: false,
  must_change_password: false,
  has_password: false,
  totp_enabled: false,
  created_at: 1,
  updated_at: 1,
  ...over,
});

let settings: AuthSettings;

beforeEach(() => {
  settings = {
    trusted_proxies: [],
    audit_retention_days: 366,
    ingress_default_role: 'member',
    trusted_networks: [],
    security_notices: [],
  };
  vi.spyOn(api, 'getAuthSettings').mockImplementation(async () => settings);
  vi.spyOn(api, 'listAuthUsers').mockResolvedValue([
    user({ id: 1, username: 'root', role: 'admin' }),
    user({ id: 2, username: 'tablet' }),
    user({ id: 3, username: 'gone', disabled: true }),
  ]);
});
afterEach(() => vi.restoreAllMocks());

async function addRule(cidr: string, userId: string) {
  fireEvent.click(await screen.findByText(t('settings.access.trustedNetworks.add')));
  const inputs = screen.getAllByLabelText(t('settings.access.trustedNetworks.cidr'));
  fireEvent.change(inputs[inputs.length - 1], { target: { value: cidr } });
  const selects = screen.getAllByLabelText(t('settings.access.trustedNetworks.user'));
  fireEvent.change(selects[selects.length - 1], { target: { value: userId } });
}

describe('AccessTrustedNetworksPanel', () => {
  it('shows the login-free switch off with its warning, and saves it at once', async () => {
    settings.trusted_networks = [{ cidr: '192.168.1.0/24', user_id: 2 }];
    const patch = vi
      .spyOn(api, 'patchAuthSettings')
      .mockResolvedValue({ ...settings, lan_login_free: true });
    render(<AccessTrustedNetworksPanel />);
    const box = await screen.findByLabelText(t('settings.access.trustedNetworks.switch'));
    expect(box).not.toBeChecked();
    expect(screen.getByTestId('lan-login-free-warning')).toHaveTextContent(
      t('settings.access.trustedNetworks.switchWarning')
    );
    expect(screen.getByTestId('lan-login-free-off-notice')).toBeInTheDocument();
    fireEvent.click(box);
    await waitFor(() => expect(patch).toHaveBeenCalledWith({ lan_login_free: true }));
    await waitFor(() => expect(box).toBeChecked());
    expect(screen.queryByTestId('lan-login-free-off-notice')).toBeNull();
    expect(toast.success).toHaveBeenCalledWith(t('settings.access.trustedNetworks.switchOn'));
  });

  it('reads the switch as on, and turns it off', async () => {
    settings.lan_login_free = true;
    const patch = vi
      .spyOn(api, 'patchAuthSettings')
      .mockResolvedValue({ ...settings, lan_login_free: false });
    render(<AccessTrustedNetworksPanel />);
    const box = await screen.findByLabelText(t('settings.access.trustedNetworks.switch'));
    expect(box).toBeChecked();
    fireEvent.click(box);
    await waitFor(() => expect(patch).toHaveBeenCalledWith({ lan_login_free: false }));
    await waitFor(() => expect(box).not.toBeChecked());
  });

  it('keeps the switch as it was when the server refuses', async () => {
    vi.spyOn(api, 'patchAuthSettings').mockRejectedValue(
      new ApiError('Forbidden', 403, { code: 'auth_forbidden', message: 'x' })
    );
    render(<AccessTrustedNetworksPanel />);
    const box = await screen.findByLabelText(t('settings.access.trustedNetworks.switch'));
    fireEvent.click(box);
    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    expect(box).not.toBeChecked();
  });

  it('saves a rule and offers only enabled, non-administrator accounts', async () => {
    const patch = vi.spyOn(api, 'patchAuthSettings').mockResolvedValue({
      ...settings,
      trusted_networks: [{ cidr: '192.168.1.0/24', user_id: 2 }],
    });
    render(<AccessTrustedNetworksPanel />);
    expect(await screen.findByText(t('settings.access.trustedNetworks.none'))).toBeInTheDocument();
    const save = screen.getByText(t('settings.access.trustedNetworks.save'));
    expect(save.closest('button')).toBeDisabled();

    await addRule(' 192.168.1.0/24 ', '2');
    const options = Array.from(
      screen.getByLabelText(t('settings.access.trustedNetworks.user')).querySelectorAll('option')
    ).map((option) => option.getAttribute('value'));
    expect(options).toEqual(['', '2']);

    fireEvent.click(save);
    await waitFor(() =>
      expect(patch).toHaveBeenCalledWith({
        trusted_networks: [{ cidr: '192.168.1.0/24', user_id: 2 }],
      })
    );
    await waitFor(() =>
      expect(toast.success).toHaveBeenCalledWith(t('settings.access.trustedNetworks.saved'))
    );
  });

  it('says why there is no account to choose, with a link to the user list', async () => {
    vi.spyOn(api, 'listAuthUsers').mockResolvedValue([
      user({ id: 1, username: 'root', role: 'admin' }),
      user({ id: 3, username: 'gone', disabled: true }),
    ]);
    render(<AccessTrustedNetworksPanel />);
    const note = await screen.findByTestId('trusted-networks-no-account');
    expect(note).toHaveTextContent(
      t('settings.access.trustedNetworks.noAccount', {
        option: t('settings.access.users.mustChange'),
      })
    );
    expect(
      screen.getByRole('link', { name: t('settings.access.trustedNetworks.noAccountLink') })
    ).toHaveAttribute('href', '#settings/access/users');
  });

  it('opens at the user list for the users anchor, even when the list cannot load', async () => {
    const scrolled: string[] = [];
    const original = Element.prototype.scrollIntoView;
    Element.prototype.scrollIntoView = function (this: Element) {
      scrolled.push(this.id);
    };
    try {
      vi.spyOn(api, 'listAuthUsers').mockRejectedValue(new Error('offline'));
      requestSettingsAnchor('access', 'users');
      const first = render(<AccessUsersPanel />);
      expect(await screen.findByRole('alert')).toBeInTheDocument();
      expect(scrolled).toEqual(['access-users']);

      // The anchor is spent: the next ordinary visit does not jump.
      first.unmount();
      render(<AccessUsersPanel />);
      expect(await screen.findByRole('alert')).toBeInTheDocument();
      expect(scrolled).toEqual(['access-users']);
    } finally {
      Element.prototype.scrollIntoView = original;
    }
  });

  it('says nothing about missing accounts when one can be chosen', async () => {
    render(<AccessTrustedNetworksPanel />);
    await screen.findByText(t('settings.access.trustedNetworks.add'));
    expect(screen.queryByTestId('trusted-networks-no-account')).toBeNull();
  });

  it('lists a saved rule naming an administrator as refused, and never offers one', async () => {
    settings.trusted_networks = [
      { cidr: '10.0.0.0/24', user_id: 1 },
      { cidr: '192.168.1.0/24', user_id: 2 },
    ];
    render(<AccessTrustedNetworksPanel />);
    const warning = await screen.findByTestId('trusted-networks-admin-warning');
    expect(warning).toHaveTextContent(
      t('settings.access.trustedNetworks.adminWarning', { networks: '10.0.0.0/24' })
    );
    expect(warning).not.toHaveTextContent('192.168.1.0/24');
    const [adminSelect, tabletSelect] = screen.getAllByLabelText(
      t('settings.access.trustedNetworks.user')
    );
    // The saved admin stays visible on its own rule, and is offered nowhere else.
    expect(adminSelect).toHaveValue('1');
    const offered = Array.from(tabletSelect.querySelectorAll('option')).map((o) => o.value);
    expect(offered).toEqual(['', '2']);
  });

  it('shows the refused switch with the rules naming an administrator', async () => {
    settings.trusted_networks = [{ cidr: '10.0.0.0/24', user_id: 1 }];
    vi.spyOn(api, 'patchAuthSettings').mockRejectedValue(
      new ApiError('Conflict', 409, {
        code: 'auth_lan_login_free_admin_rules',
        message: 'admin rules',
        params: { cidrs: '10.0.0.0/24' },
      })
    );
    render(<AccessTrustedNetworksPanel />);
    const box = await screen.findByLabelText(t('settings.access.trustedNetworks.switch'));
    fireEvent.click(box);
    const expected = t('errors.auth_lan_login_free_admin_rules', { cidrs: '10.0.0.0/24' });
    expect(expected).toContain('10.0.0.0/24');
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith(expected));
    expect(box).not.toBeChecked();
  });

  it('explains the refusal of a rule naming an administrator', async () => {
    vi.spyOn(api, 'patchAuthSettings').mockRejectedValue(
      new ApiError('Bad Request', 400, {
        code: 'auth_trusted_network_user_admin',
        message: 'admin',
        params: { cidr: '10.0.0.0/24' },
      })
    );
    render(<AccessTrustedNetworksPanel />);
    await addRule('10.0.0.0/24', '2');
    fireEvent.click(screen.getByText(t('settings.access.trustedNetworks.save')));
    const expected = t('errors.auth_trusted_network_user_admin', { cidr: '10.0.0.0/24' });
    expect(expected).toContain('10.0.0.0/24');
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith(expected));
  });

  it('shows the coded refusal of an overlap with a trusted proxy', async () => {
    vi.spyOn(api, 'patchAuthSettings').mockRejectedValue(
      new ApiError('Bad Request', 400, {
        code: 'auth_trusted_network_overlaps_proxy',
        message: 'overlap',
        params: { cidr: '192.168.1.0/24', proxy: '192.168.1.5/32' },
      })
    );
    render(<AccessTrustedNetworksPanel />);
    await addRule('192.168.1.0/24', '2');
    fireEvent.click(screen.getByText(t('settings.access.trustedNetworks.save')));
    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith(
        t('errors.auth_trusted_network_overlaps_proxy', {
          cidr: '192.168.1.0/24',
          proxy: '192.168.1.5/32',
        })
      )
    );
  });

  it('removes a saved rule', async () => {
    settings.trusted_networks = [{ cidr: '192.168.1.0/24', user_id: 2 }];
    const patch = vi.spyOn(api, 'patchAuthSettings').mockResolvedValue({
      ...settings,
      trusted_networks: [],
    });
    render(<AccessTrustedNetworksPanel />);
    fireEvent.click(await screen.findByText(t('settings.access.trustedNetworks.remove')));
    fireEvent.click(screen.getByText(t('settings.access.trustedNetworks.save')));
    await waitFor(() => expect(patch).toHaveBeenCalledWith({ trusted_networks: [] }));
  });
});

describe('Access security notice', () => {
  it('renders nothing without a notice', () => {
    const { container } = render(<AccessSecurityNoticeBanner notices={[]} />);
    expect(container).toBeEmptyDOMElement();
  });

  it('shows the server notices at the top of Users & Access', async () => {
    settings.trusted_networks = [{ cidr: '192.168.1.0/24', user_id: 1 }];
    settings.security_notices = ['trusted_admin_reduced_plugin_isolation'];
    vi.spyOn(api, 'getAuthAudit').mockResolvedValue({ entries: [], next_cursor: null });
    render(<SettingsAccessSection />);
    const notice = await screen.findByTestId('access-security-notice');
    expect(notice).toHaveTextContent(
      t('settings.access.securityNotice.trusted_admin_reduced_plugin_isolation')
    );
  });

  it('shows them above the tabs of Connection, with the rules on the Local network tab', async () => {
    settings.trusted_networks = [{ cidr: '192.168.1.0/24', user_id: 1 }];
    settings.security_notices = ['trusted_admin_reduced_plugin_isolation'];
    render(<SettingsConnectionSection />);
    expect(await screen.findByTestId('access-security-notice')).toHaveTextContent(
      t('settings.access.securityNotice.trusted_admin_reduced_plugin_isolation')
    );
    await userEvent.setup().click(screen.getByTestId('connection-tab-lan'));
    expect(await screen.findByTestId('trusted-networks-admin-warning')).toBeInTheDocument();
  });

  it('shows the public or wide network notice in both languages', () => {
    const notice = 'trusted_network_public_or_wide' as const;
    render(<AccessSecurityNoticeBanner notices={[notice]} />);
    const text = t(`settings.access.securityNotice.${notice}`);
    expect(screen.getByTestId('access-security-notice')).toHaveTextContent(text);
    expect(text).not.toBe(`settings.access.securityNotice.${notice}`);
    expect(i18n.t(`settings.access.securityNotice.${notice}`, { lng: 'en' })).not.toBe(text);
  });
});

describe('trusted network refusals', () => {
  it('explains a rule for an account that must change its password', async () => {
    vi.spyOn(api, 'patchAuthSettings').mockRejectedValue(
      new ApiError('Bad Request', 400, {
        code: 'auth_trusted_network_user_must_change',
        message: 'must change',
        params: { cidr: '192.168.1.0/24' },
      })
    );
    render(<AccessTrustedNetworksPanel />);
    await addRule('192.168.1.0/24', '2');
    fireEvent.click(screen.getByText(t('settings.access.trustedNetworks.save')));
    const expected = t('errors.auth_trusted_network_user_must_change', { cidr: '192.168.1.0/24' });
    expect(expected).toContain('192.168.1.0/24');
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith(expected));
  });
});

describe('AccessTrustedNetworksPanel live notices', () => {
  it('warns about a public or wide network while typing, before saving', async () => {
    render(<AccessTrustedNetworksPanel />);
    await addRule('192.168.1.0/24', '2');
    expect(screen.queryByTestId('trusted-networks-wide-warning')).toBeNull();
    const input = screen.getByLabelText(t('settings.access.trustedNetworks.cidr'));
    fireEvent.change(input, { target: { value: '8.8.8.0/24' } });
    expect(screen.getByTestId('trusted-networks-wide-warning')).toBeInTheDocument();
    fireEvent.change(input, { target: { value: '10.0.0.0/8' } });
    expect(screen.getByTestId('trusted-networks-wide-warning')).toBeInTheDocument();
    fireEvent.change(input, { target: { value: '8.8.' } });
    expect(screen.queryByTestId('trusted-networks-wide-warning')).toBeNull();
  });

  it('flags a saved rule whose account is disabled or must change its password', async () => {
    settings.trusted_networks = [
      { cidr: '192.168.1.0/24', user_id: 3 },
      { cidr: '192.168.2.0/24', user_id: 4 },
      { cidr: '192.168.3.0/24', user_id: 2 },
    ];
    vi.spyOn(api, 'listAuthUsers').mockResolvedValue([
      user({ id: 2, username: 'tablet' }),
      user({ id: 3, username: 'gone', disabled: true }),
      user({ id: 4, username: 'fresh', must_change_password: true }),
    ]);
    render(<AccessTrustedNetworksPanel />);
    const notes = await screen.findAllByTestId('trusted-networks-inactive-user');
    expect(notes).toHaveLength(2);
    expect(notes[0].textContent).toBe(
      t('settings.access.trustedNetworks.userDisabledNotice', { cidr: '192.168.1.0/24' })
    );
    expect(notes[1].textContent).toBe(
      t('settings.access.trustedNetworks.userMustChangeNotice', { cidr: '192.168.2.0/24' })
    );
  });
});
