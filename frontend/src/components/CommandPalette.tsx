import { useCapabilities } from '../auth/SessionProvider';
import { visibleSettingsSections } from '../auth/capabilities';
import { toolAllowed } from './navDestinations';
import { useCallback, useEffect, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  Crosshair,
  Hash,
  Map,
  MessageSquare,
  Network,
  Newspaper,
  Radio,
  RadioTower,
  Route,
  ScrollText,
  Search,
  Star,
  User,
  Waypoints,
} from 'lucide-react';

import { makeFeedConversation } from './feed/feedConversation';
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from './ui/command';
import { Dialog, DialogContent, DialogDescription, DialogTitle } from './ui/dialog';
import { getContactDisplayName } from '../utils/pubkey';
import { adoptedChannels } from '../utils/channelMembership';
import {
  SETTINGS_SECTION_LABELS,
  SETTINGS_SECTION_ORDER,
  SETTINGS_SECTION_ICONS,
  type SettingsSection,
} from './settings/settingsConstants';
import { hasRememberedServerPassword } from '../hooks/useRememberedServerPassword';
import type { Channel, Contact, Conversation } from '../types';
import { CONTACT_TYPE_REPEATER, CONTACT_TYPE_ROOM } from '../types';

const MAX_PER_GROUP = 8;

interface CommandPaletteProps {
  contacts: Contact[];
  channels: Channel[];
  onSelectConversation: (conv: Conversation) => void;
  onOpenSettings: (section: SettingsSection) => void;
  onRepeaterAutoLogin: (publicKey: string, displayName: string) => void;
  /** Community off: the tools that need its directory are not offered here either. */
  directoryEnabled?: boolean;
}

interface Searchable {
  searchText: string;
  keyText?: string;
}

interface SearchableContact extends Searchable {
  contact: Contact;
  displayName: string;
}

interface SearchableChannel extends Searchable {
  channel: Channel;
}

interface ToolItem extends Searchable {
  id: string;
  name: string;
  icon: React.ComponentType<{ className?: string }>;
  type:
    | 'raw'
    | 'feed'
    | 'control'
    | 'map'
    | 'live'
    | 'visualizer'
    | 'search'
    | 'trace'
    | 'locate'
    | 'discovered'
    | 'test';
}

interface SettingItem extends Searchable {
  section: SettingsSection;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
}

const TOOL_DEFS: Omit<ToolItem, 'name' | 'searchText'>[] = [
  { id: 'raw', icon: Radio, type: 'raw' },
  { id: 'feed', icon: Newspaper, type: 'feed' },
  { id: 'control', icon: ScrollText, type: 'control' },
  { id: 'map', icon: Map, type: 'map' },
  { id: 'live', icon: Radio, type: 'live' },
  { id: 'visualizer', icon: Network, type: 'visualizer' },
  { id: 'search', icon: Search, type: 'search' },
  { id: 'trace', icon: Route, type: 'trace' },
  { id: 'locate', icon: Crosshair, type: 'locate' },
  { id: 'discovered', icon: Hash, type: 'discovered' },
  { id: 'test', icon: RadioTower, type: 'test' },
];

/** Entries the palette drops when Community is off, since the page is not there. */
const DIRECTORY_ONLY_TOOLS: readonly string[] = ['test'];

const TOOL_NAME_KEYS: Record<string, string> = {
  raw: 'commandPalette.rawPacketFeed',
  feed: 'sidebar.feed',
  control: 'commandPalette.controlPreset',
  map: 'commandPalette.mapView',
  live: 'commandPalette.liveRain',
  visualizer: 'commandPalette.networkVisualizer',
  search: 'commandPalette.messageSearch',
  trace: 'commandPalette.routeTrace',
  locate: 'locate.title',
  discovered: 'sidebar.discoveredChannels',
  test: 'sidebar.meshTest',
};

const TOOL_SEARCH_EXTRA: Record<string, string> = {
  feed: 'feed fil activity activite timeline messages',
  control: 'control controle journal feed fil preset prereglage',
  locate: 'rf locate zone community',
  test: 'test radio flood reach portee',
};

