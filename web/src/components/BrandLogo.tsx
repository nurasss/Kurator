export function BrandLogo({ size = 26 }: { size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 32 32"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      aria-hidden="true"
    >
      <rect x="2" y="2" width="28" height="28" rx="6" fill="currentColor" fillOpacity="0.06" stroke="currentColor" strokeWidth="1.75" />
      <circle cx="8.5" cy="9.5" r="2" fill="currentColor" opacity="0.55" />
      <circle cx="8.5" cy="16" r="2" fill="currentColor" opacity="0.55" />
      <circle cx="8.5" cy="22.5" r="2" fill="currentColor" opacity="0.55" />
      <path d="M11 9.5L18.5 16M11 16H18.5M11 22.5L18.5 16" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
      <rect x="19" y="12" width="7" height="8" rx="2" fill="#C84B24" />
    </svg>
  );
}
