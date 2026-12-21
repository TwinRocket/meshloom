import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { ApiError, api, formatApiError } from '../api';
import { reportAuthRequired } from '../auth/authEvents';
import { passwordStrength } from '../auth/passwordStrength';
import { SessionProvider, useSession } from '../auth/SessionProvider';
import { KIOSK_SETUP_POLL_MS } from '../auth/SetupPage';
import type { AuthSessionInfo } from '../auth/types';
import i18n from '../i18n';

const base: AuthSessionInfo = {
  authenticated: false,
  setup_required: false,
  setup_local_only: false,
  methods: { password: true, ingress: false },
};
const admin = { id: 1, username: 'owner', display_name: 'Olive', role: 'admin' as const };
const signedIn: AuthSessionInfo = {
  ...base,
  authenticated: true,
  user: admin,
  via: 'lan',
  instance: { version: '5.0.0' },
};

function jsonResponse(body: unknown, status = 200, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json', ...headers },
  });
}

/** Routes /api/auth calls to canned answers; anything else is a 404. */
function stubFetch(routes: Record<string, () => Response>) {
  const fn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input).replace('./api', '');
    const handler = routes[`${init?.method ?? 'GET'} ${url}`];
    return handler ? handler() : jsonResponse({ detail: 'nope' }, 404);
  });
  vi.stubGlobal('fetch', fn);
  return fn;
}

function Probe() {
  const { user } = useSession();
  return <p data-testid="app">app for {user?.display_name}</p>;
}

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options);

/**
 * Lets the effects of the last commit run. The session lands from a promise, outside
 * `act`, so React schedules its passive effects (the gate's event listeners) after the
 * DOM already shows the app: an event reported right then reaches nobody.
 */
const settled = () => act(async () => {});

async function fillSetupForm(user: ReturnType<typeof userEvent.setup>) {
  await user.type(await screen.findByLabelText(t('auth.username')), 'owner');
  await user.type(screen.getByLabelText(t('auth.password')), 'correct horse battery');
  await user.type(screen.getByLabelText(t('auth.setup.confirmPassword')), 'correct horse battery');
}

beforeEach(async () => {
  await i18n.changeLanguage('fr');
});
afterEach(() => vi.unstubAllGlobals());

