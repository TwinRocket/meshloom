import { useCapabilities } from '../auth/SessionProvider';
import { useState, useCallback, useEffect, useLayoutEffect, useRef } from 'react';
import { api } from '../api';
import {
  getLastMessageTimes,
  setLastMessageTime,
  renameConversationTimeKey,
  getStateKey,
  type ConversationTimes,
} from '../utils/conversationState';
import type { Channel, Contact, Conversation, Message, UnreadCounts } from '../types';
import type { ConversationReadPayload } from '../wsEvents';
import { takePrefetchOrFetch } from '../prefetch';

const PREVIEW_MAX_LEN = 120;

/** Read marks moved elsewhere within this delay share one refresh of the counts. */
const READ_REFRESH_DELAY_MS = 300;

/** How many snapshots are asked for before one is applied although the badges moved meanwhile. */
const MAX_SNAPSHOTS = 5;

type UnreadTrackedConversation = Conversation & { type: 'channel' | 'contact' };

function isUnreadTrackedConversation(
  conversation: Conversation | null
): conversation is UnreadTrackedConversation {
  return conversation?.type === 'channel' || conversation?.type === 'contact';
}

interface UseUnreadCountsResult {
  unreadCounts: Record<string, number>;
  /** Tracks which conversations have unread messages that mention the user */
  mentions: Record<string, boolean>;
  lastMessageTimes: ConversationTimes;
  /** stateKey -> last message text (truncated), for the sidebar excerpt line. */
  lastMessagePreviews: Record<string, string>;
  /** stateKey -> whether the newest message was sent by this radio. */
  lastMessageOutgoing: Record<string, boolean>;
  unreadLastReadAts: Record<string, number | null>;
  /** stateKey -> id of the oldest unread message, for placing the unread divider. */
  firstUnreadIds: Record<string, number | null>;
  recordMessageEvent: (args: {
    msg: Message;
    activeConversation: boolean;
    isNewMessage: boolean;
    hasMention?: boolean;
  }) => void;
  renameConversationState: (oldStateKey: string, newStateKey: string) => void;
  removeConversationState: (stateKey: string) => void;
  /** A read mark moved, here or on another device (`conversation_read`). */
  noteConversationRead: (read: ConversationReadPayload) => void;
  markAllRead: () => void;
  refreshUnreads: () => Promise<void>;
}

