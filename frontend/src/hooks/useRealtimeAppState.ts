import {
  useCallback,
  useMemo,
  useRef,
  type Dispatch,
  type MutableRefObject,
  type SetStateAction,
} from 'react';
import { api } from '../api';
import type { UseWebSocketOptions } from '../useWebSocket';
import { toast } from '../components/ui/sonner';
import i18n from '../i18n';
import { isRadioKeyCode, radioKeyDocsAction } from '../utils/radioKeyError';
import { RADIO_REBOOTING_TOAST_ID } from '../types';
import { getStateKey } from '../utils/conversationState';
import { mergeContactIntoList } from '../utils/contactMerge';
import { getContactDisplayName } from '../utils/pubkey';
import { clearRawPackets, MAX_RAW_PACKETS, recordRawPacket } from '../stores/rawPacketStore';
import {
  applyFeedAck,
  recordFeedControlPacket,
  recordFeedMessage,
  removeFeedMessage,
  renameFeedConversation,
} from '../stores/feedStore';
import { reconcileFeed } from '../components/feed/feedHistory';
import {
  forgetContact,
  noteChannelFrame,
  noteContactFrame,
  noteNotificationEvent,
  noteRadioHealth,
} from '../utils/feedEvents';
import { applyLiveStatus, recordCommunityPacket } from '../stores/livePacketStore';
import { noteCommunityLiveOptedOut, refreshCommunityStatus } from '../stores/communityStore';
import { refreshRadioWifiAfterReconnect, setRadioWifiState } from '../stores/radioWifiStore';
import { applyCommunityPacketObserverTick } from './useVisibleObserverReach';
import { emitStatusDotPulse } from '../utils/statusDotPulse';
import { noteLiveOutgoingChannelMessage } from '../utils/resendWindow';
import type {
  Channel,
  Contact,
  Conversation,
  HealthStatus,
  Message,
  CommunityLiveStatus,
  CommunityPacket,
  MessagePath,
  RadioWifiState,
  RawPacket,
} from '../types';
import type { ConversationReadPayload } from '../wsEvents';
import { isMessageBlocked } from '../utils/messageBlocking';

interface UseRealtimeAppStateArgs {
  prevHealthRef: MutableRefObject<HealthStatus | null>;
  setHealth: Dispatch<SetStateAction<HealthStatus | null>>;
  fetchConfig: () => void | Promise<void>;
  reconcileOnReconnect: () => void;
  refreshUnreads: () => Promise<void>;
  setChannels: Dispatch<SetStateAction<Channel[]>>;
  fetchAllContacts: () => Promise<Contact[]>;
  setContacts: Dispatch<SetStateAction<Contact[]>>;
  blockedKeysRef: MutableRefObject<string[]>;
  blockedNamesRef: MutableRefObject<string[]>;
  channelsRef: MutableRefObject<Channel[]>;
  /** The contact list as the client holds it, or null until its first load (feed event rows). */
  contactsRef: MutableRefObject<Contact[] | null>;
  activeConversationRef: MutableRefObject<Conversation | null>;
  observeMessage: (msg: Message) => { added: boolean; activeConversation: boolean };
  recordMessageEvent: (args: {
    msg: Message;
    activeConversation: boolean;
    isNewMessage: boolean;
    hasMention?: boolean;
  }) => void;
  renameConversationState: (oldStateKey: string, newStateKey: string) => void;
  removeConversationState: (stateKey: string) => void;
  noteConversationRead: (read: ConversationReadPayload) => void;
  checkMention: (text: string) => boolean;
  pendingDeleteFallbackRef: MutableRefObject<boolean>;
  setActiveConversation: (conv: Conversation | null) => void;
  renameConversationMessages: (oldId: string, newId: string) => void;
  removeConversationMessages: (conversationId: string) => void;
  receiveMessageAck: (
    messageId: number,
    ackCount: number,
    paths?: MessagePath[],
    packetId?: number | null,
    extras?: { packet_hash?: string | null; observer_reach_eligible?: boolean | null }
  ) => void;
  removeMessage: (messageId: number) => void;
  /** Buffer cap override. Defaults to the store's own cap; tests use it to force eviction. */
  maxRawPackets?: number;
}

/** Keys changed by WebSocket deltas while a reconnect REST snapshot is in flight. */
interface SnapshotTracker {
  contacts: Set<string>;
  channels: Set<string>;
}

/** Keep the snapshot's (server) order. Keys a newer WS delta touched take the live value
 *  (or are dropped when the delta deleted them); touched keys the snapshot does not know
 *  about yet (created by a delta) are appended. */
