import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { MeshTestRunDialog } from '../components/MeshTestRunDialog';
import i18n from '../i18n';

const regions = ['be', 'fr', 'nl-gr'];

function renderDialog(props: Partial<Parameters<typeof MeshTestRunDialog>[0]> = {}) {
  const base = {
    open: true,
    onOpenChange: vi.fn(),
    knownRegions: regions,
    floodScope: '#fr',
    sending: false,
    onRun: vi.fn(),
  };
  const view = render(<MeshTestRunDialog {...base} {...props} />);
  const rerender = (next: Partial<Parameters<typeof MeshTestRunDialog>[0]>) =>
    view.rerender(<MeshTestRunDialog {...base} {...props} {...next} />);
  return { ...base, ...props, rerender };
}

function checkedRegion(): string | null {
  const checked = within(screen.getByRole('radiogroup', { name: i18n.t('meshTest.region') }))
    .getAllByRole('radio')
    .find((radio) => radio.getAttribute('aria-checked') === 'true');
  return checked?.textContent ?? null;
}

describe('MeshTestRunDialog region preselect', () => {
  it('preselects the configured flood scope when it is a known region', () => {
    renderDialog();
    expect(checkedRegion()).toBe('fr');
  });

  it('falls back to the first known region when the flood scope is unknown', () => {
    renderDialog({ floodScope: '#de' });
    expect(checkedRegion()).toBe('be');
  });

  it('keeps the user pick across parent re-renders with the same inputs', () => {
    const { rerender, onRun } = renderDialog();
    fireEvent.click(screen.getByRole('radio', { name: 'nl-gr' }));
    rerender({ sending: false });
    expect(checkedRegion()).toBe('nl-gr');

    fireEvent.click(screen.getByRole('button', { name: i18n.t('meshTest.confirmRun') }));
    expect(onRun).toHaveBeenCalledWith({ mode: 'known', region: 'nl-gr' });
  });

  it('preselects again on reopen, dropping the previous pick', () => {
    const { rerender } = renderDialog({ open: false });
    rerender({ open: true });
    expect(checkedRegion()).toBe('fr');

    fireEvent.click(screen.getByRole('radio', { name: 'be' }));
    rerender({ open: false });
    rerender({ open: true });
    expect(checkedRegion()).toBe('fr');
  });
});

describe('MeshTestRunDialog scope mode', () => {
  const pickMode = (key: string) =>
    fireEvent.click(screen.getByRole('radio', { name: i18n.t(key) }));
  const runButton = () => screen.getByRole('button', { name: i18n.t('meshTest.confirmRun') });

  it('starts on the known regions', () => {
    const { onRun } = renderDialog();
    expect(screen.getByRole('radio', { name: i18n.t('meshTest.scopeModeKnown') })).toHaveAttribute(
      'aria-checked',
      'true'
    );
    fireEvent.click(runButton());
    expect(onRun).toHaveBeenCalledWith({ mode: 'known', region: 'fr' });
  });

  it('runs with a typed region, once there is one', () => {
    const { onRun } = renderDialog();
    pickMode('meshTest.scopeModeCustom');
    expect(runButton()).toBeDisabled();

    const input = screen.getByLabelText(i18n.t('meshTest.region'));
    fireEvent.change(input, { target: { value: '   ' } });
    expect(runButton()).toBeDisabled();
    fireEvent.change(input, { target: { value: ' Secret-Zone ' } });
    fireEvent.click(runButton());
    expect(onRun).toHaveBeenCalledWith({ mode: 'custom', region: 'Secret-Zone' });
  });

  it('runs unscoped without asking for a region', () => {
    const { onRun } = renderDialog();
    pickMode('meshTest.scopeModeUnscoped');
    expect(
      screen.queryByRole('radiogroup', { name: i18n.t('meshTest.region') })
    ).not.toBeInTheDocument();
    fireEvent.click(runButton());
    expect(onRun).toHaveBeenCalledWith({ mode: 'unscoped', region: '' });
  });

  it('offers the other scopes when no region is saved', () => {
    const { onRun } = renderDialog({ knownRegions: [] });
    expect(screen.getByText(i18n.t('meshTest.noRegions'))).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: i18n.t('meshTest.openRadioSettings') })
    ).toBeInTheDocument();

    pickMode('meshTest.scopeModeUnscoped');
    fireEvent.click(runButton());
    expect(onRun).toHaveBeenCalledWith({ mode: 'unscoped', region: '' });
  });

  it('goes back to the known regions on reopen', () => {
    const { rerender } = renderDialog();
    pickMode('meshTest.scopeModeCustom');
    rerender({ open: false });
    rerender({ open: true });
    expect(checkedRegion()).toBe('fr');
  });
});