export function useUnreadCounts(
  channels: Channel[],
  contacts: Contact[],
  activeConversation: Conversation | null
): UseUnreadCountsResult {
  // Marking read needs `read_private` (the kiosk reads without leaving a read mark).
  const { canReadPrivate } = useCapabilities();
  const [unreadCounts, setUnreadCounts] = useState<Record<string, number>>({});
  const [mentions, setMentions] = useState<Record<string, boolean>>({});
  const [lastMessageTimes, setLastMessageTimes] = useState<ConversationTimes>(getLastMessageTimes);
  const [lastMessagePreviews, setLastMessagePreviews] = useState<Record<string, string>>({});
  const [lastMessageOutgoing, setLastMessageOutgoing] = useState<Record<string, boolean>>({});
  const [unreadLastReadAts, setUnreadLastReadAts] = useState<Record<string, number | null>>({});
  const [firstUnreadIds, setFirstUnreadIds] = useState<Record<string, number | null>>({});

  // Track active conversation via ref so applyUnreads can filter without
  // destabilizing the callback chain (avoids re-creating fetchUnreads on
  // every conversation switch).
  const activeConvRef = useRef(activeConversation);
  // Layout effect, not render: refs must not be written during render, and this
  // runs before any passive effect that reads it.
  const unreadCountsRef = useRef(unreadCounts);
  useLayoutEffect(() => {
    activeConvRef.current = activeConversation;
    unreadCountsRef.current = unreadCounts;
  });

  // Apply unreads data to state, filtering out the active conversation
  // (the user is already viewing it, so its count should stay at 0).
  const applyUnreads = useCallback((data: UnreadCounts) => {
    const ac = activeConvRef.current;
    const activeKey = isUnreadTrackedConversation(ac) ? getStateKey(ac.type, ac.id) : null;

    if (activeKey) {
      const counts = { ...data.counts };
      const mentionsData = { ...data.mentions };
      delete counts[activeKey];
      delete mentionsData[activeKey];
      setUnreadCounts(counts);
      setMentions(mentionsData);
    } else {
      setUnreadCounts(data.counts);
      setMentions(data.mentions);
    }

    setUnreadLastReadAts(data.last_read_ats);
    setFirstUnreadIds(data.first_unread_ids ?? {});

    if (Object.keys(data.last_message_times).length > 0) {
      for (const [key, ts] of Object.entries(data.last_message_times)) {
        setLastMessageTime(key, ts);
      }
      setLastMessageTimes(getLastMessageTimes());
    }

    const previews = data.last_message_previews ?? {};
    if (Object.keys(previews).length > 0) {
      setLastMessagePreviews((prev) => ({ ...prev, ...previews }));
    }
    const outgoing = data.last_message_outgoing ?? {};
    if (Object.keys(outgoing).length > 0) {
      setLastMessageOutgoing((prev) => ({ ...prev, ...outgoing }));
    }
  }, []);

  // Counts what changes the badges outside a snapshot: a message received live, a badge cleared
  // here, a read mark announced. A snapshot asked for before one of them is stale.
  const localChangesRef = useRef(0);
  // The badge of the conversation being opened is cleared during render (below); refs are not
  // written there.
  useLayoutEffect(() => {
    localChangesRef.current += 1;
  }, [activeConversation]);

  /** A snapshot no local change made stale: it is asked for again until nothing moved meanwhile. */
  const getSettledUnreads = useCallback(
    async (first: () => Promise<UnreadCounts> = api.getUnreads): Promise<UnreadCounts> => {
      for (let asked = 1; ; asked += 1) {
        const seen = localChangesRef.current;
        const data = await (asked === 1 ? first() : api.getUnreads());
        if (seen === localChangesRef.current || asked === MAX_SNAPSHOTS) return data;
      }
    },
    []
  );

  // Fetch unreads from the server-side endpoint.
  // Also re-marks the active conversation as read so the server's last_read_at
  // stays current (otherwise subsequent fetches would re-report the same unreads).
  const fetchUnreads = useCallback(async () => {
    try {
      applyUnreads(await getSettledUnreads());
    } catch (err) {
      console.error('Failed to fetch unreads:', err);
    }
    const ac = activeConvRef.current;
    if (!canReadPrivate) return;
    if (ac?.type === 'channel') {
      api.markChannelRead(ac.id).catch(() => {});
    } else if (ac?.type === 'contact') {
      api.markContactRead(ac.id).catch(() => {});
    }
  }, [applyUnreads, canReadPrivate, getSettledUnreads]);

  // On mount, consume the prefetched promise (started in index.html before
  // React loaded) or fall back to a fresh fetch.
  // Re-fetch when channel/contact count changes mid-session (new sync, cracker
  // channel created, etc.). Skip only the very first run of this effect; after
  // that, any count change should trigger a refresh, even if the other
  // collection is still empty.
  const channelsLen = channels.length;
  const contactsLen = contacts.length;
  const hasObservedCountsRef = useRef(false);
  useEffect(() => {
    getSettledUnreads(() => takePrefetchOrFetch('unreads', api.getUnreads))
      .then(applyUnreads)
      .catch((err) => {
        console.error('Failed to fetch unreads:', err);
      });
  }, [applyUnreads, getSettledUnreads]);
  useEffect(() => {
    if (!hasObservedCountsRef.current) {
      hasObservedCountsRef.current = true;
      return;
    }
    fetchUnreads();
  }, [channelsLen, contactsLen, fetchUnreads]);

  // Clear the local unread state of the conversation the user opens. Done during
  // render when the active conversation changes (React "adjust state on prop
  // change" pattern) so the badge never flashes, instead of a synchronous
  // setState in the effect below.
  const [prevActiveConversation, setPrevActiveConversation] = useState(activeConversation);
  if (activeConversation !== prevActiveConversation) {
    setPrevActiveConversation(activeConversation);
    if (isUnreadTrackedConversation(activeConversation)) {
      const key = getStateKey(activeConversation.type, activeConversation.id);
      setUnreadCounts((prev) => {
        if (prev[key]) {
          const next = { ...prev };
          delete next[key];
          return next;
        }
        return prev;
      });
      setMentions((prev) => {
        if (prev[key]) {
          const next = { ...prev };
          delete next[key];
          return next;
        }
        return prev;
      });
    }
  }

  // Mark conversation as read on the server when the user views it, to persist
  // read state across devices (fire-and-forget, errors logged but not blocking).
  useEffect(() => {
    if (!canReadPrivate) return;
    if (activeConversation?.type === 'channel') {
      api.markChannelRead(activeConversation.id).catch((err) => {
        console.error('Failed to mark channel as read on server:', err);
      });
    } else if (activeConversation?.type === 'contact') {
      api.markContactRead(activeConversation.id).catch((err) => {
        console.error('Failed to mark contact as read on server:', err);
      });
    }
  }, [activeConversation, canReadPrivate]);

  // Read marks announced by the server, refreshed together after a short delay.
  const pendingReadsRef = useRef<ConversationReadPayload[]>([]);
  const readTimerRef = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);

  // The counts come from the server: the mark may cover only a part of the unread messages. Only
  // a conversation that still shows a badge needs it, so marking from this tab costs nothing. Never
  // `fetchUnreads` here: it marks the open conversation read, which would announce it again.
  const refreshAfterReads = useCallback(async () => {
    readTimerRef.current = undefined;
    const reads = pendingReadsRef.current;
    pendingReadsRef.current = [];
    const stale = Object.entries(unreadCountsRef.current).some(
      ([stateKey, count]) =>
        count > 0 &&
        reads.some((read) => {
          const type = read.conversation_type === 'CHAN' ? 'channel' : 'contact';
          return read.conversation_key === null
            ? stateKey.startsWith(getStateKey(type, ''))
            : stateKey === getStateKey(type, read.conversation_key);
        })
    );
    if (!stale) return;
    try {
      applyUnreads(await getSettledUnreads());
    } catch (err) {
      console.error('Failed to refresh unreads:', err);
    }
  }, [applyUnreads, getSettledUnreads]);

  const noteConversationRead = useCallback(
    (read: ConversationReadPayload) => {
      localChangesRef.current += 1;
      pendingReadsRef.current.push(read);
      readTimerRef.current ??= setTimeout(() => void refreshAfterReads(), READ_REFRESH_DELAY_MS);
    },
    [refreshAfterReads]
  );
  useEffect(
    () => () => {
      clearTimeout(readTimerRef.current);
      readTimerRef.current = undefined;
    },
    []
  );

  const incrementUnread = useCallback(
    (stateKey: string, messageId: number, hasMention?: boolean) => {
      localChangesRef.current += 1;
      setUnreadCounts((prev) => ({
        ...prev,
        [stateKey]: (prev[stateKey] || 0) + 1,
      }));
      // Counts move live over the socket, but first_unread_ids only arrives with a
      // full /unreads fetch. Without seeding it here, a conversation that goes from
      // read to unread while the app is open has a count but no boundary, and the
      // divider silently never renders. Only the transition matters: once a
      // boundary exists, later messages are not the *first* unread.
      setFirstUnreadIds((prev) =>
        prev[stateKey] != null ? prev : { ...prev, [stateKey]: messageId }
      );
      if (hasMention) {
        setMentions((prev) => ({
          ...prev,
          [stateKey]: true,
        }));
      }
    },
    []
  );

  const recordMessageEvent = useCallback(
    ({
      msg,
      activeConversation: isActiveConversation,
      isNewMessage,
      hasMention,
    }: {
      msg: Message;
      activeConversation: boolean;
      isNewMessage: boolean;
      hasMention?: boolean;
    }) => {
      let stateKey: string | null = null;
      if (msg.type === 'CHAN' && msg.conversation_key) {
        stateKey = getStateKey('channel', msg.conversation_key);
      } else if (msg.type === 'PRIV' && msg.conversation_key) {
        stateKey = getStateKey('contact', msg.conversation_key);
      }

      if (!stateKey) {
        return;
      }

      const timestamp = msg.received_at || Math.floor(Date.now() / 1000);
      const updated = setLastMessageTime(stateKey, timestamp);
      setLastMessageTimes(updated);
      setLastMessagePreviews((prev) => ({
        ...prev,
        [stateKey]: (msg.text ?? '').slice(0, PREVIEW_MAX_LEN),
      }));
      setLastMessageOutgoing((prev) => ({
        ...prev,
        [stateKey]: Boolean(msg.outgoing),
      }));

      if (!isActiveConversation && !msg.outgoing && isNewMessage) {
        incrementUnread(stateKey, msg.id, hasMention);
      }
    },
    [incrementUnread]
  );

  const renameConversationState = useCallback((oldStateKey: string, newStateKey: string) => {
    if (oldStateKey === newStateKey) return;
    localChangesRef.current += 1;

    setUnreadCounts((prev) => {
      if (!(oldStateKey in prev)) return prev;
      const next = { ...prev };
      next[newStateKey] = (next[newStateKey] || 0) + next[oldStateKey];
      delete next[oldStateKey];
      return next;
    });

    setMentions((prev) => {
      if (!(oldStateKey in prev)) return prev;
      const next = { ...prev };
      next[newStateKey] = next[newStateKey] || next[oldStateKey];
      delete next[oldStateKey];
      return next;
    });

    setFirstUnreadIds((prev) => {
      if (!(oldStateKey in prev)) return prev;
      const next = { ...prev };
      next[newStateKey] = next[newStateKey] ?? next[oldStateKey];
      delete next[oldStateKey];
      return next;
    });

    setLastMessagePreviews((prev) => {
      if (!(oldStateKey in prev)) return prev;
      const next = { ...prev };
      next[newStateKey] = next[newStateKey] ?? next[oldStateKey];
      delete next[oldStateKey];
      return next;
    });
    setLastMessageOutgoing((prev) => {
      if (!(oldStateKey in prev)) return prev;
      const next = { ...prev };
      next[newStateKey] = next[newStateKey] ?? next[oldStateKey];
      delete next[oldStateKey];
      return next;
    });

    setLastMessageTimes(renameConversationTimeKey(oldStateKey, newStateKey));
  }, []);

  const removeConversationState = useCallback((stateKey: string) => {
    localChangesRef.current += 1;
    setUnreadCounts((prev) => {
      if (!(stateKey in prev)) return prev;
      const next = { ...prev };
      delete next[stateKey];
      return next;
    });
    setMentions((prev) => {
      if (!(stateKey in prev)) return prev;
      const next = { ...prev };
      delete next[stateKey];
      return next;
    });
    setFirstUnreadIds((prev) => {
      if (!(stateKey in prev)) return prev;
      const next = { ...prev };
      delete next[stateKey];
      return next;
    });
    setUnreadLastReadAts((prev) => {
      if (!(stateKey in prev)) return prev;
      const next = { ...prev };
      delete next[stateKey];
      return next;
    });
    setLastMessagePreviews((prev) => {
      if (!(stateKey in prev)) return prev;
      const next = { ...prev };
      delete next[stateKey];
      return next;
    });
    setLastMessageOutgoing((prev) => {
      if (!(stateKey in prev)) return prev;
      const next = { ...prev };
      delete next[stateKey];
      return next;
    });
  }, []);

  // Mark all conversations as read
  // Calls single bulk API endpoint to persist read state
  const markAllRead = useCallback(() => {
    // Update local state immediately
    localChangesRef.current += 1;
    setUnreadCounts({});
    setMentions({});
    setUnreadLastReadAts({});
    setFirstUnreadIds({});

    // Persist to server with single bulk request
    api.markAllRead().catch((err) => {
      console.error('Failed to mark all as read on server:', err);
    });
  }, []);

  return {
    unreadCounts,
    mentions,
    lastMessageTimes,
    lastMessagePreviews,
    lastMessageOutgoing,
    unreadLastReadAts,
    firstUnreadIds,
    recordMessageEvent,
    renameConversationState,
    removeConversationState,
    noteConversationRead,
    markAllRead,
    refreshUnreads: fetchUnreads,
  };
}
