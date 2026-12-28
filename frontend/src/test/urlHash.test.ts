/**
 * Tests for URL hash utilities.
 *
 * These tests verify the URL hash parsing and generation
 * for deep linking to conversations.
 */

import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { makeFeedConversation } from '../components/feed/feedConversation';
import {
  parseHashConversation,
  parseHashSettingsAnchor,
  parseHashSettingsSection,
  rememberSettingsAnchor,
  takeSettingsAnchor,
  getSettingsHash,
  getMapFocusHash,
  getLocateHash,
  getConversationHash,
  resolveChannelFromHashToken,
  resolveContactFromHashToken,
  updateUrlHash,
} from '../utils/urlHash';
import type { Channel, Contact } from '../types';
import { PUBLIC_CHANNEL_KEY } from '../utils/publicChannel';

describe('parseHashConversation', () => {
  let originalHash: string;

  beforeEach(() => {
    originalHash = window.location.hash;
  });

  afterEach(() => {
    window.location.hash = originalHash;
  });

  it('returns null for empty hash', () => {
    window.location.hash = '';

    const result = parseHashConversation();

    expect(result).toBeNull();
  });

  it('does not treat #cracker as a conversation', () => {
    window.location.hash = '#cracker';

    expect(parseHashConversation()).toBeNull();
  });

  it('parses #discovered as discovered type', () => {
    window.location.hash = '#discovered';

    expect(parseHashConversation()).toEqual({ type: 'discovered', name: 'discovered' });
  });

  it('parses #test as the radio test', () => {
    window.location.hash = '#test';

    expect(parseHashConversation()).toEqual({ type: 'test', name: 'test' });
  });

  it('parses #raw as raw type', () => {
    window.location.hash = '#raw';

    const result = parseHashConversation();

    expect(result).toEqual({ type: 'raw', name: 'raw' });
  });

  it('parses #feed as feed type', () => {
    window.location.hash = '#feed';

    expect(parseHashConversation()).toEqual({ type: 'feed', name: 'feed' });
  });

  it('parses #control as the feed with the Control preset', () => {
    window.location.hash = '#control';

    const result = parseHashConversation();

    expect(result).toEqual({ type: 'feed', name: 'feed', feedPreset: 'control' });
  });

  it('parses #map as map type', () => {
    window.location.hash = '#map';

    const result = parseHashConversation();

    expect(result).toEqual({ type: 'map', name: 'map' });
  });

  it('parses #live as live type', () => {
    window.location.hash = '#live';

    const result = parseHashConversation();

    expect(result).toEqual({ type: 'live', name: 'live' });
  });

  it('parses #trace as trace type', () => {
    window.location.hash = '#trace';

    const result = parseHashConversation();

    expect(result).toEqual({ type: 'trace', name: 'trace' });
  });

  it('parses #locate as locate type', () => {
    window.location.hash = '#locate';

    const result = parseHashConversation();

    expect(result).toEqual({ type: 'locate', name: 'locate' });
  });

  it('parses #locate/{key} with locate key', () => {
    window.location.hash = '#locate/abcd1234';

    const result = parseHashConversation();

    expect(result).toEqual({ type: 'locate', name: 'locate', locateKey: 'abcd1234' });
  });

  it('parses #map/focus/PUBKEY with focus key', () => {
    window.location.hash = '#map/focus/ABCD1234';

    const result = parseHashConversation();

    expect(result).toEqual({ type: 'map', name: 'map', mapFocusKey: 'ABCD1234' });
  });

  it('parses #map/focus/ with empty focus as plain map', () => {
    window.location.hash = '#map/focus/';

    const result = parseHashConversation();

    expect(result).toEqual({ type: 'map', name: 'map' });
  });

  it('decodes URL-encoded map focus key', () => {
    window.location.hash = '#map/focus/AB%20CD';

    const result = parseHashConversation();

    expect(result).toEqual({ type: 'map', name: 'map', mapFocusKey: 'AB CD' });
  });

  it('parses channel hash', () => {
    window.location.hash = '#channel/ABCDEF0123456789ABCDEF0123456789';

    const result = parseHashConversation();

    expect(result).toEqual({ type: 'channel', name: 'ABCDEF0123456789ABCDEF0123456789' });
  });

  it('parses contact hash', () => {
    window.location.hash =
      '#contact/abc123def4567890abc123def4567890abc123def4567890abc123def4567890';

    const result = parseHashConversation();

    expect(result).toEqual({
      type: 'contact',
      name: 'abc123def4567890abc123def4567890abc123def4567890abc123def4567890',
    });
  });

  it('parses id plus readable label and preserves id token', () => {
    window.location.hash = '#channel/ABCDEF0123456789ABCDEF0123456789/Public%20Room';

    const result = parseHashConversation();

    expect(result).toEqual({
      type: 'channel',
      name: 'ABCDEF0123456789ABCDEF0123456789',
      label: 'Public Room',
    });
  });

  it('decodes URL-encoded names', () => {
    window.location.hash = '#contact/John%20Doe';

    const result = parseHashConversation();

    expect(result).toEqual({ type: 'contact', name: 'John Doe' });
  });

  it('returns null for invalid type', () => {
    window.location.hash = '#invalid/Test';

    const result = parseHashConversation();

    expect(result).toBeNull();
  });

  it('returns null for hash without slash', () => {
    window.location.hash = '#channelPublic';

    const result = parseHashConversation();

    expect(result).toBeNull();
  });

  it('returns null for hash with empty name', () => {
    window.location.hash = '#channel/';

    const result = parseHashConversation();

    expect(result).toBeNull();
  });

  it('handles channel names with special characters', () => {
    window.location.hash = '#channel/Test%20Channel%21';

    const result = parseHashConversation();

    expect(result).toEqual({ type: 'channel', name: 'Test Channel!' });
  });
});

