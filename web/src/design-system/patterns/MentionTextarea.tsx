/**
 * MentionTextarea — controlled textarea with auto-grow + @-mention
 * autocomplete + Cmd/Ctrl+Enter submit. The shared core used by the
 * follow-up Composer (thread page) and the body field of NewThreadDialog
 * so both surfaces have the same typing experience.
 *
 * Pure props in / events out. No persistence — the caller controls
 * `value` and chooses whether to back it with state, a draft store, etc.
 *
 * `onSubmit(value)` fires on Enter (and on Cmd/Ctrl+Enter for power users
 * used to that keybind) when the mention popup is closed. Shift+Enter
 * inserts a literal newline. IME composition is respected — Enter while
 * composing CJK input commits the composition without triggering submit.
 */
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { openMention, openNamingMention } from '@/lib/threadMentions';
import { MentionAutocomplete } from './MentionAutocomplete';
import type { AddressOption } from './MentionAutocomplete';

const MAX_TEXTAREA_PX = 240;

function useAutoGrow(
  ref: React.RefObject<HTMLTextAreaElement>,
  value: string,
  maxPx = MAX_TEXTAREA_PX,
): void {
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = Math.min(el.scrollHeight, maxPx) + 'px';
  }, [ref, value, maxPx]);
}

const DEFAULT_CLASSNAME =
  'border-border-default bg-surface-raised text-body-lg text-text-primary placeholder:text-text-muted focus:border-accent-default w-full resize-none rounded-sm border px-3 py-2 focus:outline-none disabled:opacity-50';

export interface MentionTextareaProps {
  value: string;
  onChange: (next: string) => void;
  agents: AddressOption[];
  namingDelivery?: boolean;
  onMentionSelected?: (agent: AddressOption) => void;
  /** Fires on Enter when the mention popup is closed. */
  onSubmit?: (value: string) => void;
  disabled?: boolean;
  placeholder?: string;
  rows?: number;
  autoFocus?: boolean;
  /** `id` for label association (FormField `htmlFor`). */
  id?: string;
  /** Used when no `id`/external label exists. */
  ariaLabel?: string;
  /** Localized label for the @-mention suggestion list (English default). */
  mentionListLabel?: string;
  className?: string;
}

export function MentionTextarea({
  value,
  onChange,
  agents,
  namingDelivery,
  onMentionSelected,
  onSubmit,
  disabled,
  placeholder,
  rows = 3,
  autoFocus,
  id,
  ariaLabel,
  mentionListLabel,
  className,
}: MentionTextareaProps): JSX.Element {
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const nextCaret = useRef<number | null>(null);
  useAutoGrow(textareaRef, value);

  const [mention, setMention] = useState<
    | { query: string; tokenStart: number; end: number; anchor: { x: number; y: number; width: number; height: number } }
    | null
  >(null);

  const mentionMatches = useMemo(() => {
    if (!mention) return [];
    const fold = (value: string) => value.normalize('NFD').toLowerCase();
    const q = fold(mention.query);
    return agents.filter((a) => (fold(a.name).startsWith(q) || fold(a.addressable_name ?? '').startsWith(q))).slice(0, 8);
  }, [mention, agents]);

  const popupOpen = mentionMatches.length > 0;

  const refreshMention = useCallback(() => {
    const el = textareaRef.current;
    if (!el || disabled) { setMention(null); return; }
    const caret = el.selectionStart ?? 0;
    const m = namingDelivery ? openNamingMention(value, caret) : openMention(value, caret);
    if (!m) { setMention(null); return; }
    const rect = el.getBoundingClientRect();
    setMention({ ...m, end: 'end' in m ? Number(m.end) : caret, anchor: { x: rect.left, y: rect.top, width: rect.width, height: rect.height } });
  }, [value, disabled, namingDelivery]);

  useEffect(() => { refreshMention(); }, [refreshMention]);
  useLayoutEffect(() => {
    const el = textareaRef.current;
    if (el && nextCaret.current !== null) {
      const caret = nextCaret.current;
      nextCaret.current = null;
      el.focus();
      el.setSelectionRange(caret, caret);
    }
  }, [value, mention]);

  const acceptMention = useCallback((agent: AddressOption) => {
    if (!mention) return;
    const el = textareaRef.current;
    if (!el) return;
    const before = value.slice(0, mention.tokenStart);
    const after = value.slice(mention.end);
    const name = agent.addressable_name ?? agent.name;
    const inserted = namingDelivery
      ? `@[${name}]${!after || /^[\p{L}\p{M}\p{N}_\]-]/u.test(after) ? ' ' : ''}`
      : `@${name} `;
    const next = before + inserted + after;
    nextCaret.current = (before + inserted).length;
    onMentionSelected?.(agent);
    onChange(next);
    setMention(null);
  }, [value, mention, onChange, namingDelivery, onMentionSelected]);

  return (
    <>
      <textarea
        ref={textareaRef}
        id={id}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        onKeyUp={refreshMention}
        onClick={refreshMention}
        onKeyDown={(e) => {
          // The document-level popup listener must not accept an IME commit.
          if (e.nativeEvent.isComposing || e.keyCode === 229) { e.stopPropagation(); return; }
          if (e.key !== 'Enter') return;
          // Mention popup owns Enter (selects the active match).
          if (popupOpen) return;
          // Shift+Enter inserts a newline.
          if (e.shiftKey) return;
          // IME composition: Enter commits the candidate, must not submit.
          // Safari fires keydown for the final Enter after composition with
          // keyCode=229; check both isComposing and the legacy keyCode.
          e.preventDefault();
          if (onSubmit && value.trim() && !disabled) {
            onSubmit(value);
          }
        }}
        placeholder={placeholder}
        disabled={disabled}
        rows={rows}
        autoFocus={autoFocus}
        aria-label={ariaLabel}
        className={className ?? DEFAULT_CLASSNAME}
      />
      {mention && (
        <MentionAutocomplete
          anchor={mention.anchor}
          matches={mentionMatches}
          onSelect={acceptMention}
          onDismiss={() => setMention(null)}
          ariaLabel={mentionListLabel}
        />
      )}
    </>
  );
}
