import { TriangleAlert } from 'lucide-react';
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { Input } from '../components/ui/input';
import { Label } from '../components/ui/label';
import { cn } from '../lib/utils';
import { passwordStrength, type PasswordStrength } from './passwordStrength';
import { PASSWORD_MIN_LENGTH } from './types';

const BARS = 4;
const METER: Record<PasswordStrength, { filled: number; color: string }> = {
  empty: { filled: 0, color: '' },
  tooShort: { filled: 1, color: 'bg-destructive' },
  ok: { filled: 2, color: 'bg-warning' },
  good: { filled: 3, color: 'bg-success' },
  strong: { filled: 4, color: 'bg-success' },
};

/** What is wrong with a field, right under it. */
export function FieldError({ id, children }: { id?: string; children: ReactNode }) {
  return (
    <p id={id} className="flex items-start gap-1.5 text-sm font-medium text-destructive">
      <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
      <span>{children}</span>
    </p>
  );
}

/** Under a new password: a gauge, what is wrong with it in red, and the rule. */
export function PasswordHint({ id, password }: { id?: string; password: string }) {
  const { t } = useTranslation();
  const strength = passwordStrength(password);
  const { filled, color } = METER[strength];
  return (
    <div id={id} className="space-y-1.5">
      <div className="flex gap-1" aria-hidden="true">
        {Array.from({ length: BARS }, (_, index) => (
          <span
            key={index}
            className={cn('h-1.5 flex-1 rounded-full bg-muted', index < filled && color)}
          />
        ))}
      </div>
      <div aria-live="polite" data-strength={strength}>
        {strength === 'tooShort' && (
          <FieldError>
            {/* The count changes at every key: a screen reader hears a steady sentence. */}
            <span aria-hidden="true">
              {t('auth.setup.strength.tooShort', {
                length: [...password.normalize('NFC')].length,
                min_length: PASSWORD_MIN_LENGTH,
              })}
            </span>
            <span className="sr-only">
              {t('auth.setup.strength.tooShortSpoken', { min_length: PASSWORD_MIN_LENGTH })}
            </span>
          </FieldError>
        )}
        {strength !== 'empty' && strength !== 'tooShort' && (
          <p className="text-sm font-medium">{t(`auth.setup.strength.${strength}`)}</p>
        )}
      </div>
      <p className="text-xs text-muted-foreground">
        {t('auth.setup.passwordPolicy', { min_length: PASSWORD_MIN_LENGTH })}
      </p>
    </div>
  );
}

/** Whether the pair can be sent; the server's policy still decides. */
export function newPasswordReady(password: string, confirm: string): boolean {
  const strength = passwordStrength(password);
  return strength !== 'empty' && strength !== 'tooShort' && confirm === password;
}

/**
 * A new password typed twice. `tried`: the button was pressed, so what is still empty is
 * said too.
 */
export function NewPasswordFields({
  idPrefix,
  label,
  password,
  onPassword,
  confirm,
  onConfirm,
  tried,
  problem,
}: {
  idPrefix: string;
  label: string;
  password: string;
  onPassword: (value: string) => void;
  confirm: string;
  onConfirm: (value: string) => void;
  tried: boolean;
  /** Another reason to refuse this password. */
  problem?: string | null;
}) {
  const { t } = useTranslation();
  const strength = passwordStrength(password);
  const missing = tried && strength === 'empty';
  const confirmError =
    confirm.length > 0 && confirm !== password
      ? t('auth.setup.passwordMismatch')
      : tried && confirm.length === 0
        ? t('auth.setup.missing.confirm')
        : null;
  return (
    <>
      <div className="space-y-1.5">
        <Label htmlFor={`${idPrefix}-password`}>{label}</Label>
        <Input
          id={`${idPrefix}-password`}
          name="new-password"
          type="password"
          autoComplete="new-password"
          value={password}
          onChange={(event) => onPassword(event.target.value)}
          aria-invalid={missing || strength === 'tooShort' || Boolean(problem)}
          aria-describedby={`${idPrefix}-password-hint`}
        />
        <div id={`${idPrefix}-password-hint`} className="space-y-1.5">
          {missing && <FieldError>{t('auth.setup.missing.password')}</FieldError>}
          {problem && <FieldError>{problem}</FieldError>}
          <PasswordHint password={password} />
        </div>
      </div>
      <div className="space-y-1.5">
        <Label htmlFor={`${idPrefix}-password-confirm`}>{t('auth.setup.confirmPassword')}</Label>
        <Input
          id={`${idPrefix}-password-confirm`}
          name="confirm-password"
          type="password"
          autoComplete="new-password"
          value={confirm}
          onChange={(event) => onConfirm(event.target.value)}
          aria-invalid={confirmError !== null}
          aria-describedby={confirmError ? `${idPrefix}-password-confirm-error` : undefined}
        />
        {confirmError && (
          <FieldError id={`${idPrefix}-password-confirm-error`}>{confirmError}</FieldError>
        )}
      </div>
    </>
  );
}

/** Puts the cursor in the first field in red, once React has drawn the errors. */
export function focusFirstInvalid(form: HTMLFormElement): void {
  window.setTimeout(() => {
    form.querySelector<HTMLInputElement>('input[aria-invalid="true"]')?.focus();
  }, 0);
}