describe('settings URL hashes', () => {
  let originalHash: string;

  beforeEach(() => {
    originalHash = window.location.hash;
  });

  afterEach(() => {
    window.location.hash = originalHash;
  });

  it('parses a valid settings section hash', () => {
    window.location.hash = '#settings/database';

    expect(parseHashSettingsSection()).toBe('database');
  });

  it('returns null for an invalid settings section hash', () => {
    window.location.hash = '#settings/not-a-section';

    expect(parseHashSettingsSection()).toBeNull();
  });

  it('builds a stable settings hash', () => {
    expect(getSettingsHash('local')).toBe('#settings/local');
  });

  it('parses the Meshloom Stats community settings hash', () => {
    window.location.hash = '#settings/community';

    expect(parseHashSettingsSection()).toBe('community');
    expect(getSettingsHash('community')).toBe('#settings/community');
  });

  it('parses the notifications settings hash', () => {
    window.location.hash = '#settings/notifications';

    expect(parseHashSettingsSection()).toBe('notifications');
    expect(getSettingsHash('notifications')).toBe('#settings/notifications');
  });

  it('parses the radio proxy settings hash', () => {
    window.location.hash = '#settings/proxy';

    expect(parseHashSettingsSection()).toBe('proxy');
    expect(getSettingsHash('proxy')).toBe('#settings/proxy');
  });

  it('parses the updates settings hash', () => {
    window.location.hash = '#settings/updates';

    expect(parseHashSettingsSection()).toBe('updates');
    expect(getSettingsHash('updates')).toBe('#settings/updates');
  });

  it('parses the alerts settings hash', () => {
    window.location.hash = '#settings/alerts';

    expect(parseHashSettingsSection()).toBe('alerts');
    expect(getSettingsHash('alerts')).toBe('#settings/alerts');
  });

  it('parses the backup deep link: the database section and its anchor', () => {
    window.location.hash = '#settings/database/backup';

    expect(parseHashSettingsSection()).toBe('database');
    expect(parseHashSettingsAnchor()).toBe('backup');
  });

  it('parses the link to the users of Users & Access', () => {
    window.location.hash = '#settings/access/users';

    expect(parseHashSettingsSection()).toBe('access');
    expect(parseHashSettingsAnchor()).toBe('users');
  });

  it('ignores an unknown anchor but keeps the section', () => {
    window.location.hash = '#settings/database/elsewhere';

    expect(parseHashSettingsSection()).toBe('database');
    expect(parseHashSettingsAnchor()).toBeNull();
    window.location.hash = '#settings/radio/backup';
    expect(parseHashSettingsAnchor()).toBeNull();
  });

  it('remembers the anchor for its section, once', () => {
    window.location.hash = '#settings/database/backup';
    rememberSettingsAnchor();
    window.location.hash = '#settings/database';

    expect(takeSettingsAnchor('radio')).toBeNull();
    expect(takeSettingsAnchor('database')).toBe('backup');
    expect(takeSettingsAnchor('database')).toBeNull();
  });

  it('never clears a pending anchor on a hash without one', () => {
    window.location.hash = '#settings/database/backup';
    rememberSettingsAnchor();
    window.location.hash = '#settings/database';
    rememberSettingsAnchor();

    expect(takeSettingsAnchor('database')).toBe('backup');
  });
});

