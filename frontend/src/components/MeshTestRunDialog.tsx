import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import { Button } from './ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from './ui/dialog';
import { Input } from './ui/input';
import { Label } from './ui/label';
import { cn } from '../lib/utils';
import type { MeshTestScope, MeshTestScopeMode } from '../types';
import { preselectedFloodScope } from '../utils/meshTest';

/**
 * How the test flood is scoped: a known region, any region name, or no region.
 *
 * Known regions come first and are the default: a scope no repeater forwards makes
 * a flood nobody hears, and finding that out from an empty result ten minutes later
 * is the wrong way round. Typing a name is a deliberate second choice. The server
 * checks the scope again, and the choice applies to this one test.
 */

const SCOPE_MODES: { mode: MeshTestScopeMode; label: string; help: string }[] = [
  { mode: 'known', label: 'meshTest.scopeModeKnown', help: 'meshTest.scopeHelpKnown' },
  { mode: 'custom', label: 'meshTest.scopeModeCustom', help: 'meshTest.scopeHelpCustom' },
  { mode: 'unscoped', label: 'meshTest.scopeModeUnscoped', help: 'meshTest.scopeHelpUnscoped' },
];

interface MeshTestRunDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  knownRegions: string[];
  /** The node's global flood scope, preselected when it is one of the known regions. */
  floodScope?: string;
  sending: boolean;
  onRun: (scope: MeshTestScope) => void;
  onOpenRadioSettings?: () => void;
}

function ScopeOption({
  label,
  checked,
  onSelect,
}: {
  label: string;
  checked: boolean;
  onSelect: () => void;
}) {
  return (
    <button
      type="button"
      role="radio"
      aria-checked={checked}
      onClick={onSelect}
      className={cn(
        'flex w-full items-center gap-2 rounded-md border px-3 py-2 text-left text-sm transition-colors',
        'focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-ring',
        checked ? 'border-primary bg-primary/10 font-medium' : 'border-border hover:bg-accent/40'
      )}
    >
      <span
        className={cn(
          'h-2.5 w-2.5 shrink-0 rounded-full',
          checked ? 'bg-primary' : 'bg-muted-foreground/40'
        )}
        aria-hidden="true"
      />
      <span className="truncate">{label}</span>
    </button>
  );
}

export function MeshTestRunDialog({
  open,
  onOpenChange,
  knownRegions,
  floodScope,
  sending,
  onRun,
  onOpenRadioSettings,
}: MeshTestRunDialogProps) {
  const { t } = useTranslation();
  const [mode, setMode] = useState<MeshTestScopeMode>('known');
  const [region, setRegion] = useState('');
  const [customRegion, setCustomRegion] = useState('');

  // Preselect the region on open, and again when its inputs change while open
  // (adjust state during render). The closed sentinel seeds it on a first open render.
  // The mode and the typed name start over on open only.
  const [prevSeed, setPrevSeed] = useState<{
    open: boolean;
    floodScope?: string;
    knownRegions: string[];
  }>({ open: false, floodScope, knownRegions });
  if (
    open !== prevSeed.open ||
    floodScope !== prevSeed.floodScope ||
    knownRegions !== prevSeed.knownRegions
  ) {
    setPrevSeed({ open, floodScope, knownRegions });
    if (open) {
      setRegion(preselectedFloodScope(floodScope, knownRegions));
      if (!prevSeed.open) {
        setMode('known');
        setCustomRegion('');
      }
    }
  }

  const noKnownRegion = mode === 'known' && knownRegions.length === 0;
  const chosenRegion = { known: region, custom: customRegion.trim(), unscoped: '' }[mode];
  const canRun = !sending && (mode === 'unscoped' || chosenRegion !== '');
  const run = () => onRun({ mode, region: chosenRegion });

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-[480px]">
        <DialogHeader>
          <DialogTitle>{t('meshTest.dialogTitle')}</DialogTitle>
          <DialogDescription>{t('meshTest.dialogDescription')}</DialogDescription>
        </DialogHeader>

        <div className="space-y-4">
          <div className="space-y-2">
            <div
              role="radiogroup"
              aria-label={t('meshTest.scope')}
              className="grid gap-1 sm:grid-cols-3"
            >
              {SCOPE_MODES.map((option) => (
                <ScopeOption
                  key={option.mode}
                  label={t(option.label)}
                  checked={mode === option.mode}
                  onSelect={() => setMode(option.mode)}
                />
              ))}
            </div>
            <p className="text-[0.8125rem] text-muted-foreground">
              {t(
                noKnownRegion
                  ? 'meshTest.noRegions'
                  : SCOPE_MODES.find((option) => option.mode === mode)!.help
              )}
            </p>
          </div>

          {mode === 'known' && !noKnownRegion && (
            <div className="space-y-2">
              <Label>{t('meshTest.region')}</Label>
              <div
                role="radiogroup"
                aria-label={t('meshTest.region')}
                className="max-h-64 space-y-1 overflow-y-auto"
              >
                {knownRegions.map((candidate) => (
                  <ScopeOption
                    key={candidate}
                    label={candidate}
                    checked={region === candidate}
                    onSelect={() => setRegion(candidate)}
                  />
                ))}
              </div>
            </div>
          )}

          {mode === 'custom' && (
            <div className="space-y-2">
              <Label htmlFor="mesh-test-region-input">{t('meshTest.region')}</Label>
              <Input
                id="mesh-test-region-input"
                value={customRegion}
                onChange={(event) => setCustomRegion(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === 'Enter' && canRun) run();
                }}
                placeholder={t('channelInfo.regionPlaceholder')}
                autoCapitalize="none"
                autoCorrect="off"
                spellCheck={false}
              />
            </div>
          )}
        </div>

        <DialogFooter className="gap-2">
          {noKnownRegion ? (
            <Button
              type="button"
              onClick={() => {
                onOpenChange(false);
                onOpenRadioSettings?.();
              }}
            >
              {t('meshTest.openRadioSettings')}
            </Button>
          ) : (
            <Button type="button" disabled={!canRun} onClick={run}>
              {sending ? t('meshTest.sending') : t('meshTest.confirmRun')}
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
