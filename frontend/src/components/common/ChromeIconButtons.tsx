import React from 'react';

interface IconProps {
  size?: number;
  className?: string;
}

interface SidebarIconProps extends IconProps {
  open: boolean;
}

const SVG_BASE = {
  viewBox: '0 0 18 18',
  fill: 'none',
  xmlns: 'http://www.w3.org/2000/svg',
  'aria-hidden': true as const,
};

/** Left sidebar toggle icon — matches frameless macOS / ChatGPT / Cursor split window glyph. */
export const SidebarLeftIcon: React.FC<SidebarIconProps> = ({ open, size = 18, className }) => (
  <svg {...SVG_BASE} width={size} height={size} className={className}>
    {open && (
      <path
        d="M5.25 3.25H6.9V14.75H5.25C3.59 14.75 2.25 13.41 2.25 11.75V6.25C2.25 4.59 3.59 3.25 5.25 3.25Z"
        fill="currentColor"
      />
    )}
    <rect
      x="2.25"
      y="3.25"
      width="13.5"
      height="11.5"
      rx="3"
      stroke="currentColor"
      strokeWidth="1.6"
    />
    <line
      x1="6.9"
      y1="3.6"
      x2="6.9"
      y2="14.4"
      stroke="currentColor"
      strokeWidth="1.5"
    />
  </svg>
);

/** Right sidebar / canvas toggle icon — exact mirror of SidebarLeftIcon. */
export const SidebarRightIcon: React.FC<SidebarIconProps> = ({ open, size = 18, className }) => (
  <svg {...SVG_BASE} width={size} height={size} className={className}>
    {open && (
      <path
        d="M11.1 3.25H12.75C14.41 3.25 15.75 4.59 15.75 6.25V11.75C15.75 13.41 14.41 14.75 12.75 14.75H11.1V3.25Z"
        fill="currentColor"
      />
    )}
    <rect
      x="2.25"
      y="3.25"
      width="13.5"
      height="11.5"
      rx="3"
      stroke="currentColor"
      strokeWidth="1.6"
    />
    <line
      x1="11.1"
      y1="3.6"
      x2="11.1"
      y2="14.4"
      stroke="currentColor"
      strokeWidth="1.5"
    />
  </svg>
);

/** Compose / New chat or session icon. */
export const NewChatComposeIcon: React.FC<IconProps> = ({ size = 17, className }) => (
  <svg {...SVG_BASE} width={size} height={size} className={className}>
    <path
      d="M9.5 3.25H5.25C3.87 3.25 2.75 4.37 2.75 5.75V12.75C2.75 14.13 3.87 15.25 5.25 15.25H12.25C13.63 15.25 14.75 14.13 14.75 12.75V8.5"
      stroke="currentColor"
      strokeWidth="1.6"
      strokeLinecap="round"
      strokeLinejoin="round"
    />
    <path
      d="M13.3 2.85C13.78 2.37 14.56 2.37 15.04 2.85C15.52 3.33 15.52 4.11 15.04 4.59L9.65 9.98L7.25 10.65L7.92 8.25L13.3 2.85Z"
      stroke="currentColor"
      strokeWidth="1.55"
      strokeLinecap="round"
      strokeLinejoin="round"
    />
  </svg>
);

/** Model & retrieval settings sliders icon. */
export const SlidersSettingsIcon: React.FC<IconProps> = ({ size = 17, className }) => (
  <svg {...SVG_BASE} width={size} height={size} className={className}>
    <path
      d="M3 5.25H8.25M11.75 5.25H15M3 9H5.25M8.75 9H15M3 12.75H10.25M13.75 12.75H15"
      stroke="currentColor"
      strokeWidth="1.6"
      strokeLinecap="round"
    />
    <circle cx="10" cy="5.25" r="1.65" stroke="currentColor" strokeWidth="1.55" />
    <circle cx="7" cy="9" r="1.65" stroke="currentColor" strokeWidth="1.55" />
    <circle cx="12" cy="12.75" r="1.65" stroke="currentColor" strokeWidth="1.55" />
  </svg>
);

/** Fit / center graph canvas viewfinder icon. */
export const FitCanvasIcon: React.FC<IconProps> = ({ size = 16, className }) => (
  <svg {...SVG_BASE} width={size} height={size} className={className}>
    <path
      d="M6.25 3H4.25C3.56 3 3 3.56 3 4.25V6.25M11.75 3H13.75C14.44 3 15 3.56 15 4.25V6.25M15 11.75V13.75C15 14.44 14.44 15 13.75 15H11.75M6.25 15H4.25C3.56 15 3 14.44 3 13.75V11.75"
      stroke="currentColor"
      strokeWidth="1.6"
      strokeLinecap="round"
      strokeLinejoin="round"
    />
    <circle cx="9" cy="9" r="1.75" stroke="currentColor" strokeWidth="1.5" />
  </svg>
);