describe('resolveChannelFromHashToken', () => {
  const channels: Channel[] = [
    {
      key: PUBLIC_CHANNEL_KEY,
      name: 'Public',
      is_hashtag: false,
      on_radio: true,
      last_read_at: null,
      favorite: false,
      muted: false,
    },
    {
      key: '11111111111111111111111111111111',
      name: '#mesh',
      is_hashtag: true,
      on_radio: false,
      last_read_at: null,
      favorite: false,
      muted: false,
    },
    {
      key: '22222222222222222222222222222222',
      name: 'Public',
      is_hashtag: false,
      on_radio: false,
      last_read_at: null,
      favorite: false,
      muted: false,
    },
  ];

  it('prefers stable key lookup (case-insensitive)', () => {
    const result = resolveChannelFromHashToken(PUBLIC_CHANNEL_KEY.toLowerCase(), channels);
    expect(result?.key).toBe(PUBLIC_CHANNEL_KEY);
  });

  it('resolves legacy Public hashes to the canonical Public key', () => {
    const result = resolveChannelFromHashToken('Public', channels);
    expect(result?.key).toBe(PUBLIC_CHANNEL_KEY);
  });

  it('supports legacy hashtag hash without leading #', () => {
    const result = resolveChannelFromHashToken('mesh', channels);
    expect(result?.key).toBe('11111111111111111111111111111111');
  });
});

describe('resolveContactFromHashToken', () => {
  const contacts: Contact[] = [
    {
      public_key: 'abc123def4567890abc123def4567890abc123def4567890abc123def4567890',
      name: 'Alice',
      type: 1,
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
    },
    {
      public_key: 'def456abc1237890def456abc1237890def456abc1237890def456abc1237890',
      name: 'Alice',
      type: 1,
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
    },
    {
      public_key: 'eeeeee111111222222333333444444555555666666777777888888999999aaaa',
      name: null,
      type: 1,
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
    },
  ];

  it('prefers stable public-key lookup (case-insensitive)', () => {
    const result = resolveContactFromHashToken(
      'ABC123DEF4567890ABC123DEF4567890ABC123DEF4567890ABC123DEF4567890',
      contacts
    );
    expect(result?.public_key).toBe(
      'abc123def4567890abc123def4567890abc123def4567890abc123def4567890'
    );
  });

  it('supports legacy display-name hash lookup', () => {
    const result = resolveContactFromHashToken('Alice', contacts);
    expect(result?.public_key).toBe(
      'abc123def4567890abc123def4567890abc123def4567890abc123def4567890'
    );
  });

  it('supports legacy unnamed-contact prefix hash lookup', () => {
    const result = resolveContactFromHashToken('eeeeee111111', contacts);
    expect(result?.public_key).toBe(
      'eeeeee111111222222333333444444555555666666777777888888999999aaaa'
    );
  });
});