function fuzzyMatch(text: string, query: string): boolean {
  let qi = 0;
  for (let ti = 0; ti < text.length && qi < query.length; ti++) {
    if (text[ti] === query[qi]) qi++;
  }
  return qi === query.length;
}

function filterList<T extends Searchable>(items: T[], query: string): T[] {
  if (!query) return items.slice(0, MAX_PER_GROUP);
  const results: T[] = [];
  for (const item of items) {
    const nameMatch = fuzzyMatch(item.searchText, query);
    const keyMatch = item.keyText ? item.keyText.startsWith(query) : false;
    if (nameMatch || keyMatch) {
      results.push(item);
      if (results.length >= MAX_PER_GROUP) break;
    }
  }
  return results;
}

export function CommandPalette({
  contacts,
  channels,
  onSelectConversation,
  onOpenSettings,
  onRepeaterAutoLogin,
  directoryEnabled = false,
}: CommandPaletteProps) {
  const { t, i18n } = useTranslation();
  const capabilities = useCapabilities();
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');

  const toolItems = useMemo<ToolItem[]>(
    () =>
      TOOL_DEFS.filter(
        (tool) =>
          (directoryEnabled || !DIRECTORY_ONLY_TOOLS.includes(tool.id)) &&
          toolAllowed(tool.id, capabilities)
      ).map((tool) => {
        const nameKey = TOOL_NAME_KEYS[tool.id];
        const name = t(nameKey);
        const extra = TOOL_SEARCH_EXTRA[tool.id] ?? '';
        return {
          ...tool,
          name,
          searchText:
            `${name} ${i18n.t(nameKey, { lng: 'en' })} ${i18n.t(nameKey, { lng: 'fr' })} ${extra}`.toLowerCase(),
        };
      }),
    [t, i18n, directoryEnabled, capabilities]
  );

  const settingItems = useMemo<SettingItem[]>(
    () =>
      visibleSettingsSections(capabilities, SETTINGS_SECTION_ORDER).map((section) => {
        const labelKey = SETTINGS_SECTION_LABELS[section];
        const label = t(labelKey);
        return {
          section,
          label,
          icon: SETTINGS_SECTION_ICONS[section],
          searchText:
            `settings ${label} ${i18n.t(labelKey, { lng: 'en' })} ${i18n.t(labelKey, { lng: 'fr' })}`.toLowerCase(),
        };
      }),
    [t, i18n, capabilities]
  );

  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === 'k' && (e.metaKey || e.ctrlKey)) {
        e.preventDefault();
        setOpen((prev) => !prev);
      }
    }
    document.addEventListener('keydown', onKeyDown);
    return () => document.removeEventListener('keydown', onKeyDown);
  }, []);

  const select = useCallback((action: () => void) => {
    setOpen(false);
    action();
  }, []);

  const {
    favContacts,
    favRepeaters,
    regularContacts,
    repeaters,
    rooms,
    favChannels,
    regularChannels,
  } = useMemo(() => {
    const fc: SearchableContact[] = [];
    const fr: SearchableContact[] = [];
    const rc: SearchableContact[] = [];
    const rp: SearchableContact[] = [];
    const rm: SearchableContact[] = [];
    for (const c of capabilities.canReadPrivate ? contacts : []) {
      const displayName = getContactDisplayName(c.name, c.public_key, c.last_advert);
      const entry: SearchableContact = {
        contact: c,
        displayName,
        searchText: displayName.toLowerCase(),
        keyText: c.public_key.toLowerCase(),
      };
      if (c.type === CONTACT_TYPE_REPEATER) {
        (c.favorite ? fr : rp).push(entry);
      } else if (c.type === CONTACT_TYPE_ROOM) {
        rm.push(entry);
      } else {
        (c.favorite ? fc : rc).push(entry);
      }
    }
    const fch: SearchableChannel[] = [];
    const rch: SearchableChannel[] = [];
    for (const ch of adoptedChannels(channels)) {
      const entry: SearchableChannel = {
        channel: ch,
        searchText: ch.name.toLowerCase(),
        keyText: ch.key.toLowerCase(),
      };
      (ch.favorite ? fch : rch).push(entry);
    }
    return {
      favContacts: fc,
      favRepeaters: fr,
      regularContacts: rc,
      repeaters: rp,
      rooms: rm,
      favChannels: fch,
      regularChannels: rch,
    };
  }, [contacts, channels, capabilities.canReadPrivate]);

  const lq = query.toLowerCase();
  const fTools = filterList(toolItems, lq);
  const fSettings = filterList(settingItems, lq);
  const fFavContacts = filterList(favContacts, lq);
  const fFavRepeaters = filterList(favRepeaters, lq);
  const fFavChannels = filterList(favChannels, lq);
  const fContacts = filterList(regularContacts, lq);
  const fRepeaters = filterList(repeaters, lq);
  const fRooms = filterList(rooms, lq);
  const fChannels = filterList(regularChannels, lq);

  const totalResults =
    fTools.length +
    fSettings.length +
    fFavContacts.length +
    fFavRepeaters.length +
    fFavChannels.length +
    fContacts.length +
    fRepeaters.length +
    fRooms.length +
    fChannels.length;

  return (
    <Dialog
      open={open}
      onOpenChange={(nextOpen) => {
        setOpen(nextOpen);
        if (!nextOpen) setQuery('');
      }}
    >
      <DialogContent className="overflow-hidden p-0 shadow-lg" hideCloseButton>
        <DialogTitle className="sr-only">{t('commandPalette.title')}</DialogTitle>
        <DialogDescription className="sr-only">{t('commandPalette.description')}</DialogDescription>
        <Command shouldFilter={false}>
          <CommandInput
            placeholder={t('commandPalette.placeholder')}
            value={query}
            onValueChange={setQuery}
          />
          <CommandList>
            {totalResults === 0 && <CommandEmpty>{t('commandPalette.empty')}</CommandEmpty>}

            {fTools.length > 0 && (
              <CommandGroup heading={t('commandPalette.tools')}>
                {fTools.map((tool) => (
                  <CommandItem
                    key={tool.id}
                    onSelect={() =>
                      select(() =>
                        onSelectConversation(
                          tool.type === 'feed' || tool.type === 'control'
                            ? makeFeedConversation(
                                tool.name,
                                tool.type === 'control' ? 'control' : undefined
                              )
                            : { type: tool.type, id: tool.id, name: tool.name }
                        )
                      )
                    }
                  >
                    <tool.icon className="text-muted-foreground" />
                    <span>{tool.name}</span>
                  </CommandItem>
                ))}
              </CommandGroup>
            )}

            {fSettings.length > 0 && (
              <CommandGroup heading={t('commandPalette.settings')}>
                {fSettings.map((item) => (
                  <CommandItem
                    key={item.section}
                    onSelect={() => select(() => onOpenSettings(item.section))}
                  >
                    <item.icon className="text-muted-foreground" />
                    <span>{item.label}</span>
                  </CommandItem>
                ))}
              </CommandGroup>
            )}

            {fFavContacts.length > 0 && (
              <ContactGroup
                heading={t('commandPalette.favoriteContacts')}
                items={fFavContacts}
                icon={User}
                onSelect={select}
                onSelectConversation={onSelectConversation}
                showStar
              />
            )}

            {fFavRepeaters.length > 0 && (
              <RepeaterGroup
                heading={t('commandPalette.favoriteRepeaters')}
                items={fFavRepeaters}
                onSelect={select}
                onSelectConversation={onSelectConversation}
                onRepeaterAutoLogin={onRepeaterAutoLogin}
                showStar
              />
            )}

            {fFavChannels.length > 0 && (
              <CommandGroup heading={t('commandPalette.favoriteChannels')}>
                {fFavChannels.map(({ channel: ch }) => (
                  <CommandItem
                    key={ch.key}
                    onSelect={() =>
                      select(() =>
                        onSelectConversation({ type: 'channel', id: ch.key, name: ch.name })
                      )
                    }
                  >
                    <Hash className="text-muted-foreground" />
                    <span>{ch.name}</span>
                    <Star className="ml-auto h-3 w-3 text-favorite" />
                  </CommandItem>
                ))}
              </CommandGroup>
            )}

            {fContacts.length > 0 && (
              <ContactGroup
                heading={t('commandPalette.contacts')}
                items={fContacts}
                icon={User}
                onSelect={select}
                onSelectConversation={onSelectConversation}
              />
            )}

            {fRepeaters.length > 0 && (
              <RepeaterGroup
                heading={t('commandPalette.repeaters')}
                items={fRepeaters}
                onSelect={select}
                onSelectConversation={onSelectConversation}
                onRepeaterAutoLogin={onRepeaterAutoLogin}
              />
            )}

            {fRooms.length > 0 && (
              <ContactGroup
                heading={t('commandPalette.rooms')}
                items={fRooms}
                icon={MessageSquare}
                onSelect={select}
                onSelectConversation={onSelectConversation}
              />
            )}

            {fChannels.length > 0 && (
              <CommandGroup heading={t('commandPalette.channels')}>
                {fChannels.map(({ channel: ch }) => (
                  <CommandItem
                    key={ch.key}
                    onSelect={() =>
                      select(() =>
                        onSelectConversation({ type: 'channel', id: ch.key, name: ch.name })
                      )
                    }
                  >
                    <Hash className="text-muted-foreground" />
                    <span>{ch.name}</span>
                  </CommandItem>
                ))}
              </CommandGroup>
            )}
          </CommandList>
        </Command>
      </DialogContent>
    </Dialog>
  );
}