/** Expand to fullscreen / modal graph icon. */
export const ExpandFullscreenIcon: React.FC<IconProps> = ({ size = 16, className }) => (
  <svg {...SVG_BASE} width={size} height={size} className={className}>
    <path
      d="M11 3H15V7M7 15H3V11M14.75 3.25L10.25 7.75M3.25 14.75L7.75 10.25"
      stroke="currentColor"
      strokeWidth="1.6"
      strokeLinecap="round"
      strokeLinejoin="round"
    />
  </svg>
);

/** Shrink from fullscreen icon. */
export const ShrinkFullscreenIcon: React.FC<IconProps> = ({ size = 16, className }) => (
  <svg {...SVG_BASE} width={size} height={size} className={className}>
    <path
      d="M14.5 7.5H10.5V3.5M3.5 10.5H7.5V14.5M10.75 7.25L15 3M7.25 10.75L3 15"
      stroke="currentColor"
      strokeWidth="1.6"
      strokeLinecap="round"
      strokeLinejoin="round"
    />
  </svg>
);

/** Lightweight back arrow icon. */
export const ArrowLeftIcon: React.FC<IconProps> = ({ size = 16, className }) => (
  <svg {...SVG_BASE} width={size} height={size} className={className}>
    <path
      d="M11 4.25L6.25 9L11 13.75"
      stroke="currentColor"
      strokeWidth="1.7"
      strokeLinecap="round"
      strokeLinejoin="round"
    />
  </svg>
);

/** Edit / switch target icon. */
export const EditTargetIcon: React.FC<IconProps> = ({ size = 15, className }) => (
  <svg {...SVG_BASE} width={size} height={size} className={className}>
    <path
      d="M4 6.25H13.25M10.75 3.75L13.25 6.25L10.75 8.75M14 11.75H4.75M7.25 9.25L4.75 11.75L7.25 14.25"
      stroke="currentColor"
      strokeWidth="1.55"
      strokeLinecap="round"
      strokeLinejoin="round"
    />
  </svg>
);

/** Export / download icon. */
export const DownloadExportIcon: React.FC<IconProps> = ({ size = 15, className }) => (
  <svg {...SVG_BASE} width={size} height={size} className={className}>
    <path
      d="M9 3.25V11M9 11L6 8M9 11L12 8M3.5 12.75V13.75C3.5 14.44 4.06 15 4.75 15H13.25C13.94 15 14.5 14.44 14.5 13.75V12.75"
      stroke="currentColor"
      strokeWidth="1.6"
      strokeLinecap="round"
      strokeLinejoin="round"
    />
  </svg>
);

/** Clean vector close icon replacing raw `×` / text close buttons. */
export const CloseModalIcon: React.FC<IconProps> = ({ size = 15, className }) => (
  <svg {...SVG_BASE} width={size} height={size} className={className}>
    <path
      d="M4.75 4.75L13.25 13.25M13.25 4.75L4.75 13.25"
      stroke="currentColor"
      strokeWidth="1.7"
      strokeLinecap="round"
    />
  </svg>
);

/** Refresh icon. */
export const RefreshIcon: React.FC<IconProps> = ({ size = 16, className }) => (
  <svg {...SVG_BASE} width={size} height={size} className={className}>
    <path
      d="M14.25 9A5.25 5.25 0 1 1 12.7 5.28M14.25 3.5V6.25H11.5"
      stroke="currentColor"
      strokeWidth="1.6"
      strokeLinecap="round"
      strokeLinejoin="round"
    />
  </svg>
);

/** Zoom out (`-`) vector icon. */
export const ZoomOutIcon: React.FC<IconProps> = ({ size = 15, className }) => (
  <svg {...SVG_BASE} width={size} height={size} className={className}>
    <path d="M4.5 9H13.5" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" />
  </svg>
);

/** Zoom in (`+`) vector icon. */
export const ZoomInIcon: React.FC<IconProps> = ({ size = 15, className }) => (
  <svg {...SVG_BASE} width={size} height={size} className={className}>
    <path d="M9 4.5V13.5M4.5 9H13.5" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" />
  </svg>
);

export interface ChromeIconButtonProps
  extends Omit<React.ButtonHTMLAttributes<HTMLButtonElement>, 'children'> {
  label: string;
  active?: boolean;
  accentActive?: boolean;
  size?: 'sm' | 'md';
  badge?: number | null;
  icon: React.ReactNode;
}

export const ChromeIconButton: React.FC<ChromeIconButtonProps> = ({
  label,
  title,
  active = false,
  accentActive = false,
  size = 'md',
  badge = null,
  icon,
  className = '',
  type = 'button',
  ...rest
}) => (
  <button
    type={type}
    aria-label={label}
    title={title ?? label}
    className={[
      'chrome-icon-btn',
      size === 'sm' ? 'is-sm' : '',
      active ? 'is-active' : '',
      active && accentActive ? 'is-accent' : '',
      className,
    ]
      .filter(Boolean)
      .join(' ')}
    {...rest}
  >
    {icon}
    {typeof badge === 'number' && badge > 0 && (
      <span className="chrome-icon-badge" aria-hidden="true">
        {badge > 99 ? '99+' : badge}
      </span>
    )}
  </button>
);