describe('session gate', () => {
  it('shows the setup page on a fresh instance, then loads the app without a reload', async () => {
    const user = userEvent.setup();
    const fetchFn = stubFetch({
      'GET /auth/session': () => jsonResponse({ ...base, setup_required: true }),
      'POST /auth/setup': () => jsonResponse(signedIn),
    });
    render(
      <SessionProvider>
        <Probe />
      </SessionProvider>
    );
    await screen.findByRole('heading', { name: t('auth.setup.title') });
    expect(screen.queryByTestId('app')).toBeNull();

    // Paste, not type: one change event per field instead of one re-render per key, so the
    // form's readiness no longer depends on how fast the machine runs 60 keystrokes.
    for (const [label, value] of [
      [t('auth.username'), 'owner'],
      [t('auth.password'), 'correct horse battery'],
      [t('auth.setup.confirmPassword'), 'correct horse battery'],
    ]) {
      await user.click(screen.getByLabelText(label));
      await user.paste(value);
    }
    await user.click(screen.getByRole('button', { name: t('auth.setup.submit') }));

    expect(await screen.findByTestId('app')).toHaveTextContent('app for Olive');
    const post = fetchFn.mock.calls.find(([, init]) => init?.method === 'POST')!;
    expect(JSON.parse(String(post[1]!.body))).toEqual({
      username: 'owner',
      password: 'correct horse battery',
    });
  });

  it('asks for the 4.x Basic login when the server says so, and sends it', async () => {
    const user = userEvent.setup();
    const fetchFn = stubFetch({
      'GET /auth/session': () =>
        jsonResponse({ ...base, setup_required: true, setup_legacy_basic: true }),
      'POST /auth/setup': () => jsonResponse(signedIn),
    });
    render(
      <SessionProvider>
        <Probe />
      </SessionProvider>
    );
    expect(await screen.findByText(t('auth.setup.legacyBasic.title'))).toBeInTheDocument();
    await fillSetupForm(user);
    const submit = screen.getByRole('button', { name: t('auth.setup.submit') });
    await user.click(submit);
    expect(screen.getByText(t('auth.setup.missing.legacyBasic'))).toBeInTheDocument();
    expect(fetchFn.mock.calls.some(([, init]) => init?.method === 'POST')).toBe(false);
    await user.type(screen.getByLabelText(t('auth.setup.legacyBasic.username')), 'mesh');
    await user.type(screen.getByLabelText(t('auth.setup.legacyBasic.password')), 'old secret');
    await user.click(submit);

    expect(await screen.findByTestId('app')).toBeInTheDocument();
    const post = fetchFn.mock.calls.find(([, init]) => init?.method === 'POST')!;
    expect(JSON.parse(String(post[1]!.body))).toEqual({
      username: 'owner',
      password: 'correct horse battery',
      legacy_basic_username: 'mesh',
      legacy_basic_password: 'old secret',
    });
  });

  it('keeps a wrong 4.x Basic login on the form', async () => {
    const user = userEvent.setup();
    stubFetch({
      'GET /auth/session': () =>
        jsonResponse({ ...base, setup_required: true, setup_legacy_basic: true }),
      'POST /auth/setup': () =>
        jsonResponse({ detail: { code: 'auth_setup_legacy_basic_invalid', message: 'no' } }, 401),
    });
    render(
      <SessionProvider>
        <Probe />
      </SessionProvider>
    );
    await fillSetupForm(user);
    await user.type(screen.getByLabelText(t('auth.setup.legacyBasic.username')), 'mesh');
    await user.type(screen.getByLabelText(t('auth.setup.legacyBasic.password')), 'wrong');
    await user.click(screen.getByRole('button', { name: t('auth.setup.submit') }));

    expect(await screen.findByRole('alert')).toHaveTextContent(
      t('errors.auth_setup_legacy_basic_invalid')
    );
    expect(screen.getByRole('heading', { name: t('auth.setup.title') })).toBeInTheDocument();
  });

  it('creates the administrator with no code to fetch', async () => {
    const user = userEvent.setup();
    const fetchFn = stubFetch({
      'GET /auth/session': () => jsonResponse({ ...base, setup_required: true }),
      'POST /auth/setup': () => jsonResponse(signedIn),
    });
    render(
      <SessionProvider>
        <Probe />
      </SessionProvider>
    );
    await fillSetupForm(user);
    await user.click(screen.getByRole('button', { name: t('auth.setup.submit') }));

    expect(await screen.findByTestId('app')).toBeInTheDocument();
    const post = fetchFn.mock.calls.find(([, init]) => init?.method === 'POST')!;
    expect(JSON.parse(String(post[1]!.body))).toEqual({
      username: 'owner',
      password: 'correct horse battery',
    });
  });

  it('shows no form from outside the local network, only where to go', async () => {
    stubFetch({
      'GET /auth/session': () =>
        jsonResponse({
          ...base,
          setup_required: true,
          setup_local_only: true,
          setup_local_url: 'http://192.168.1.5:8000',
        }),
    });
    render(
      <SessionProvider>
        <Probe />
      </SessionProvider>
    );
    expect(await screen.findByText(t('auth.setup.localOnly.title'))).toBeInTheDocument();
    expect(screen.getByText(t('auth.setup.localOnly.description'))).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'http://192.168.1.5:8000' })).toHaveAttribute(
      'href',
      'http://192.168.1.5:8000'
    );
    expect(screen.getByRole('link', { name: t('settings.common.learnMore') })).toHaveAttribute(
      'href',
      expect.stringContaining('/docs/first-run/')
    );
    expect(screen.queryByLabelText(t('auth.username'))).toBeNull();
    expect(screen.queryByText(/meshloom-admin/)).toBeNull();
  });

  it('asks for the local network without an address when the server has none', async () => {
    stubFetch({
      'GET /auth/session': () =>
        jsonResponse({ ...base, setup_required: true, setup_local_only: true }),
    });
    render(
      <SessionProvider>
        <Probe />
      </SessionProvider>
    );
    expect(await screen.findByText(t('auth.setup.localOnly.title'))).toBeInTheDocument();
    expect(screen.getAllByRole('link')).toHaveLength(1); // the docs link alone
    expect(screen.queryByLabelText(t('auth.username'))).toBeNull();
  });

  it('switches to the local network page when a submit is refused for that', async () => {
    const user = userEvent.setup();
    let refused = false;
    stubFetch({
      'GET /auth/session': () =>
        jsonResponse(
          refused
            ? {
                ...base,
                setup_required: true,
                setup_local_only: true,
                setup_local_url: 'http://10.0.0.4:8000',
              }
            : { ...base, setup_required: true }
        ),
      'POST /auth/setup': () => {
        refused = true;
        return jsonResponse({ detail: { code: 'auth_setup_local_only', message: 'no' } }, 403);
      },
    });
    render(
      <SessionProvider>
        <Probe />
      </SessionProvider>
    );
    await fillSetupForm(user);
    await user.click(screen.getByRole('button', { name: t('auth.setup.submit') }));

    expect(await screen.findByText(t('auth.setup.localOnly.title'))).toBeInTheDocument();
    expect(await screen.findByRole('link', { name: 'http://10.0.0.4:8000' })).toBeInTheDocument();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('keeps every other setup error on the form', async () => {
    const user = userEvent.setup();
    stubFetch({
      'GET /auth/session': () => jsonResponse({ ...base, setup_required: true }),
      'POST /auth/setup': () =>
        jsonResponse({ detail: { code: 'auth_setup_unavailable', message: 'later' } }, 503),
    });
    render(
      <SessionProvider>
        <Probe />
      </SessionProvider>
    );
    await fillSetupForm(user);
    await user.click(screen.getByRole('button', { name: t('auth.setup.submit') }));

    expect(await screen.findByRole('alert')).toHaveTextContent(t('errors.auth_setup_unavailable'));
    expect(screen.getByLabelText(t('auth.username'))).toBeInTheDocument();
  });

  it('shows the kiosk banner, with no code, on the kiosk screen', async () => {
    stubFetch({
      'GET /auth/session': () =>
        jsonResponse({ ...base, setup_required: true, kiosk_screen: true }),
    });
    render(
      <SessionProvider>
        <Probe />
      </SessionProvider>
    );
    expect(await screen.findByText(t('auth.setup.kioskBanner.title'))).toBeInTheDocument();
    expect(screen.getByText(t('auth.setup.kioskBanner.body'))).toBeInTheDocument();
  });

  it('opens the kiosk session once the administrator was created elsewhere', async () => {
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] });
    try {
      const kioskUser = { id: 2, username: 'kiosk', display_name: 'Kiosk', role: 'kiosk' as const };
      let adminExists = false;
      stubFetch({
        'GET /auth/session': () =>
          adminExists
            ? jsonResponse({ ...signedIn, user: kioskUser })
            : jsonResponse({
                ...base,
                authenticated: true,
                user: kioskUser,
                setup_required: true,
                kiosk_screen: true,
              }),
      });
      render(
        <SessionProvider>
          <Probe />
        </SessionProvider>
      );
      expect(await screen.findByText(t('auth.setup.kioskBanner.title'))).toBeInTheDocument();
      await act(async () => {
        vi.advanceTimersByTime(KIOSK_SETUP_POLL_MS);
      });
      expect(screen.queryByTestId('app')).toBeNull();
      adminExists = true;
      await act(async () => {
        vi.advanceTimersByTime(KIOSK_SETUP_POLL_MS);
      });
      expect(await screen.findByTestId('app')).toHaveTextContent('app for Kiosk');
    } finally {
      vi.useRealTimers();
    }
  });

  it('shows no kiosk banner elsewhere', async () => {
    stubFetch({
      'GET /auth/session': () => jsonResponse({ ...base, setup_required: true }),
    });
    render(
      <SessionProvider>
        <Probe />
      </SessionProvider>
    );
    await screen.findByLabelText(t('auth.username'));
    expect(screen.queryByText(t('auth.setup.kioskBanner.title'))).not.toBeInTheDocument();
  });

  it('says in red what is wrong with the password, and sends nothing until it is right', async () => {
    const user = userEvent.setup();
    const fetchFn = stubFetch({
      'GET /auth/session': () => jsonResponse({ ...base, setup_required: true }),
    });
    render(
      <SessionProvider>
        <Probe />
      </SessionProvider>
    );
    const username = await screen.findByLabelText(t('auth.username'));
    const submit = screen.getByRole('button', { name: t('auth.setup.submit') });
    // Pressed on an empty form, the button names every missing field and goes to the first.
    await user.click(submit);
    for (const field of ['username', 'password', 'confirm']) {
      expect(screen.getByText(t(`auth.setup.missing.${field}`))).toBeInTheDocument();
    }
    await waitFor(() => expect(username).toHaveFocus());
    await user.type(username, 'owner');
    await user.type(screen.getByLabelText(t('auth.password')), 'short');
    const tooShort = t('auth.setup.strength.tooShort', { length: 5, min_length: 10 });
    expect(screen.getByText(tooShort).closest('p')).toHaveClass('text-destructive');
    expect(screen.getByLabelText(t('auth.password'))).toBeInvalid();
    await user.click(submit);
    await waitFor(() => expect(screen.getByLabelText(t('auth.password'))).toHaveFocus());
    await user.type(screen.getByLabelText(t('auth.password')), ' but now long enough');
    await user.type(screen.getByLabelText(t('auth.setup.confirmPassword')), 'different');
    expect(screen.getByLabelText(t('auth.password'))).toBeValid();
    expect(screen.getByText(t('auth.setup.passwordMismatch'))).toBeInTheDocument();
    await user.click(submit);
    expect(fetchFn.mock.calls.some(([, init]) => init?.method === 'POST')).toBe(false);
  });

  it('shows the login page to an anonymous visitor and signs in', async () => {
    const user = userEvent.setup();
    stubFetch({
      'GET /auth/session': () => jsonResponse(base),
      'POST /auth/login': () => jsonResponse(signedIn),
    });
    render(
      <SessionProvider>
        <Probe />
      </SessionProvider>
    );
    await screen.findByRole('heading', { name: t('auth.login.title') });
    await user.type(screen.getByLabelText(t('auth.username')), 'owner');
    await user.type(screen.getByLabelText(t('auth.password')), 'whatever');
    await user.click(screen.getByRole('button', { name: t('auth.login.submit') }));
    expect(await screen.findByTestId('app')).toBeInTheDocument();
  });

  it('warns on a page that is not a secure context', async () => {
    vi.stubGlobal('isSecureContext', false);
    stubFetch({ 'GET /auth/session': () => jsonResponse(base) });
    render(
      <SessionProvider>
        <Probe />
      </SessionProvider>
    );
    expect(await screen.findByRole('note')).toHaveTextContent(t('auth.login.insecureContext'));
  });

  it('warns on https when the server saw http (an untrusted proxy)', async () => {
    vi.stubGlobal('location', { ...window.location, protocol: 'https:' });
    stubFetch({ 'GET /auth/session': () => jsonResponse({ ...base, secure: false }) });
    render(
      <SessionProvider>
        <Probe />
      </SessionProvider>
    );
    expect(await screen.findByText(t('auth.login.untrustedProxy'))).toBeInTheDocument();
  });

  it('says nothing about the proxy when the server saw https', async () => {
    vi.stubGlobal('location', { ...window.location, protocol: 'https:' });
    stubFetch({ 'GET /auth/session': () => jsonResponse({ ...base, secure: true }) });
    render(
      <SessionProvider>
        <Probe />
      </SessionProvider>
    );
    await screen.findByRole('heading', { name: t('auth.login.title') });
    expect(screen.queryByText(t('auth.login.untrustedProxy'))).toBeNull();
  });

  it('shows the wrong-password error and the rate-limit wait', async () => {
    const user = userEvent.setup();
    let answer = () =>
      jsonResponse({ detail: { code: 'auth_invalid_credentials', message: 'x' } }, 401);
    stubFetch({
      'GET /auth/session': () => jsonResponse(base),
      'POST /auth/login': () => answer(),
    });
    render(
      <SessionProvider>
        <Probe />
      </SessionProvider>
    );
    await screen.findByRole('heading', { name: t('auth.login.title') });
    await user.type(screen.getByLabelText(t('auth.username')), 'owner');
    await user.type(screen.getByLabelText(t('auth.password')), 'nope');
    await user.click(screen.getByRole('button', { name: t('auth.login.submit') }));
    expect(await screen.findByRole('alert')).toHaveTextContent(
      t('errors.auth_invalid_credentials')
    );
    // A failed login is a form error, not a lost session: the page stays the login page.
    expect(screen.getByRole('heading', { name: t('auth.login.title') })).toBeInTheDocument();

    answer = () =>
      jsonResponse({ detail: { code: 'auth_rate_limited', message: 'x' } }, 429, {
        'Retry-After': '42',
      });
    await user.type(screen.getByLabelText(t('auth.password')), 'nope');
    await user.click(screen.getByRole('button', { name: t('auth.login.submit') }));
    await waitFor(() =>
      expect(screen.getByRole('alert')).toHaveTextContent(
        t('errors.auth_rate_limited', { retry_after: 42 })
      )
    );
  });

  it('offers a retry when the server cannot be reached', async () => {
    const user = userEvent.setup();
    let up = false;
    stubFetch({
      'GET /auth/session': () => {
        if (!up) throw new TypeError('Failed to fetch');
        return jsonResponse(signedIn);
      },
    });
    render(
      <SessionProvider>
        <Probe />
      </SessionProvider>
    );
    await screen.findByText(t('auth.sessionLoadFailed'));
    up = true;
    await user.click(screen.getByRole('button', { name: t('auth.retry') }));
    expect(await screen.findByTestId('app')).toBeInTheDocument();
  });

  it('keeps the app mounted under a re-login dialog when a session expires, and resumes', async () => {
    const user = userEvent.setup();
    const restored = vi.fn();
    window.addEventListener('meshloom:auth-restored', restored);
    stubFetch({
      'GET /auth/session': () => jsonResponse(signedIn),
      'POST /auth/login': () => jsonResponse(signedIn),
    });
    render(
      <SessionProvider>
        <Probe />
        <input aria-label="draft" />
      </SessionProvider>
    );
    await screen.findByTestId('app');
    await user.type(screen.getByLabelText('draft'), 'half a message');

    await settled();

    act(() => reportAuthRequired('auth_required'));
    const dialog = await screen.findByTestId('relogin-dialog');
    expect(dialog).toBeInTheDocument();
    // Still mounted, state intact.
    expect(screen.getByTestId('app')).toBeInTheDocument();
    expect(screen.getByLabelText('draft')).toHaveValue('half a message');

    await user.type(screen.getByLabelText(t('auth.password')), 'pw');
    await user.click(within(dialog).getByRole('button', { name: t('auth.login.submit') }));
    await waitFor(() => expect(screen.queryByTestId('relogin-dialog')).toBeNull());
    expect(screen.getByLabelText('draft')).toHaveValue('half a message');
    expect(restored).toHaveBeenCalled();
    window.removeEventListener('meshloom:auth-restored', restored);
  });

  it('goes back to the setup page when the server reports no account at all', async () => {
    let session: AuthSessionInfo = signedIn;
    stubFetch({ 'GET /auth/session': () => jsonResponse(session) });
    render(
      <SessionProvider>
        <Probe />
      </SessionProvider>
    );
    await screen.findByTestId('app');
    session = { ...base, setup_required: true };
    await settled();
    act(() => reportAuthRequired('auth_setup_required'));
    await screen.findByRole('heading', { name: t('auth.setup.title') });
  });
});

