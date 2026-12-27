import React, {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from 'react';
import { createPortal } from 'react-dom';
import '../../styles/session-row-menu.css';

const MENU_GAP = 5;
const VIEWPORT_PAD = 8;

const MoreHorizontalIcon: React.FC<{ size?: number }> = ({ size = 15 }) => (
  <svg
    viewBox="0 0 18 18"
    width={size}
    height={size}
    fill="currentColor"
    aria-hidden="true"
  >
    <circle cx="4.25" cy="9" r="1.35" />
    <circle cx="9" cy="9" r="1.35" />
    <circle cx="13.75" cy="9" r="1.35" />
  </svg>
);

export const PinVectorIcon: React.FC<{ size?: number; filled?: boolean }> = ({
  size = 14,
  filled = false,
}) => (
  <svg
    viewBox="0 0 18 18"
    width={size}
    height={size}
    fill={filled ? 'currentColor' : 'none'}
    stroke="currentColor"
    strokeWidth={1.55}
    strokeLinecap="round"
    strokeLinejoin="round"
    aria-hidden="true"
  >
    <path d="M11.2 3.1 14.9 6.8 13.7 8 12.1 7.6 9.7 10 10.2 12.4 9 13.6 6.4 11 3.3 14.1 3.9 11 6.4 8.5 4.4 6.5 5.6 5.3 8 5.8 10.4 3.4 10 1.9Z" />
  </svg>
);

const PencilRenameIcon: React.FC<{ size?: number }> = ({ size = 14 }) => (
  <svg
    viewBox="0 0 18 18"
    width={size}
    height={size}
    fill="none"
    stroke="currentColor"
    strokeWidth={1.55}
    strokeLinecap="round"
    strokeLinejoin="round"
    aria-hidden="true"
  >
    <path d="M12.4 3.3a1.55 1.55 0 0 1 2.2 2.2L6.9 13.2 3.5 14.2 4.5 10.8 12.4 3.3Z" />
    <path d="M10.9 4.8 13.1 7" />
  </svg>
);

const TrashDeleteIcon: React.FC<{ size?: number }> = ({ size = 14 }) => (
  <svg
    viewBox="0 0 18 18"
    width={size}
    height={size}
    fill="none"
    stroke="currentColor"
    strokeWidth={1.55}
    strokeLinecap="round"
    strokeLinejoin="round"
    aria-hidden="true"
  >
    <path d="M3.5 5.25h11M7.25 5.25V3.75c0-.55.45-1 1-1h1.5c.55 0 1 .45 1 1v1.5M5.25 5.25l.6 8.5c.05.69.62 1.25 1.32 1.25h3.66c.7 0 1.27-.56 1.32-1.25l.6-8.5" />
    <path d="M7.5 8.25v4M10.5 8.25v4" />
  </svg>
);

export const SessionPinBadge: React.FC<{ className?: string }> = ({ className = '' }) => (
  <span
    className={`session-pin-indicator ${className}`.trim()}
    title="已置顶"
    aria-label="已置顶"
  >
    <PinVectorIcon size={12} filled />
  </span>
);

interface SessionInlineRenameInputProps {
  initialValue: string;
  sessionId: string;
  onCommit: (nextTitle: string) => void;
  onCancel: () => void;
}

export const SessionInlineRenameInput: React.FC<SessionInlineRenameInputProps> = ({
  initialValue,
  sessionId,
  onCommit,
  onCancel,
}) => {
  const [draft, setDraft] = useState(initialValue);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const finishedRef = useRef(false);

  useEffect(() => {
    const el = inputRef.current;
    if (!el) return;
    el.focus();
    el.select();
  }, []);

  const commitIfValid = () => {
    if (finishedRef.current) return;
    finishedRef.current = true;
    const trimmed = draft.trim();
    if (!trimmed || trimmed === initialValue.trim()) {
      onCancel();
      return;
    }
    onCommit(trimmed);
  };

  return (
    <input
      ref={inputRef}
      type="text"
      className="session-inline-rename-input"
      data-testid={`input-rename-session-${sessionId}`}
      aria-label="重命名会话标题"
      value={draft}
      maxLength={120}
      onClick={(e) => e.stopPropagation()}
      onChange={(e) => setDraft(e.target.value)}
      onBlur={commitIfValid}
      onKeyDown={(e) => {
        if (e.nativeEvent.isComposing) return;
        if (e.key === 'Enter') {
          e.preventDefault();
          commitIfValid();
        } else if (e.key === 'Escape') {
          e.preventDefault();
          finishedRef.current = true;
          onCancel();
        }
      }}
    />
  );
};

interface MenuCoords {
  top: number;
  left: number;
  placement: 'bottom' | 'top';
}

function computeMenuCoords(
  trigger: HTMLButtonElement,
  menuEl: HTMLDivElement | null,
): MenuCoords {
  const rect = trigger.getBoundingClientRect();
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  const menuWidth = menuEl ? Math.max(menuEl.offsetWidth, 148) : 156;
  const menuHeight = menuEl ? menuEl.offsetHeight : 136;

  const availBelow = vh - rect.bottom - MENU_GAP - VIEWPORT_PAD;
  const availAbove = rect.top - MENU_GAP - VIEWPORT_PAD;
  const flipUp = availBelow < menuHeight + 12 && availAbove > availBelow;
  const placement: 'bottom' | 'top' = flipUp ? 'top' : 'bottom';

  let left = Math.round(rect.right - menuWidth);
  if (left < VIEWPORT_PAD) {
    left = Math.round(rect.left);
  }
  if (left + menuWidth > vw - VIEWPORT_PAD) {
    left = Math.max(VIEWPORT_PAD, Math.round(vw - VIEWPORT_PAD - menuWidth));
  }

  const top =
    placement === 'bottom'
      ? Math.round(rect.bottom + MENU_GAP)
      : Math.max(VIEWPORT_PAD, Math.round(rect.top - MENU_GAP - menuHeight));

  return { top, left, placement };
}

export interface SessionRowActionMenuProps {
  sessionId: string;
  sessionTitle: string;
  pinned: boolean;
  onTogglePin: (sessionId: string, nextPinned: boolean) => void;
  onStartRename: (sessionId: string) => void;
  onDelete: (sessionId: string) => void;
}

export const SessionRowActionMenu: React.FC<SessionRowActionMenuProps> = ({
  sessionId,
  sessionTitle,
  pinned,
  onTogglePin,
  onStartRename,
  onDelete,
}) => {
  const [open, setOpen] = useState(false);
  const [coords, setCoords] = useState<MenuCoords | null>(null);
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const menuRef = useRef<HTMLDivElement | null>(null);

  const reposition = useCallback(() => {
    if (!triggerRef.current) return;
    setCoords(computeMenuCoords(triggerRef.current, menuRef.current));
  }, []);

  const closeMenu = useCallback((restoreFocus = false) => {
    setOpen(false);
    if (restoreFocus) {
      triggerRef.current?.focus();
    }
  }, []);

  useLayoutEffect(() => {
    if (!open) return;
    reposition();
    const raf = window.requestAnimationFrame(reposition);
    return () => window.cancelAnimationFrame(raf);
  }, [open, reposition]);

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (e: PointerEvent) => {
      const target = e.target;
      if (!(target instanceof Node)) return;
      if (triggerRef.current?.contains(target)) return;
      if (menuRef.current?.contains(target)) return;
      closeMenu(false);
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        e.stopPropagation();
        closeMenu(true);
      }
    };
    const onViewport = () => reposition();

    document.addEventListener('pointerdown', onPointerDown, true);
    document.addEventListener('keydown', onKeyDown, true);
    window.addEventListener('resize', onViewport);
    window.addEventListener('scroll', onViewport, true);
    return () => {
      document.removeEventListener('pointerdown', onPointerDown, true);
      document.removeEventListener('keydown', onKeyDown, true);
      window.removeEventListener('resize', onViewport);
      window.removeEventListener('scroll', onViewport, true);
    };
  }, [open, closeMenu, reposition]);

  return (
    <>
      <button
        ref={triggerRef}
        type="button"
        className={`session-row-more-btn${open ? ' is-open' : ''}`}
        aria-label="会话操作"
        title={`会话操作：${sessionTitle}`}
        aria-haspopup="menu"
        aria-expanded={open}
        data-testid={`btn-session-menu-${sessionId}`}
        onClick={(e) => {
          e.stopPropagation();
          if (open) {
            closeMenu(false);
          } else {
            if (triggerRef.current) {
              setCoords(computeMenuCoords(triggerRef.current, null));
            }
            setOpen(true);
          }
        }}
      >
        <MoreHorizontalIcon size={15} />
      </button>

      {open &&
        coords &&
        typeof document !== 'undefined' &&
        createPortal(
          <div
            ref={menuRef}
            role="menu"
            aria-label={`会话操作菜单：${sessionTitle}`}
            className={`session-action-menu is-${coords.placement}`}
            data-testid={`session-action-menu-${sessionId}`}
            data-placement={coords.placement}
            style={{ top: `${coords.top}px`, left: `${coords.left}px` }}
            onClick={(e) => e.stopPropagation()}
          >
            <button
              type="button"
              role="menuitem"
              className="session-action-menu-item"
              data-testid={`menu-pin-${sessionId}`}
              onClick={() => {
                closeMenu(false);
                onTogglePin(sessionId, !pinned);
              }}
            >
              <PinVectorIcon size={14} filled={pinned} />
              <span>{pinned ? '取消置顶' : '置顶'}</span>
            </button>

            <button
              type="button"
              role="menuitem"
              className="session-action-menu-item"
              data-testid={`menu-rename-${sessionId}`}
              onClick={() => {
                closeMenu(false);
                onStartRename(sessionId);
              }}
            >
              <PencilRenameIcon size={14} />
              <span>重命名</span>
            </button>

            <div className="session-action-menu-divider" role="separator" />

            <button
              type="button"
              role="menuitem"
              className="session-action-menu-item is-danger"
              data-testid={`menu-delete-${sessionId}`}
              onClick={() => {
                closeMenu(false);
                onDelete(sessionId);
              }}
            >
              <TrashDeleteIcon size={14} />
              <span>删除</span>
            </button>
          </div>,
          document.body,
        )}
    </>
  );
};
