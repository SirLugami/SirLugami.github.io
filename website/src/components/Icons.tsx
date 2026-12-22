const PATHS = {
  search: 'M10.5 17a6.5 6.5 0 1 1 0-13 6.5 6.5 0 0 1 0 13ZM20 20l-4.9-4.9',
  upload: 'M12 15V4m0 0L7.5 8.5M12 4l4.5 4.5M4 15v3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-3',
  plus: 'M12 5v14M5 12h14',
  minus: 'M5 12h14',
  fit: 'M4 9V5a1 1 0 0 1 1-1h4M15 4h4a1 1 0 0 1 1 1v4M20 15v4a1 1 0 0 1-1 1h-4M9 20H5a1 1 0 0 1-1-1v-4',
  close: 'M6 6l12 12M18 6 6 18',
  sliders: 'M4 7h10M18 7h2M4 17h4M12 17h8M16 5v4M10 15v4',
  external: 'M14 4h6v6M20 4l-9 9M19 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1h5',
  target: 'M12 19a7 7 0 1 1 0-14 7 7 0 0 1 0 14ZM12 2v3M12 19v3M2 12h3M19 12h3',
  focus: 'M12 15a3 3 0 1 1 0-6 3 3 0 0 1 0 6ZM4 8V5a1 1 0 0 1 1-1h3M16 4h3a1 1 0 0 1 1 1v3M20 16v3a1 1 0 0 1-1 1h-3M8 20H5a1 1 0 0 1-1-1v-3',
  refresh: 'M20 11a8 8 0 1 0-.9 4.6M20 5v6h-6',
}

export function Icon({ name, size = 16 }: { name: keyof typeof PATHS; size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.8}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d={PATHS[name]} />
    </svg>
  )
}

export function Logo() {
  return (
    <svg width="26" height="26" viewBox="0 0 32 32" aria-hidden="true">
      <path d="M9 10l14 3M9 10l6 13M23 13l-8 10" stroke="#46536d" strokeWidth="2" />
      <circle cx="9" cy="10" r="4.5" fill="#f5c451" />
      <circle cx="23" cy="13" r="3.8" fill="#5b9dff" />
      <circle cx="15" cy="23" r="3.8" fill="#2fc6a5" />
    </svg>
  )
}
