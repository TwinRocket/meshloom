import i18n from '../i18n';
import type { RepeaterLoginResponse, ServerLoginRole } from '../types';

export type ServerLoginMethod = 'password' | 'blank';
export type ServerLoginEntity = 'repeater' | 'room';

export type ServerLoginAttemptState =
  | {
      method: ServerLoginMethod;
      outcome: 'confirmed';
      summary: string;
      details: string | null;
      heardBack: true;
      at: number;
    }
  | {
      method: ServerLoginMethod;
      outcome: 'not_confirmed';
      summary: string;
      details: string | null;
      heardBack: boolean;
      at: number;
    }
  | {
      method: ServerLoginMethod;
      outcome: 'request_failed';
      summary: string;
      details: string | null;
      heardBack: false;
      at: number;
    };

function getServerLoginMethodLabel(method: ServerLoginMethod, entity: ServerLoginEntity): string {
  return method === 'password'
    ? i18n.t(`${entity}.loginMethodPassword`)
    : i18n.t(`${entity}.loginMethodExisting`);
}

export function getServerLoginAttemptTone(
  attempt: ServerLoginAttemptState | null
): 'success' | 'warning' | 'destructive' | 'muted' {
  if (!attempt) return 'muted';
  if (attempt.outcome === 'confirmed') return 'success';
  if (attempt.outcome === 'not_confirmed') return 'warning';
  return 'destructive';
}

export function buildServerLoginAttemptFromResponse(
  method: ServerLoginMethod,
  result: RepeaterLoginResponse,
  entity: ServerLoginEntity
): ServerLoginAttemptState {
  const methodLabel = getServerLoginMethodLabel(method, entity);
  const at = Date.now();

  if (result.authenticated) {
    return {
      method,
      outcome: 'confirmed',
      summary: i18n.t(`${entity}.loginConfirmedSummary`),
      details: null,
      heardBack: true,
      at,
    };
  }

  if (result.status === 'timeout') {
    return {
      method,
      outcome: 'not_confirmed',
      summary: i18n.t(`${entity}.loginUnconfirmedSummary`),
      details: result.message ?? i18n.t(`${entity}.loginTimeoutDetail`, { method: methodLabel }),
      heardBack: false,
      at,
    };
  }

  return {
    method,
    outcome: 'not_confirmed',
    summary: i18n.t(`${entity}.loginNotConfirmedSummary`),
    details:
      result.message ??
      i18n.t(`${entity}.loginRespondedUnconfirmedDetail`, { method: methodLabel }),
    heardBack: true,
    at,
  };
}

export function buildServerLoginAttemptFromError(
  method: ServerLoginMethod,
  message: string,
  entity: ServerLoginEntity
): ServerLoginAttemptState {
  const methodLabel = getServerLoginMethodLabel(method, entity);
  return {
    method,
    outcome: 'request_failed',
    summary: i18n.t(`${entity}.loginRequestFailedSummary`),
    details: i18n.t(`${entity}.loginRequestFailedDetail`, { method: methodLabel, message }),
    heardBack: false,
    at: Date.now(),
  };
}

/**
 * The role the dashboard shows and acts on after a login: what the server
 * granted when it confirmed the login, `null` when nothing is known (no reply,
 * refused, request failed). `null` never blocks anything.
 */
export function sessionRoleFromResponse(result: RepeaterLoginResponse): ServerLoginRole | null {
  if (!result.authenticated) return null;
  return result.role ?? 'unknown';
}

/**
 * True for a role the firmware refuses CLI commands to (`ClientInfo::isAdmin()`):
 * guest, read-only and read-write. `unknown` and `null` are not known refusals,
 * so their commands are still sent.
 */
export function isKnownNonAdminRole(role: ServerLoginRole | null | undefined): boolean {
  return role === 'guest' || role === 'read_only' || role === 'read_write';
}

const SERVER_LOGIN_ROLES: readonly ServerLoginRole[] = [
  'admin',
  'read_write',
  'read_only',
  'guest',
  'unknown',
];

/** Narrows a stored value back to a role (anything else reads as unknown: `null`). */
export function parseServerLoginRole(value: unknown): ServerLoginRole | null {
  return typeof value === 'string' && (SERVER_LOGIN_ROLES as readonly string[]).includes(value)
    ? (value as ServerLoginRole)
    : null;
}