function mergeSnapshot<T>(
  snapshot: T[],
  live: T[],
  touched: Set<string>,
  keyOf: (item: T) => string
): T[] {
  if (touched.size === 0) return snapshot;
  const liveByKey = new Map(live.map((item) => [keyOf(item), item]));
  const seen = new Set<string>();
  const merged: T[] = [];
  for (const item of snapshot) {
    const key = keyOf(item);
    seen.add(key);
    if (!touched.has(key)) {
      merged.push(item);
      continue;
    }
    const current = liveByKey.get(key);
    if (current) merged.push(current);
  }
  for (const key of touched) {
    const current = liveByKey.get(key);
    if (current && !seen.has(key)) merged.push(current);
  }
  return merged;
}

export function useRealtimeAppState({
  prevHealthRef,
  setHealth,
  fetchConfig,
  reconcileOnReconnect,
  refreshUnreads,
  setChannels,
  fetchAllContacts,
  setContacts,
  blockedKeysRef,
  blockedNamesRef,
  channelsRef,
  contactsRef,
  activeConversationRef,
  observeMessage,
  recordMessageEvent,
  renameConversationState,
  removeConversationState,
  noteConversationRead,
  checkMention,
  pendingDeleteFallbackRef,
  setActiveConversation,
  renameConversationMessages,
  removeConversationMessages,
  receiveMessageAck,
  removeMessage,
  maxRawPackets = MAX_RAW_PACKETS,
}: UseRealtimeAppStateArgs): UseWebSocketOptions {
  // Reconnect recovery: bumped per reconnect so only the newest snapshot is applied, and
  // each in-flight snapshot records which keys WS deltas touched meanwhile so a slower
  // REST response cannot overwrite them with older data.
  const reconnectGenerationRef = useRef(0);
  const activeSnapshotsRef = useRef<Set<SnapshotTracker>>(new Set());
  const noteDelta = useCallback((kind: keyof SnapshotTracker, ...keys: string[]) => {
    for (const tracker of activeSnapshotsRef.current) {
      for (const key of keys) tracker[kind].add(key);
    }
  }, []);

  const mergeChannelIntoList = useCallback(
    (updated: Channel) => {
      setChannels((prev) => {
        const existingIndex = prev.findIndex((channel) => channel.key === updated.key);
        if (existingIndex === -1) {
          return [...prev, updated].sort((a, b) => a.name.localeCompare(b.name));
        }
        const next = [...prev];
        next[existingIndex] = updated;
        return next;
      });
    },
    [setChannels]
  );

  return useMemo(
    () => ({
      onHealth: (data: HealthStatus) => {
        const prev = prevHealthRef.current;
        prevHealthRef.current = data;
        setHealth(data);
        // Store-side bookkeeping, no React state: a flag check until the feed is first opened.
        noteRadioHealth(data);
        const nextRadioState =
          data.radio_state ??
          (data.radio_initializing
            ? 'initializing'
            : data.radio_connected
              ? 'connected'
              : 'disconnected');
        const initializationCompleted =
          prev !== null &&
          prev.radio_connected &&
          prev.radio_initializing &&
          data.radio_connected &&
          !data.radio_initializing;

        if (prev !== null && prev.radio_connected !== data.radio_connected) {
          if (data.radio_connected) {
            toast.success(i18n.t('toast.radioConnected'), {
              description: data.connection_info
                ? i18n.t('toast.radioConnectedVia', { info: data.connection_info })
                : undefined,
            });
            fetchConfig();
          } else {
            if (nextRadioState === 'paused') {
              toast.success(i18n.t('toast.radioPaused'));
            } else if (nextRadioState === 'rebooting') {
              // Meshloom rebooted the radio itself (clock fix, Wi-Fi change, daily reboot): not a
              // failure. Same id as the identity modal's toast, so the two never stack.
              toast.info(
                i18n.t(
                  data.reboot_reason === 'wifi_config'
                    ? 'toast.radioRebootingWifiConfig'
                    : data.reboot_reason === 'scheduled'
                      ? 'toast.radioRebootingScheduled'
                      : 'toast.radioRebooting'
                ),
                {
                  id: RADIO_REBOOTING_TOAST_ID,
                  description: i18n.t('toast.radioRebootingDetail'),
                }
              );
            } else if (
              nextRadioState !== 'identity_mismatch' &&
              nextRadioState !== 'identity_unbound_legacy'
            ) {
              toast.error(i18n.t('toast.radioDisconnected'), {
                description: i18n.t('toast.radioDisconnectedDetail'),
              });
            }
          }
        }

        if (initializationCompleted) {
          fetchConfig();
        }
      },
      onError: (error: {
        message: string;
        details?: string;
        code?: string;
        params?: Record<string, unknown>;
      }) => {
        const key = error.code ? `errors.${error.code}` : '';
        const translated = key ? i18n.t(key, error.params) : error.message;
        // `errors.<code>Detail`, when defined, replaces the backend's English details.
        const detailKey = key ? `${key}Detail` : '';
        const translatedDetail = detailKey ? i18n.t(detailKey, error.params) : '';
        const title = key && translated !== key ? translated : error.message;
        // A feature that needs the radio key says why it is missing, in `params`.
        const radioKeyCode = error.params?.radio_key_code;
        if (typeof radioKeyCode === 'string' && isRadioKeyCode(radioKeyCode)) {
          toast.error(title, {
            description: i18n.t(`errors.${radioKeyCode}`),
            ...radioKeyDocsAction(i18n.t, i18n.language),
          });
          return;
        }
        toast.error(title, {
          description:
            detailKey && translatedDetail !== detailKey ? translatedDetail : error.details,
        });
      },
      onSuccess: (success: {
        message: string;
        details?: string;
        code?: string;
        params?: Record<string, unknown>;
      }) => {
        // A decryption pass inserts old messages under new ids, a frame each: fetch what a
        // lagging client may have missed (no-op until the feed is first opened).
        if (
          success.code === 'historical_decrypt_complete' ||
          success.code === 'historical_decrypt_complete_rooms'
        ) {
          void reconcileFeed();
        }
        const key = success.code ? `errors.${success.code}` : '';
        const translated = key ? i18n.t(key, success.params) : success.message;
        toast.success(key && translated !== key ? translated : success.message, {
          description: success.details,
        });
      },
      onReconnect: () => {
        clearRawPackets();
        reconcileOnReconnect();
        void reconcileFeed();
        refreshUnreads();
        // A Community change made while the socket was down sent us nothing.
        void refreshCommunityStatus();
        // Same for the radio's Wi-Fi state.
        refreshRadioWifiAfterReconnect();
        const generation = ++reconnectGenerationRef.current;
        const tracker: SnapshotTracker = { contacts: new Set(), channels: new Set() };
        activeSnapshotsRef.current.add(tracker);
        const isLatest = () => generation === reconnectGenerationRef.current;
        const channelsDone = api
          .getChannels()
          .then((data) => {
            if (!isLatest()) return;
            const touched = tracker.channels;
            setChannels(
              touched.size === 0 ? data : (prev) => mergeSnapshot(data, prev, touched, (c) => c.key)
            );
          })
          .catch(console.error);
        const contactsDone = fetchAllContacts()
          .then((data) => {
            if (!isLatest()) return;
            const touched = tracker.contacts;
            setContacts(
              touched.size === 0
                ? data
                : (prev) => mergeSnapshot(data, prev, touched, (c) => c.public_key)
            );
          })
          .catch(console.error);
        void Promise.all([channelsDone, contactsDone]).finally(() => {
          activeSnapshotsRef.current.delete(tracker);
        });
      },
      onMessage: (msg: Message) => {
        noteLiveOutgoingChannelMessage(msg);
        if (isMessageBlocked(msg, blockedKeysRef.current, blockedNamesRef.current)) {
          return;
        }

        // Store call only (no React state): a no-op until the feed is first opened.
        recordFeedMessage(msg);

        const isMutedChannel =
          msg.type === 'CHAN' &&
          !!msg.conversation_key &&
          channelsRef.current.some((c) => c.key === msg.conversation_key && c.muted);

        const { added: isNewMessage, activeConversation: isForActiveConversation } =
          observeMessage(msg);

        if (!isMutedChannel) {
          recordMessageEvent({
            msg,
            activeConversation: isForActiveConversation,
            isNewMessage,
            hasMention: checkMention(msg.text),
          });
        }
      },
      onContact: (contact: Contact) => {
        // A `contact` frame is a snapshot, not an event: the feed reports only a key the client
        // never held, and nothing while the list is unloaded or a reconnect resync is in flight.
        const held = contactsRef.current;
        noteContactFrame(contact, {
          previous: held?.find((c) => c.public_key === contact.public_key),
          resyncing: held === null || activeSnapshotsRef.current.size > 0,
        });
        noteDelta('contacts', contact.public_key);
        setContacts((prev) => mergeContactIntoList(prev, contact));
      },
      onContactResolved: (previousPublicKey: string, contact: Contact) => {
        noteDelta('contacts', previousPublicKey, contact.public_key);
        setContacts((prev) =>
          mergeContactIntoList(
            prev.filter((candidate) => candidate.public_key !== previousPublicKey),
            contact
          )
        );
        renameConversationMessages(previousPublicKey, contact.public_key);
        renameFeedConversation(previousPublicKey, contact.public_key);
        renameConversationState(
          getStateKey('contact', previousPublicKey),
          getStateKey('contact', contact.public_key)
        );

        const active = activeConversationRef.current;
        if (active?.type === 'contact' && active.id === previousPublicKey) {
          setActiveConversation({
            type: 'contact',
            id: contact.public_key,
            name: getContactDisplayName(contact.name, contact.public_key, contact.last_advert),
          });
        }
      },
      onChannel: (channel: Channel) => {
        noteDelta('channels', channel.key);
        const existed = channelsRef.current.some((item) => item.key === channel.key);
        noteChannelFrame(channel, existed);
        mergeChannelIntoList(channel);
        if (!existed && channel.membership === 'pending') {
          toast(i18n.t('discovered.toast', { name: channel.name }), {
            action: {
              label: i18n.t('discovered.toastAction'),
              onClick: () =>
                setActiveConversation({
                  type: 'channel',
                  id: channel.key,
                  name: channel.name,
                }),
            },
          });
        }
      },
      // The Feed's event rows from the server's catalogue events (no React state).
      onNotificationEvent: noteNotificationEvent,
      onContactDeleted: (publicKey: string) => {
        forgetContact(publicKey);
        noteDelta('contacts', publicKey);
        setContacts((prev) => prev.filter((c) => c.public_key !== publicKey));
        removeConversationMessages(publicKey);
        removeConversationState(getStateKey('contact', publicKey));
        const active = activeConversationRef.current;
        if (active?.type === 'contact' && active.id === publicKey) {
          pendingDeleteFallbackRef.current = true;
          setActiveConversation(null);
        }
      },
      onChannelDeleted: (key: string) => {
        noteDelta('channels', key);
        setChannels((prev) => prev.filter((c) => c.key !== key));
        removeConversationMessages(key);
        removeConversationState(getStateKey('channel', key));
        const active = activeConversationRef.current;
        if (active?.type === 'channel' && active.id === key) {
          pendingDeleteFallbackRef.current = true;
          setActiveConversation(null);
        }
      },
      onRawPacket: (packet: RawPacket) => {
        emitStatusDotPulse(packet.payload_type);
        recordRawPacket(packet, maxRawPackets);
        // The feed keeps its own control rows: `onReconnect` clears the raw buffer, not these.
        recordFeedControlPacket(packet);
      },
      onCommunityPacket: (packet: CommunityPacket) => {
        recordCommunityPacket(packet);
        applyCommunityPacketObserverTick(packet);
      },
      onCommunityLive: (status: CommunityLiveStatus) => {
        applyLiveStatus(status);
        // The relay reports the Community switch too: follow a change made elsewhere.
        noteCommunityLiveOptedOut(status.opted_out);
      },
      onMessageAcked: (
        messageId: number,
        ackCount: number,
        paths?: MessagePath[],
        packetId?: number | null,
        extras?: { packet_hash?: string | null; observer_reach_eligible?: boolean | null }
      ) => {
        receiveMessageAck(messageId, ackCount, paths, packetId, extras);
        applyFeedAck(messageId, ackCount, paths, packetId, extras);
      },
      onMessageDeleted: (messageId: number) => {
        removeMessage(messageId);
        removeFeedMessage(messageId);
      },
      onConversationRead: noteConversationRead,
      onRadioWifi: (state: RadioWifiState) => {
        setRadioWifiState(state);
      },
    }),
    [
      activeConversationRef,
      blockedKeysRef,
      blockedNamesRef,
      channelsRef,
      contactsRef,
      checkMention,
      fetchAllContacts,
      fetchConfig,
      removeConversationState,
      renameConversationState,
      renameConversationMessages,
      maxRawPackets,
      mergeChannelIntoList,
      noteConversationRead,
      noteDelta,
      pendingDeleteFallbackRef,
      prevHealthRef,
      recordMessageEvent,
      receiveMessageAck,
      removeMessage,
      observeMessage,
      refreshUnreads,
      reconcileOnReconnect,
      removeConversationMessages,
      setActiveConversation,
      setChannels,
      setContacts,
      setHealth,
    ]
  );
}
