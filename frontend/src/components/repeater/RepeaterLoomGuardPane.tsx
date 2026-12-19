import type {
  LoomGuardSettingUpdateResponse,
  LoomGuardSettingsResponse,
  LoomGuardStatsRequest,
  LoomGuardStatsResponse,
  PaneState,
} from '../../types';
import type { HourChoice, UptimeReading } from '../../utils/loomguardHours';
import { LoomGuardSettingsPane } from './RepeaterLoomGuardSettingsPane';
import { LoomGuardStatsPane } from './RepeaterLoomGuardStatsPane';

/** The LoomGuard block: statistics for any session, settings for an admin one. */
export function LoomGuardBlock({
  stats,
  statsState,
  settings,
  settingsState,
  isAdmin,
  firmwareVersion,
  uptime,
  hour = null,
  showSettings,
  disabled,
  onLoadStats,
  onSelectHour,
  onRefreshSettings,
  onSaveSetting,
}: {
  stats: LoomGuardStatsResponse | null;
  statsState: PaneState;
  settings: LoomGuardSettingsResponse | null;
  settingsState: PaneState;
  /** Confirmed login role is admin; `null` when no role is known. */
  isAdmin: boolean | null;
  firmwareVersion?: string | null;
  uptime?: UptimeReading | null;
  hour?: HourChoice | null;
  showSettings: boolean;
  disabled?: boolean;
  onLoadStats: (request: LoomGuardStatsRequest) => void;
  onSelectHour: (hour: HourChoice) => void;
  onRefreshSettings: () => void;
  onSaveSetting: (key: string, value: string) => Promise<LoomGuardSettingUpdateResponse>;
}) {
  return (
    <section data-testid="loomguard-block" className="repeater-dashboard-grid">
      <div className="flex flex-col gap-4">
        <LoomGuardStatsPane
          data={stats}
          state={statsState}
          isAdmin={isAdmin}
          firmwareVersion={firmwareVersion}
          uptime={uptime}
          hour={hour}
          disabled={disabled}
          onLoad={onLoadStats}
          onSelectHour={onSelectHour}
        />
      </div>
      {showSettings && (
        <div className="flex flex-col gap-4">
          <LoomGuardSettingsPane
            data={settings}
            state={settingsState}
            disabled={disabled}
            onRefresh={onRefreshSettings}
            onSave={onSaveSetting}
          />
        </div>
      )}
    </section>
  );
}
