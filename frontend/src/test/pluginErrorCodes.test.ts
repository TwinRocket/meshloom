/**
 * Error codes of the plugin routes (`app/routers/plugins.py`) and the notification rules
 * (`app/routers/push.py`) that used to fall back to the backend's English message.
 */

import { describe, expect, it } from 'vitest';

import { ApiError, formatApiError } from '../api';
import i18n from '../i18n';
import ccEn from '../i18n/locales/slices/cc.en.json';
import ccFr from '../i18n/locales/slices/cc.fr.json';

i18n.addResourceBundle('en', 'translation', ccEn, true, true);
i18n.addResourceBundle('fr', 'translation', ccFr, true, true);

const CODES = [
  'plugins_paused',
  'not_local',
  'source_invalid',
  'test_text_too_long',
  'test_target_ambiguous',
  'hook_not_declared',
  'contact_not_found',
  'channel_not_found',
  'test_timeout',
  'notification_conversations_limit',
] as const;

describe('plugin and notification error codes', () => {
  it.each(['en', 'fr'] as const)('translates every code in %s', (lang) => {
    const t = i18n.getFixedT(lang);
    for (const code of CODES) {
      const err = new ApiError('backend message', 400, { code, message: 'backend message' });
      expect(formatApiError(err, t)).not.toBe('backend message');
    }
  });

  it('names the conversations limit', () => {
    const err = new ApiError('x', 400, {
      code: 'notification_conversations_limit',
      params: { max: 256 },
    });
    expect(formatApiError(err, i18n.getFixedT('en'))).toContain('256');
  });
});
