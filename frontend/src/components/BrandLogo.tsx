import React from 'react';

export interface BrandLogoProps {
  size?: number;
  className?: string;
  decorative?: boolean;
}

/**
 * AI4S Ontology pure vector geometric emblem.
 * Unites a scientific hexagonal molecular lattice with a directed ontology hierarchy,
 * rendered exclusively via Scholarly Atlas CSS variables (zero hardcoded hex colors).
 */
export const BrandLogo: React.FC<BrandLogoProps> = ({
  size = 24,
  className,
  decorative = true,
}) => (
  <svg
    width={size}
    height={size}
    viewBox="0 0 48 48"
    fill="none"
    xmlns="http://www.w3.org/2000/svg"
    className={className}
    aria-hidden={decorative ? true : undefined}
    role={decorative ? undefined : 'img'}
    aria-label={decorative ? undefined : 'AI4S Ontology'}
  >
    <polygon
      points="24,4.8 40.63,14.4 40.63,33.6 24,43.2 7.37,33.6 7.37,14.4"
      stroke="var(--accent)"
      strokeWidth="2.4"
      strokeLinejoin="round"
    />
    <g stroke="var(--accent)" strokeWidth="2.1" strokeLinecap="round">
      <line x1="24" y1="15.2" x2="16.4" y2="24" />
      <line x1="24" y1="15.2" x2="31.6" y2="24" />
      <line x1="16.4" y1="24" x2="13.8" y2="32.8" />
      <line x1="16.4" y1="24" x2="24" y2="33.4" />
      <line x1="31.6" y1="24" x2="24" y2="33.4" />
      <line x1="31.6" y1="24" x2="34.2" y2="32.8" />
    </g>
    <g fill="var(--bg-panel)" stroke="var(--accent)" strokeWidth="2">
      <circle cx="24" cy="4.8" r="2.2" />
      <circle cx="40.63" cy="14.4" r="2.2" />
      <circle cx="40.63" cy="33.6" r="2.2" />
      <circle cx="24" cy="43.2" r="2.2" />
      <circle cx="7.37" cy="33.6" r="2.2" />
      <circle cx="7.37" cy="14.4" r="2.2" />
    </g>
    <g fill="var(--accent)">
      <circle cx="16.4" cy="24" r="2.8" />
      <circle cx="31.6" cy="24" r="2.8" />
      <circle cx="13.8" cy="32.8" r="2.5" />
      <circle cx="24" cy="33.4" r="2.6" />
      <circle cx="34.2" cy="32.8" r="2.5" />
    </g>
    <circle cx="24" cy="15.2" r="3.9" fill="var(--copper)" />
  </svg>
);