describe('api.ts 401 and 429 handling', () => {
  it('reports a 401 on an app call to the gate with its code', async () => {
    const { onAuthRequired } = await import('../auth/authEvents');
    const seen = vi.fn();
    const off = onAuthRequired(seen);
    stubFetch({
      'GET /health': () =>
        jsonResponse({ detail: { code: 'auth_setup_required', message: 'x' } }, 401),
    });
    await expect(api.getHealth()).rejects.toBeInstanceOf(ApiError);
    expect(seen).toHaveBeenCalledWith('auth_setup_required');
    off();
  });

  it('does not report a 401 from the login or setup forms', async () => {
    const { onAuthRequired } = await import('../auth/authEvents');
    const seen = vi.fn();
    const off = onAuthRequired(seen);
    stubFetch({
      'POST /auth/login': () =>
        jsonResponse({ detail: { code: 'auth_invalid_credentials', message: 'x' } }, 401),
    });
    await expect(
      api.authLogin({ username: 'a', password: 'b', remember: false })
    ).rejects.toBeInstanceOf(ApiError);
    expect(seen).not.toHaveBeenCalled();
    off();
  });

  it('carries retry_after from the header or the params on a 429', async () => {
    stubFetch({
      'GET /health': () =>
        jsonResponse({ detail: { code: 'auth_rate_limited', message: 'x' } }, 429, {
          'Retry-After': '7',
        }),
    });
    const err = (await api.getHealth().catch((e: unknown) => e)) as ApiError;
    expect(err.retryAfter).toBe(7);
    expect(formatApiError(err, i18n.t)).toContain(
      t('errors.auth_rate_limited', { retry_after: 7 })
    );

    const fromParams = new ApiError('x', 429, {
      code: 'auth_rate_limited',
      params: { retry_after: 12 },
    });
    expect(formatApiError(fromParams, i18n.t)).toContain(
      t('errors.auth_rate_limited', { retry_after: 12 })
    );
  });
});

