const paths = {
  alert: 'M12 8v5M12 16.5v.01M12 3.5l9 16H3l9-16z',
  back: 'M19 12H5M11 6l-6 6 6 6',
  bin: 'M5 7h14M10 7V4h4v3M7 7l1 13h8l1-13',
  cart: 'M3 4h2.5l2 11h10l2-8H6.5M9 19.5v.01M16 19.5v.01',
  check: 'M5 12.5l4.5 4.5L19 7.5',
  chef: 'M7 14a4 4 0 1 1 1-7.9 4.2 4.2 0 0 1 8 0A4 4 0 1 1 17 14v5H7v-5zM7 16.5h10',
  chevron: 'M6 9.5l6 6 6-6',
  clock: 'M12 7v5l3 2M12 3.5a8.5 8.5 0 1 0 0 17 8.5 8.5 0 0 0 0-17z',
  close: 'M6 6l12 12M18 6L6 18',
  cloud: 'M7 18h10a4 4 0 0 0 .6-7.95A5.8 5.8 0 0 0 6.5 9.6 4.2 4.2 0 0 0 7 18z',
  copy: 'M9 9h10v10H9zM5 15V5h10',
  down: 'M12 5v14M6 13l6 6 6-6',
  edit: 'M4 20h4L19 9l-4-4L4 16v4zM13.5 6.5l4 4',
  exit: 'M10 5H5v14h5M14 8l4 4-4 4M18 12H9',
  group: 'M9 11a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM3.5 19a5.5 5.5 0 0 1 11 0M16 5.4a3 3 0 0 1 0 5.2M17 13.8a5.5 5.5 0 0 1 3.5 5.2',
  heart: 'M12 19.5C6 15.5 3.5 12.4 3.5 9A4.3 4.3 0 0 1 12 7.6a4.3 4.3 0 0 1 8.5 1.4c0 3.4-2.5 6.5-8.5 10.5z',
  menu: 'M4 7h16M4 12h16M4 17h16',
  mic: 'M12 3a3 3 0 0 0-3 3v5a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3zM5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21',
  minus: 'M6 12h12',
  moon: 'M19.5 14.5A8 8 0 0 1 9.5 4.5a8 8 0 1 0 10 10z',
  pin: 'M12 21s6.5-5.7 6.5-11a6.5 6.5 0 1 0-13 0c0 5.3 6.5 11 6.5 11zM12 12.3a2.3 2.3 0 1 0 0-4.6 2.3 2.3 0 0 0 0 4.6z',
  plus: 'M12 5v14M5 12h14',
  retry: 'M4 12a8 8 0 1 0 2.5-5.8M4 4v5h5',
  rewind: 'M9 7L4 12l5 5M4 12h10a6 6 0 0 1 6 6v1',
  screen: 'M4 5h16v11H4zM9 20h6M12 16v4',
  search: 'M11 4.5a6.5 6.5 0 1 0 0 13 6.5 6.5 0 0 0 0-13zM16 16l4 4',
  send: 'M12 19V5M6 11l6-6 6 6',
  shield: 'M12 3.5l7 2.5v5.5c0 4.3-2.8 7.3-7 9-4.2-1.7-7-4.7-7-9V6l7-2.5zM9 12l2.2 2.2L15.2 10',
  sound: 'M4 10v4h4l5 4V6L8 10H4zM16.5 9a4 4 0 0 1 0 6',
  stop: 'M7 7h10v10H7z',
  sun: 'M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM12 2.5v2M12 19.5v2M4.5 12h-2M21.5 12h-2M5.3 5.3l1.4 1.4M17.3 17.3l1.4 1.4M18.7 5.3l-1.4 1.4M6.7 17.3l-1.4 1.4',
  user: 'M12 11.5a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4.5 20.5a7.5 7.5 0 0 1 15 0',
  wave: 'M4 10v4M8 7v10M12 4v16M16 8v8M20 10.5v3',
}
export type IconName = keyof typeof paths

export function Icon({ name, size = 18 }: { name: IconName; size?: number }) {
  return (
    <svg aria-hidden="true" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor"
      strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d={paths[name]} /></svg>
  )
}