function ContactGroup({
  heading,
  items,
  icon: Icon,
  showStar,
  onSelect,
  onSelectConversation,
}: {
  heading: string;
  items: SearchableContact[];
  icon: React.ComponentType<{ className?: string }>;
  showStar?: boolean;
  onSelect: (action: () => void) => void;
  onSelectConversation: (conv: Conversation) => void;
}) {
  return (
    <CommandGroup heading={heading}>
      {items.map(({ contact: c, displayName }) => (
        <CommandItem
          key={c.public_key}
          onSelect={() =>
            onSelect(() =>
              onSelectConversation({ type: 'contact', id: c.public_key, name: displayName })
            )
          }
        >
          <Icon className="text-muted-foreground" />
          <span>{displayName}</span>
          {showStar && <Star className="ml-auto h-3 w-3 text-favorite" />}
        </CommandItem>
      ))}
    </CommandGroup>
  );
}

function RepeaterGroup({
  heading,
  items,
  showStar,
  onSelect,
  onSelectConversation,
  onRepeaterAutoLogin,
}: {
  heading: string;
  items: SearchableContact[];
  showStar?: boolean;
  onSelect: (action: () => void) => void;
  onSelectConversation: (conv: Conversation) => void;
  onRepeaterAutoLogin: (publicKey: string, displayName: string) => void;
}) {
  const { t } = useTranslation();
  return (
    <CommandGroup heading={heading}>
      {items.flatMap(({ contact: c, displayName }) => [
        <CommandItem
          key={c.public_key}
          onSelect={() =>
            onSelect(() =>
              onSelectConversation({ type: 'contact', id: c.public_key, name: displayName })
            )
          }
        >
          <Waypoints className="text-muted-foreground" />
          <span>{displayName}</span>
          {showStar && <Star className="ml-auto h-3 w-3 text-favorite" />}
        </CommandItem>,
        <CommandItem
          key={`${c.public_key}-acl`}
          onSelect={() => onSelect(() => onRepeaterAutoLogin(c.public_key, displayName))}
        >
          <Waypoints className="text-muted-foreground" />
          <span>
            {displayName}{' '}
            <span className="text-muted-foreground">
              {/* Says what the dashboard will do: the saved password when there is
                  one, else a guest / ACL login, whose role the dashboard then shows. */}
              {hasRememberedServerPassword('repeater', c.public_key)
                ? t('commandPalette.loginLoadAll')
                : t('commandPalette.guestLoginLoadAll')}
            </span>
          </span>
        </CommandItem>,
      ])}
    </CommandGroup>
  );
}