describe('getLocateHash', () => {
  it('returns bare locate hash without a query', () => {
    expect(getLocateHash()).toBe('#locate');
  });

  it('encodes the locate query', () => {
    expect(getLocateHash('ab cd')).toBe('#locate/ab%20cd');
  });
});

describe('getConversationHash', () => {
  it('encodes live conversations', () => {
    expect(getConversationHash(makeFeedConversation('Feed'))).toBe('#feed');
    expect(getConversationHash(makeFeedConversation('Control', 'control'))).toBe('#control');
    expect(getConversationHash({ type: 'live', id: 'live', name: 'Live' })).toBe('#live');
  });

  it('does not rewrite #control into #feed', () => {
    window.location.hash = '#control';
    const replace = vi.spyOn(window.history, 'replaceState');
    updateUrlHash(makeFeedConversation('Feed', 'control'));
    expect(replace).not.toHaveBeenCalled();
    replace.mockRestore();
  });

  it('encodes discovered conversations', () => {
    expect(
      getConversationHash({ type: 'discovered', id: 'discovered', name: 'Discovered channels' })
    ).toBe('#discovered');
  });

  it('encodes the radio test', () => {
    expect(getConversationHash({ type: 'test', id: 'test', name: 'Radio test' })).toBe('#test');
  });

  it('encodes locate conversations', () => {
    expect(getConversationHash({ type: 'locate', id: 'locate', name: 'RF Locate' })).toBe(
      '#locate'
    );
    expect(
      getConversationHash({
        type: 'locate',
        id: 'locate',
        name: 'RF Locate',
        locateKey: 'abcd',
      })
    ).toBe('#locate/abcd');
  });

  it('encodes map focus so a later hash sync cannot wipe #map/focus/x', () => {
    const focused = {
      type: 'map' as const,
      id: 'map',
      name: 'map',
      mapFocusKey: 'AbCd1234',
    };
    expect(getConversationHash({ type: 'map', id: 'map', name: 'map' })).toBe('#map');
    expect(getConversationHash(focused)).toBe('#map/focus/AbCd1234');

    window.location.hash = '#raw';
    updateUrlHash(focused);
    expect(window.location.hash).toBe('#map/focus/AbCd1234');
    updateUrlHash(focused);
    expect(window.location.hash).toBe('#map/focus/AbCd1234');
  });
});

describe('getMapFocusHash', () => {
  it('generates hash with focus key', () => {
    const result = getMapFocusHash('ABCD1234');

    expect(result).toBe('#map/focus/ABCD1234');
  });

  it('encodes special characters in key', () => {
    const result = getMapFocusHash('AB CD/12');

    expect(result).toBe('#map/focus/AB%20CD%2F12');
  });
});

describe('feed filters in the hash', () => {
  it('parses #control?display=1 as the Control preset with display', () => {
    expect(parseHashConversation('control?display=1')).toEqual({
      type: 'feed',
      name: 'feed',
      feedPreset: 'control',
      feedQuery: 'display=1',
    });
  });

  it('round-trips #feed?... and ignores unknown keys and malformed values', () => {
    const hash = 'feed?src=messages,control&types=chan&dir=in,out&muted=1&pending=0';
    const parsed = parseHashConversation(hash)!;
    expect(
      getConversationHash(makeFeedConversation('Feed', parsed.feedPreset, parsed.feedQuery))
    ).toBe(`#${hash}`);
    expect(parseHashConversation('feed?bogus=1&muted=maybe')).toEqual({
      type: 'feed',
      name: 'feed',
    });
  });
});