describe('passwordStrength', () => {
  it('grades by length only', () => {
    expect(passwordStrength('')).toBe('empty');
    expect(passwordStrength('short')).toBe('tooShort');
    expect(passwordStrength('twelve chars')).toBe('ok');
    expect(passwordStrength('a'.repeat(16))).toBe('good');
    expect(passwordStrength('a'.repeat(24))).toBe('strong');
  });
});

describe('review fixes', () => {
  it('scrolls inside the page so the submit button is reachable on a small viewport', async () => {
    // jsdom does no layout: assert the classes that make the page scroll (body is overflow:hidden).
    stubFetch({
      'GET /auth/session': () => jsonResponse({ ...base, setup_required: true }),
    });
    render(
      <SessionProvider>
        <Probe />
      </SessionProvider>
    );
    const layout = await screen.findByTestId('auth-layout');
    expect(layout).toHaveClass('h-dvh', 'overflow-y-auto');
    expect(layout.firstElementChild).toHaveClass('m-auto');
    expect(layout).not.toHaveClass('min-h-dvh');
    expect(screen.getByRole('button', { name: t('auth.setup.submit') })).toBeInTheDocument();
  });

  const ingressAnonymous: AuthSessionInfo = {
    ...base,
    methods: { password: false, ingress: true },
  };
  const ingressSignedIn: AuthSessionInfo = {
    ...signedIn,
    methods: { password: false, ingress: true },
    via: 'ingress',
  };

  it('mounts the app straight away for a Home Assistant user through ingress', async () => {
    const fetchFn = stubFetch({ 'GET /auth/session': () => jsonResponse(ingressSignedIn) });
    render(
      <SessionProvider>
        <Probe />
      </SessionProvider>
    );
    expect(await screen.findByTestId('app')).toHaveTextContent('Olive');
    expect(screen.queryByLabelText(t('auth.password'))).toBeNull();
    expect(fetchFn).toHaveBeenCalledTimes(1);
  });

  it('sends an anonymous ingress visit to Home Assistant, not to a password form', async () => {
    const user = userEvent.setup();
    let session = { ...ingressAnonymous, setup_required: true };
    const fetchFn = stubFetch({ 'GET /auth/session': () => jsonResponse(session) });
    render(
      <SessionProvider>
        <Probe />
      </SessionProvider>
    );
    await screen.findByRole('heading', { name: t('auth.ingress.title') });
    expect(screen.queryByLabelText(t('auth.password'))).toBeNull();
    expect(screen.queryByRole('heading', { name: t('auth.setup.title') })).toBeNull();
    expect(screen.queryByTestId('app')).toBeNull();

    session = ingressSignedIn;
    await user.click(screen.getByRole('button', { name: t('auth.ingress.retry') }));
    await screen.findByTestId('app');
    expect(fetchFn).toHaveBeenCalledTimes(2);
  });

  it('reloads the gate instead of asking a password when ingress loses the user', async () => {
    let session: AuthSessionInfo = ingressSignedIn;
    stubFetch({ 'GET /auth/session': () => jsonResponse(session) });
    render(
      <SessionProvider>
        <Probe />
      </SessionProvider>
    );
    await screen.findByTestId('app');
    session = ingressAnonymous;
    await settled();
    act(() => reportAuthRequired('auth_required'));
    await screen.findByRole('heading', { name: t('auth.ingress.title') });
    expect(screen.queryByTestId('relogin-dialog')).toBeNull();
  });

  it('says so when Sign out cannot end a server-side sign-in, and frees the button', async () => {
    const user = userEvent.setup();
    stubFetch({
      'GET /auth/session': () => jsonResponse(signedIn),
      'POST /auth/logout': () => jsonResponse({ ok: true }),
    });
    const { UserMenu } = await import('../auth/UserMenu');
    render(
      <SessionProvider>
        <UserMenu />
      </SessionProvider>
    );
    await user.click(await screen.findByRole('button', { name: /Olive/ }));
    await user.click(screen.getByRole('button', { name: t('auth.userMenu.signOut') }));
    expect(await screen.findByText(t('auth.userMenu.stillSignedInNote'))).toBeInTheDocument();
    expect(screen.getByRole('button', { name: t('auth.userMenu.signOut') })).toBeEnabled();
  });
});
