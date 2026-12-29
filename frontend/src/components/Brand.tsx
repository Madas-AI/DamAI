/** Знак DәмAI: пиала, над которой пар складывается в завиток буквы «ә». Рисунок собственный. */
export function Logo({ size = 36 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 40 40" aria-hidden="true">
      <rect width="40" height="40" rx="11" fill="#F7F3E8" />
      <path d="M8 21.500h24C32 28 27.500 32 20 32S8 28 8 21.500Z" fill="#14432F" />
      <path d="M11 24.500c1.600 0 1.600 1.600 3 1.600s1.500-1.600 3-1.600 1.500 1.600 3 1.600 1.500-1.600 3-1.600 1.500 1.600 3 1.600 1.400-1.600 3-1.600" fill="none" stroke="#F28A32" strokeWidth="1.500" strokeLinecap="round" />
      <path d="M15.700 10.200c1.200-2.600 4.700-3.400 7.100-1.500 2.700 2.200 2.200 6.700-.8 8.200-2.300 1.100-5.300.1-5.500-2.300-.1-1.600 1.300-2.400 2.900-2.300h4.300" fill="none" stroke="#F28A32" strokeWidth="2.400" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

export function Wordmark({ className = '' }: { className?: string }) {
  return <span className={`font-display text-[19px] font-semibold tracking-[-0.01em] ${className}`}>Dәм<span className="text-accent">AI</span></span>
}

/** Маскот Пиала: чайная чаша с казахским узором «қошқар мүйіз» (бараньи рога). */
export function Mascot({ className = '' }: { className?: string }) {
  const horn = (x: number) => (
    <g key={x} transform={`translate(${x} 0)`} fill="none" stroke="#F28A32" strokeWidth="4" strokeLinecap="round">
      <path d="M0 168v-11c0-9-6-14-12-14-7 0-10 5-9 9 1 5 8 5 9 0" />
      <path d="M0 157c0-9 6-14 12-14 7 0 10 5 9 9-1 5-8 5-9 0" />
    </g>
  )
  return (
    <svg className={className} viewBox="0 0 320 232" role="img" aria-label="Пиала">
      <ellipse cx="160" cy="211" rx="118" ry="13" fill="var(--c-line)" />
      <g className="steam" fill="none" stroke="var(--c-accent)" strokeLinecap="round">
        <path d="M143 27c6-13 24-17 36-7 13 11 11 33-4 41-12 6-27 1-28-11-1-8 6-13 15-12h22" strokeWidth="9" strokeLinejoin="round" />
        <path d="M108 66c-8-8-7-17 0-24s7-14 1-20" strokeWidth="6" opacity=".45" />
        <path d="M213 66c8-8 7-17 0-24s-7-14-1-20" strokeWidth="6" opacity=".45" />
      </g>
      <path d="M122 190h76l5 15c1 4-2 6-5 6h-76c-3 0-6-2-5-6Z" fill="#C9BFA4" />
      <path d="M46 84h228c0 66-46 112-114 112S46 150 46 84Z" fill="#F7F1E1" />
      <path d="M198 189c44-15 76-54 76-105h-34c0 48-18 82-42 105Z" fill="#E3D9BF" />
      <path d="M59 132c18 40 54 64 101 64s83-24 101-64Z" fill="#14432F" />
      <path d="M198 189c29-10 51-31 63-57h-31c-7 22-18 42-32 57Z" fill="#0D3223" />
      <ellipse cx="160" cy="84" rx="114" ry="20" fill="#FFFBF0" />
      <ellipse cx="160" cy="85" rx="101" ry="14.500" fill="#A9541A" />
      <path d="M62 82c14-8 53-12 98-12 26 0 51 1 70 4-20 6-52 4-80 6-34 2-62 9-88 2Z" fill="#D97A2B" />
      <g fill="#14211B"><ellipse cx="128" cy="115" rx="6.500" ry="8" /><ellipse cx="192" cy="115" rx="6.500" ry="8" /></g>
      <g fill="#fff"><circle cx="130.500" cy="112" r="2.200" /><circle cx="194.500" cy="112" r="2.200" /></g>
      <path d="M149 118c4 7 18 7 22 0" fill="none" stroke="#14211B" strokeWidth="4" strokeLinecap="round" />
      <g fill="#F2A66B" opacity=".75"><ellipse cx="111" cy="124" rx="8" ry="4.500" /><ellipse cx="209" cy="124" rx="8" ry="4.500" /></g>
      <g transform="translate(0 6)">{[112, 160, 208].map(horn)}</g>
    </svg>
  )
}
