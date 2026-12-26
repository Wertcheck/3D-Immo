/** Eigene Linien-Icons, 24er Raster. */
const PATHS = {
  back: 'M15 5l-7 7 7 7', plus: 'M12 5v14M5 12h14', close: 'M6 6l12 12M18 6L6 18', check: 'M5 12.5l4.5 4.5L19 7.5',
  undo: 'M9 7L4 12l5 5M4 12h10a5 5 0 010 10h-2', redo: 'M15 7l5 5-5 5M20 12H10a5 5 0 000 10h2',
  trash: 'M5 7h14M10 7V4h4v3M7 7l1 13h8l1-13M10 11v5M14 11v5', more: 'M12 5.5v.01M12 12v.01M12 18.5v.01',
  select: 'M6 4l12 8-5.5 1L10 19z', wall: 'M4 6h16M4 12h16M4 18h16M9 6v6M15 12v6M9 18v2M15 4v2',
  door: 'M5 20V5h2M7 5a13 13 0 0112 15H5', window: 'M4 9h16v6H4zM4 12h16', passage: 'M6 20V6h12v14M3 20h3M18 20h3',
  room: 'M5 5h14v14H5zM9 12h6', box: 'M12 4l8 4v8l-8 4-8-4V8zM4 8l8 4 8-4M12 12v8',
  ruler: 'M4 15L15 4l5 5L9 20zM8 11l2 2M11 8l2 2M14 5l2 2', scale: 'M4 7v10M20 7v10M4 12h16M7 9l-3 3 3 3M17 9l3 3-3 3',
  image: 'M4 5h16v14H4zM4 16l5-5 4 4 3-3 4 4M15 9v.01', list: 'M9 6h11M9 12h11M9 18h11M4 6v.01M4 12v.01M4 18v.01',
  fit: 'M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5', zoomIn: 'M11 5a6 6 0 100 12 6 6 0 000-12zM15.5 15.5L20 20M11 8v6M8 11h6',
  zoomOut: 'M11 5a6 6 0 100 12 6 6 0 000-12zM15.5 15.5L20 20M8 11h6', walk: 'M12 4a1.6 1.6 0 100 3.2A1.6 1.6 0 0012 4zM12 9v6M12 10l4 3M12 10l-3 3M12 15l3 5M12 15l-3 5',
  orbit: 'M12 9a3 3 0 100 6 3 3 0 000-6zM4 12c0-2 3.6-4 8-4s8 2 8 4-3.6 4-8 4-8-2-8-4z', sun: 'M12 8a4 4 0 100 8 4 4 0 000-8zM12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6L7 7M17 17l1.4 1.4M18.4 5.6L17 7M7 17l-1.4 1.4',
  moon: 'M19 14a7.5 7.5 0 01-9-9 7.5 7.5 0 109 9z', lock: 'M6 11h12v9H6zM8.5 11V8a3.5 3.5 0 017 0v3', unlock: 'M6 11h12v9H6zM8.5 11V8a3.5 3.5 0 016.8-1.2',
  rotate: 'M19 12a7 7 0 11-2-5M19 4v4h-4', copy: 'M9 9h10v11H9zM5 15V4h10', download: 'M12 4v11M7.5 11l4.5 4.5 4.5-4.5M5 20h14',
  share: 'M12 15V4M8 7.5L12 4l4 3.5M6 11H5v9h14v-9h-1', users: 'M9 5a3 3 0 100 6 3 3 0 000-6zM3 19c0-3 2.7-5 6-5s6 2 6 5M16 5.5a3 3 0 010 5M17 14.3c2.400.6 4 2.300 4 4.700',
  house: 'M4 11l8-7 8 7M6 10v10h12V10M10 20v-5h4v5', folder: 'M4 6h6l2 2h8v11H4z', upload: 'M12 16V5M7.5 9L12 4.500 16.500 9M5 20h14',
  warn: 'M12 4l9 16H3zM12 10v4M12 17v.01', info: 'M12 4a8 8 0 100 16 8 8 0 000-16zM12 11v5M12 8v.01', spark: 'M12 4l1.800 5.200L19 11l-5.200 1.800L12 18l-1.800-5.200L5 11l5.200-1.800z',
  sofa: 'M5 12V8a2 2 0 012-2h10a2 2 0 012 2v4M3 12h3v4h12v-4h3v6H3zM5 18v2M19 18v2', palette: 'M12 4a8 8 0 100 16c1.500 0 2-1 1.500-2-.6-1.400.4-2.500 1.800-2.500H18c1.500 0 2-1.500 2-3.500 0-4.500-3.600-8-8-8zM8 11v.01M11 8v.01M15 8.500v.01',
  lamp: 'M8 4h8l3 8H5zM12 12v7M8 20h8', euro: 'M17 7a6 6 0 100 10M4 10.500h9M4 13.500h9', user: 'M12 4a4 4 0 100 8 4 4 0 000-8zM5 20c0-3.500 3-6 7-6s7 2.500 7 6',
  layers: 'M12 4l8 4.500-8 4.500-8-4.500zM4 13l8 4.500 8-4.500', compare: 'M12 4v16M4 7h5v10H4zM15 7h5v10h-5z', chevron: 'M8 10l4 4 4-4', eye: 'M3 12c2-4 5.500-6 9-6s7 2 9 6c-2 4-5.500 6-9 6s-7-2-9-6zM12 9.500a2.500 2.500 0 100 5 2.500 2.500 0 000-5z',
} as const
export type IconName = keyof typeof PATHS

export const Icon = ({ name, size = 20 }: { name: IconName; size?: number }) => (
  <svg className="icon" width={size} height={size} viewBox="0 0 24 24" aria-hidden="true" focusable="false">
    <path d={PATHS[name]} />
  </svg>
)
