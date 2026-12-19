/**
 * LoomGuard is a MeshCore repeater firmware: its version string carries `-lg.`
 * (for example `v1.19.0-lg.1`). The repeater dashboard shows its block only then.
 */
export function isLoomGuardFirmware(version: string | null | undefined): boolean {
  return typeof version === 'string' && version.includes('-lg.');
}

/** The LoomGuard lot number of a version (`v1.19.0-lg.3-rc.1` gives 3), or null. */
export function loomGuardLot(version: string | null | undefined): number | null {
  const match = typeof version === 'string' ? /-lg\.(\d+)/.exec(version) : null;
  return match ? Number(match[1]) : null;
}

/** The lot and the pre-release number (null for a final version), or null. */
function parseBuild(version: string | null | undefined): { lot: number; rc: number | null } | null {
  const match = typeof version === 'string' ? /-lg\.(\d+)(?:-rc\.(\d+))?/.exec(version) : null;
  return match ? { lot: Number(match[1]), rc: match[2] == null ? null : Number(match[2]) } : null;
}

/** Up to `-lg.3-rc.3` the repeater measured the copies and the repeaters around it. */
export function measuresOtherRepeaters(version: string | null | undefined): boolean {
  const build = parseBuild(version);
  if (!build) return true;
  return build.lot < 3 || (build.lot === 3 && build.rc != null && build.rc <= 3);
}

/**
 * Up to `-lg.3-rc.2` the limiter also refused management packets (logins, requests,
 * responses, paths), counted together with direct messages.
 */
export function refusesManagement(version: string | null | undefined): boolean {
  const build = parseBuild(version);
  if (!build) return false;
  return build.lot < 3 || (build.lot === 3 && build.rc != null && build.rc <= 2);
}

/**
 * The limiter mode `lg_modes` names. The decoder labels bits 0-1 = 2 `soft`, the
 * reference decoder knowing no version; from `-lg.3` that value means `on` (0 is `off`).
 * The final `-lg.3` never sends 1 (`observe`, retired); the pre-release `-lg.3-rc.1`
 * may, so the label stays harmless.
 */
export function limiterModeLabel(mode: unknown, version: string | null | undefined): unknown {
  const lot = loomGuardLot(version);
  return mode === 'soft' && lot != null && lot >= 3 ? 'on' : mode;
}

/** `lg_modes` bit 9, from `-lg.3-rc.5`: `flood.limit.dm off`, direct messages are never refused. */
export function directMessagesExempt(modes: number | null): boolean {
  return modes != null && (modes & 0x0200) !== 0;
}

/** The firmware version the dashboard knows, from owner info or radio settings. */
export function detectedFirmwareVersion(data: {
  ownerInfo: { firmware_version: string | null } | null;
  radioSettings: { firmware_version: string | null } | null;
}): string | null {
  return data.ownerInfo?.firmware_version ?? data.radioSettings?.firmware_version ?? null;
}
