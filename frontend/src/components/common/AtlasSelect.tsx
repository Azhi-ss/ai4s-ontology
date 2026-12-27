import React, {
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from 'react';
import { createPortal } from 'react-dom';

export interface AtlasSelectOption {
  value: string;
  label: string;
  title?: string;
  description?: string;
  badge?: string;
  group?: string;
  disabled?: boolean;
}

export interface AtlasSelectProps {
  id?: string;
  value: string;
  options: AtlasSelectOption[];
  onChange: (nextValue: string) => void;
  disabled?: boolean;
  placeholder?: string;
  ariaLabel?: string;
  title?: string;
  testId?: string;
  className?: string;
  menuClassName?: string;
  size?: 'sm' | 'md';
  preferPlacement?: 'auto' | 'bottom' | 'top';
  fullWidth?: boolean;
  style?: React.CSSProperties;
}

interface MenuPosition {
  top: number;
  left: number;
  minWidth: number;
  maxWidth: number;
  maxHeight: number;
  placement: 'bottom' | 'top';
}

const MENU_GAP = 5;
const VIEWPORT_PADDING = 8;
const PREFERRED_MAX_HEIGHT = 280;
const MIN_BELOW_FOR_DOWNWARD = 168;

const ChevronDownIcon: React.FC<{ open: boolean }> = ({ open }) => (
  <svg
    className={`atlas-select-chevron${open ? ' is-open' : ''}`}
    viewBox="0 0 16 16"
    width={13}
    height={13}
    fill="none"
    stroke="currentColor"
    strokeWidth={1.65}
    strokeLinecap="round"
    strokeLinejoin="round"
    aria-hidden="true"
  >
    <path d="M4 6.25 8 10l4-3.75" />
  </svg>
);

const CheckMarkIcon: React.FC = () => (
  <svg
    className="atlas-select-check"
    viewBox="0 0 16 16"
    width={13}
    height={13}
    fill="none"
    stroke="currentColor"
    strokeWidth={2}
    strokeLinecap="round"
    strokeLinejoin="round"
    aria-hidden="true"
  >
    <path d="M3.25 8.5 6.4 11.65 12.75 4.75" />
  </svg>
);

function findFirstEnabledIndex(options: AtlasSelectOption[]): number {
  return options.findIndex((opt) => !opt.disabled);
}

function findNextEnabledIndex(
  options: AtlasSelectOption[],
  startIndex: number,
  step: 1 | -1,
): number {
  const len = options.length;
  if (len === 0) return -1;
  for (let i = 1; i <= len; i += 1) {
    const idx = (startIndex + step * i + len) % len;
    if (!options[idx].disabled) return idx;
  }
  return -1;
}

function computeAnchorPosition(
  triggerEl: HTMLButtonElement,
  menuEl: HTMLDivElement | null,
  preferPlacement: 'auto' | 'bottom' | 'top' = 'auto',
): MenuPosition {
  const rect = triggerEl.getBoundingClientRect();
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  const availBelow = vh - rect.bottom - MENU_GAP - VIEWPORT_PADDING;
  const availAbove = rect.top - MENU_GAP - VIEWPORT_PADDING;

  const shouldFlipUp =
    preferPlacement === 'top'
      ? availAbove >= 96 || availAbove > availBelow
      : preferPlacement === 'bottom'
        ? false
        : availBelow < MIN_BELOW_FOR_DOWNWARD && availAbove > availBelow + 24;
  const placement: 'bottom' | 'top' = shouldFlipUp ? 'top' : 'bottom';
  const maxHeight = Math.max(
    96,
    Math.min(
      PREFERRED_MAX_HEIGHT,
      placement === 'bottom' ? availBelow : availAbove,
    ),
  );

  const maxWidth = Math.max(120, Math.min(360, vw - VIEWPORT_PADDING * 2));
  const minWidth = Math.min(Math.ceil(rect.width), maxWidth);
  const renderedWidth = menuEl ? Math.max(menuEl.offsetWidth, minWidth) : minWidth;
  const renderedHeight = menuEl
    ? Math.min(menuEl.scrollHeight + 2, maxHeight)
    : Math.min(180, maxHeight);

  let left = Math.round(rect.left);
  if (left + renderedWidth > vw - VIEWPORT_PADDING) {
    left = Math.max(VIEWPORT_PADDING, Math.round(vw - VIEWPORT_PADDING - renderedWidth));
  }
  if (left < VIEWPORT_PADDING) {
    left = VIEWPORT_PADDING;
  }

  const top =
    placement === 'bottom'
      ? Math.round(rect.bottom + MENU_GAP)
      : Math.max(VIEWPORT_PADDING, Math.round(rect.top - MENU_GAP - renderedHeight));

  return { top, left, minWidth, maxWidth, maxHeight, placement };
}

export const AtlasSelect: React.FC<AtlasSelectProps> = ({
  id,
  value,
  options,
  onChange,
  disabled = false,
  placeholder = '请选择…',
  ariaLabel,
  title,
  testId,
  className = '',
  menuClassName = '',
  size = 'md',
  preferPlacement = 'auto',
  fullWidth = false,
  style,
}) => {
  const reactId = useId();
  const listboxId = `${reactId}-listbox`;
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const menuRef = useRef<HTMLDivElement | null>(null);

  const [open, setOpen] = useState(false);
  const [highlightedIndex, setHighlightedIndex] = useState<number>(-1);
  const [menuPos, setMenuPos] = useState<MenuPosition | null>(null);

  const selectedIndex = useMemo(
    () => options.findIndex((opt) => opt.value === value),
    [options, value],
  );
  const selectedOption = selectedIndex >= 0 ? options[selectedIndex] : null;
  const displayLabel = selectedOption ? selectedOption.label : placeholder;

  const updatePosition = useCallback(() => {
    const triggerEl = triggerRef.current;
    if (!triggerEl) return;
    setMenuPos(computeAnchorPosition(triggerEl, menuRef.current, preferPlacement));
  }, [preferPlacement]);

  const closeMenu = useCallback((returnFocus = false) => {
    setOpen(false);
    setHighlightedIndex(-1);
    if (returnFocus) {
      triggerRef.current?.focus();
    }
  }, []);

  const openMenu = useCallback(() => {
    if (disabled || options.length === 0) return;
    const initialIdx =
      selectedIndex >= 0 && !options[selectedIndex]?.disabled
        ? selectedIndex
        : findFirstEnabledIndex(options);
    setHighlightedIndex(initialIdx);
    if (triggerRef.current) {
      setMenuPos(computeAnchorPosition(triggerRef.current, null, preferPlacement));
    }
    setOpen(true);
  }, [disabled, options, preferPlacement, selectedIndex]);

  const commitOption = useCallback(
    (opt: AtlasSelectOption) => {
      if (opt.disabled) return;
      if (opt.value !== value) {
        onChange(opt.value);
      }
      closeMenu(true);
    },
    [closeMenu, onChange, value],
  );

  useEffect(() => {
    if (disabled && open) {
      setOpen(false);
      setHighlightedIndex(-1);
    }
  }, [disabled, open]);

  useLayoutEffect(() => {
    if (!open) return;
    updatePosition();
    const rafId = window.requestAnimationFrame(updatePosition);
    return () => window.cancelAnimationFrame(rafId);
  }, [open, options.length, updatePosition]);

  useEffect(() => {
    if (!open) return;
    const handlePointerDown = (e: PointerEvent) => {
      const target = e.target;
      if (!(target instanceof Node)) return;
      if (triggerRef.current?.contains(target)) return;
      if (menuRef.current?.contains(target)) return;
      closeMenu(false);
    };
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        e.stopPropagation();
        closeMenu(true);
      }
    };
    const handleViewportChange = () => {
      updatePosition();
    };

    document.addEventListener('pointerdown', handlePointerDown, true);
    document.addEventListener('keydown', handleKeyDown, true);
    window.addEventListener('resize', handleViewportChange);
    window.addEventListener('scroll', handleViewportChange, true);
    return () => {
      document.removeEventListener('pointerdown', handlePointerDown, true);
      document.removeEventListener('keydown', handleKeyDown, true);
      window.removeEventListener('resize', handleViewportChange);
      window.removeEventListener('scroll', handleViewportChange, true);
    };
  }, [closeMenu, open, updatePosition]);

  useEffect(() => {
    if (!open || highlightedIndex < 0 || !menuRef.current) return;
    const activeEl = menuRef.current.querySelector<HTMLElement>(
      `[data-option-index="${highlightedIndex}"]`,
    );
    activeEl?.scrollIntoView({ block: 'nearest' });
  }, [highlightedIndex, open]);

  const handleTriggerKeyDown = (e: React.KeyboardEvent<HTMLButtonElement>) => {
    if (disabled) return;
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      if (!open) {
        openMenu();
      } else {
        setHighlightedIndex((prev) =>
          findNextEnabledIndex(options, prev < 0 ? -1 : prev, 1),
        );
      }
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      if (!open) {
        openMenu();
      } else {
        setHighlightedIndex((prev) =>
          findNextEnabledIndex(options, prev < 0 ? 0 : prev, -1),
        );
      }
    } else if (e.key === 'Home' && open) {
      e.preventDefault();
      setHighlightedIndex(findFirstEnabledIndex(options));
    } else if (e.key === 'End' && open) {
      e.preventDefault();
      for (let i = options.length - 1; i >= 0; i -= 1) {
        if (!options[i].disabled) {
          setHighlightedIndex(i);
          break;
        }
      }
    } else if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      if (!open) {
        openMenu();
      } else if (highlightedIndex >= 0 && options[highlightedIndex]) {
        commitOption(options[highlightedIndex]);
      } else {
        closeMenu(true);
      }
    } else if (e.key === 'Tab' && open) {
      closeMenu(false);
    }
  };

  const optionId = (idx: number) => `${reactId}-opt-${idx}`;

  const triggerClasses = [
    'atlas-select-trigger',
    `is-${size}`,
    fullWidth ? 'is-full-width' : '',
    open ? 'is-open' : '',
    !selectedOption ? 'is-placeholder' : '',
    className,
  ]
    .filter(Boolean)
    .join(' ');

  const menuClasses = [
    'atlas-select-menu',
    `is-${size}`,
    menuPos?.placement === 'top' ? 'is-placement-top' : 'is-placement-bottom',
    menuClassName,
  ]
    .filter(Boolean)
    .join(' ');

  let lastRenderedGroup: string | undefined;

  return (
    <>
      <button
        ref={triggerRef}
        id={id}
        type="button"
        role="combobox"
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={open ? listboxId : undefined}
        aria-label={ariaLabel}
        aria-activedescendant={
          open && highlightedIndex >= 0 ? optionId(highlightedIndex) : undefined
        }
        data-testid={testId}
        data-atlas-select="trigger"
        data-value={value}
        title={title ?? selectedOption?.title ?? selectedOption?.label}
        disabled={disabled}
        className={triggerClasses}
        style={style}
        onClick={() => (open ? closeMenu(false) : openMenu())}
        onKeyDown={handleTriggerKeyDown}
      >
        <span className="atlas-select-label">{displayLabel}</span>
        <ChevronDownIcon open={open} />
      </button>

      {open &&
        menuPos &&
        typeof document !== 'undefined' &&
        createPortal(
          <div
            ref={menuRef}
            id={listboxId}
            role="listbox"
            aria-label={ariaLabel}
            data-atlas-select-portal="true"
            data-atlas-select-for={testId || id || undefined}
            data-placement={menuPos.placement}
            className={menuClasses}
            style={{
              top: `${menuPos.top}px`,
              left: `${menuPos.left}px`,
              minWidth: `${menuPos.minWidth}px`,
              maxWidth: `${menuPos.maxWidth}px`,
              maxHeight: `${menuPos.maxHeight}px`,
            }}
          >
            {options.map((opt, idx) => {
              const isSelected = opt.value === value;
              const isHighlighted = idx === highlightedIndex;
              const showGroupHeader = Boolean(opt.group && opt.group !== lastRenderedGroup);
              if (opt.group) {
                lastRenderedGroup = opt.group;
              }
              return (
                <React.Fragment key={`${opt.value}-${idx}`}>
                  {showGroupHeader && (
                    <div className="atlas-select-group-label" role="presentation">
                      {opt.group}
                    </div>
                  )}
                  <button
                    id={optionId(idx)}
                    type="button"
                    role="option"
                    tabIndex={-1}
                    aria-selected={isSelected}
                    aria-disabled={opt.disabled || undefined}
                    disabled={opt.disabled}
                    data-option-index={idx}
                    data-option-value={opt.value}
                    data-atlas-select-option="true"
                    title={opt.title}
                    className={`atlas-select-option${isSelected ? ' is-selected' : ''}${
                      isHighlighted ? ' is-highlighted' : ''
                    }${opt.disabled ? ' is-disabled' : ''}`}
                    onMouseEnter={() => {
                      if (!opt.disabled) setHighlightedIndex(idx);
                    }}
                    onMouseDown={(e) => {
                      e.preventDefault();
                    }}
                    onClick={() => commitOption(opt)}
                  >
                    <span className="atlas-select-option-main">
                      <span className="atlas-select-option-label">{opt.label}</span>
                      {opt.description && (
                        <span className="atlas-select-option-desc">{opt.description}</span>
                      )}
                    </span>
                    <span className="atlas-select-option-tail">
                      {opt.badge && (
                        <span className="atlas-select-option-badge">{opt.badge}</span>
                      )}
                      {isSelected && <CheckMarkIcon />}
                    </span>
                  </button>
                </React.Fragment>
              );
            })}
          </div>,
          document.body,
        )}
    </>
  );
};
