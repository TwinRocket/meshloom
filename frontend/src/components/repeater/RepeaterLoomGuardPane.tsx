import type {
  LoomGuardSettingUpdateResponse,
  LoomGuardSettingsResponse,
  LoomGuardStatsRequest,
  LoomGuardStatsResponse,
  PaneState,
} from '../../types';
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
  showSettings,
  disabled,
  onLoadStats,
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
  showSettings: boolean;
  disabled?: boolean;
  onLoadStats: (request: LoomGuardStatsRequest) => void;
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
          disabled={disabled}
          onLoad={onLoadStats}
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
