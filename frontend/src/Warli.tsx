// Stick figures after Warli painting: a circle, two triangles and thin limbs.

type Point = [number, number]

type FigureProps = {
  x?: number
  y?: number
  turn?: number
  size?: number
  /** Elbow and hand of each arm, measured from the point between the feet. */
  arms?: [Point, Point][]
  /** Knee and foot of each leg. */
  legs?: [Point, Point][]
  bun?: boolean
}

const STANDING: [Point, Point][] = [
  [
    [-5, -11],
    [-6, 0],
  ],
  [
    [5, -11],
    [6, 0],
  ],
]
const WALKING: [Point, Point][] = [
  [
    [-3, -11],
    [-11, -1],
  ],
  [
    [7, -12],
    [10, 0],
  ],
]
const RESTING: [Point, Point][] = [
  [
    [-14, -34],
    [-11, -24],
  ],
  [
    [14, -34],
    [11, -24],
  ],
]
const LINKED: [Point, Point][] = [
  [
    [-17, -33],
    [-25, -39],
  ],
  [
    [17, -33],
    [25, -39],
  ],
]

const line = (...points: Point[]) => 'M' + points.map((point) => point.join(' ')).join('L')

function Figure({
  x = 0,
  y = 0,
  turn = 0,
  size = 1,
  arms = RESTING,
  legs = STANDING,
  bun,
}: FigureProps) {
  return (
    <g transform={`translate(${x} ${y}) rotate(${turn}) scale(${size})`}>
      <circle className="fill" cx="0" cy="-51" r="4.6" />
      {bun && <circle className="fill" cx="-5.5" cy="-54" r="2.4" />}
      <path className="fill" d="M-9 -43H9L0 -29ZM0 -32L7 -20H-7Z" />
      <path
        d={[
          line([0, -47], [0, -42]),
          ...arms.map(([elbow, hand], i) => line([i ? 8 : -8, -42], elbow, hand)),
          ...legs.map(([knee, foot], i) => line([i ? 4 : -4, -20], knee, foot)),
        ].join('')}
      />
    </g>
  )
}

/** Two friends side by side: "saathi" means companion. */
export function Mark() {
  return (
    <svg className="warli mark" viewBox="-18 -60 62 62" aria-hidden="true">
      <Figure
        arms={[
          [
            [-14, -34],
            [-11, -24],
          ],
          [
            [11, -33],
            [13, -25],
          ],
        ]}
      />
      <Figure
        x={26}
        bun
        arms={[
          [
            [-11, -33],
            [-13, -25],
          ],
          [
            [14, -34],
            [11, -24],
          ],
        ]}
      />
    </svg>
  )
}

/** Two palms pressed together, with bangles, below a sun of rice paste strokes. */
export function Namaste() {
  return (
    <svg className="warli namaste" viewBox="-80 -102 160 158" aria-hidden="true">
      {Array.from({ length: 13 }, (_, i) => (
        <path key={i} d="M0 -84V-96" transform={`rotate(${(i - 6) * 15} 0 -18)`} />
      ))}
      {[1, -1].map((side) => (
        <g key={side} transform={`scale(${side} 1)`}>
          <path
            className="fill"
            d="M1.5 -72C7 -72 9 -66 10 -58L16 -24C18 -12 19 -4 24 4L30 13L15 27L1.5 13Z"
          />
          <path className="line" d="M6 -58L9 -28M6.5 2C7 -8 10 -14 9 -28" />
          <path d="M34 17L18 32M38.500 21.500L22.500 36.500" />
          <path className="fill" d="M42 26L72 52H38L26 40Z" />
          <path className="line" d="M43 34L38 45L50 41L47 50L58 47" />
        </g>
      ))}
    </svg>
  )
}

const DANCERS = 15

/** The tarpa dance: dancers linked in a ring around the music, here the mic. */
export function Dance() {
  return (
    <svg className="warli dance" viewBox="-144 -144 288 288" aria-hidden="true">
      {Array.from({ length: DANCERS }, (_, i) => (
        <g key={i} className="dancer" style={{ animationDelay: `${(i / DANCERS) * 1.8}s` }}>
          <g transform={`rotate(${(i * 360) / DANCERS}) translate(0 -80)`}>
            <Figure arms={LINKED} legs={WALKING} bun={i % 2 === 0} />
          </g>
        </g>
      ))}
    </svg>
  )
}

function Palm({ x, height }: { x: number; height: number }) {
  const leaves: Point[] = [
    [-24, 8],
    [-22, -6],
    [-12, -16],
    [0, -20],
    [12, -16],
    [22, -6],
    [24, 8],
  ]
  return (
    <g transform={`translate(${x} ${100 - height})`}>
      <path d={`M0 0Q4 ${height / 2} 0 ${height}`} />
      {leaves.map(([a, b]) => (
        <path key={a} d={`M0 0Q${a / 2} ${b - 7} ${a} ${b}`} />
      ))}
    </g>
  )
}

function Hut({ x }: { x: number }) {
  return (
    <g transform={`translate(${x} 100)`}>
      <path d="M-30 0V-32M30 0V-32M-9 0V-22H9V0M-30 -32H30" />
      <path d="M-40 -28L0 -64L40 -28M-30 -37L-24 -32M-20 -46L-6 -32M-10 -55L12 -32M0 -64L30 -37" />
      <path d="M-24 -24L-14 -14M-24 -14L-14 -4M14 -24L24 -14M14 -14L24 -4" />
    </g>
  )
}

/** Someone still lying on a charpai, a friend pulling them up, then the chores getting done. */
export function Village() {
  return (
    <svg
      className="warli village"
      viewBox="0 0 1200 106"
      preserveAspectRatio="xMidYMax slice"
      aria-hidden="true"
    >
      <path d="M0 101H1200" />
      {/* sun */}
      <circle cx="70" cy="34" r="12" />
      <path d="M70 16V10M70 52V58M52 34H46M88 34H94M57 21L53 17M83 21L87 17M57 47L53 51M83 47L87 51" />
      <Hut x={170} />
      <Palm x={236} height={70} />
      {/* carrying water */}
      <Figure
        x={290}
        y={100}
        legs={WALKING}
        bun
        arms={[
          [
            [-16, -50],
            [-7, -61],
          ],
          [
            [16, -50],
            [7, -61],
          ],
        ]}
      />
      <path className="fill" d="M283 43H297L294 32H286Z" />
      <Figure
        x={336}
        y={100}
        legs={WALKING}
        bun
        arms={[
          [
            [-16, -50],
            [-7, -61],
          ],
          [
            [14, -34],
            [17, -25],
          ],
        ]}
      />
      <path className="fill" d="M329 43H343L340 32H332Z" />
      <Palm x={404} height={58} />
      {/* the charpai */}
      <path d="M452 100V76M536 100V76M448 81H540M460 81L468 88L476 81L484 88L492 81L500 88L508 81L516 88L524 81M452 88H536" />
      <Figure
        x={526}
        y={73}
        turn={-90}
        size={0.96}
        arms={[
          [
            [-14, -50],
            [-6, -57],
          ],
          [
            [8, -34],
            [8, -24],
          ],
        ]}
      />
      {/* the friend */}
      <Figure
        x={574}
        y={100}
        turn={6}
        arms={[
          [
            [-20, -40],
            [-32, -36],
          ],
          [
            [-14, -34],
            [-30, -30],
          ],
        ]}
        legs={WALKING}
      />
      {/* off with the papers */}
      <Figure
        x={650}
        y={100}
        legs={WALKING}
        arms={[
          [
            [-14, -34],
            [-10, -25],
          ],
          [
            [16, -38],
            [22, -47],
          ],
        ]}
      />
      <path d="M667 44H681V62H667ZM670 49H678M670 53H678M670 57H675" />
      {/* the queue at the counter */}
      <Figure x={732} y={100} bun />
      <Figure
        x={768}
        y={100}
        arms={[
          [
            [-14, -34],
            [-11, -24],
          ],
          [
            [17, -40],
            [28, -45],
          ],
        ]}
      />
      <path d="M802 100V42M868 100V42M794 42H876L866 28H804ZM802 64H868M802 64V70H868" />
      <Figure
        x={836}
        y={90}
        legs={[]}
        arms={[
          [
            [-14, -40],
            [-22, -46],
          ],
          [
            [14, -34],
            [11, -24],
          ],
        ]}
      />
      <Palm x={914} height={74} />
      {/* on the phone */}
      <Figure
        x={964}
        y={100}
        bun
        arms={[
          [
            [-14, -34],
            [-11, -24],
          ],
          [
            [17, -42],
            [7, -50],
          ],
        ]}
      />
      {/* done, so dance to the drum */}
      <Figure
        x={1026}
        y={100}
        arms={[
          [
            [-16, -36],
            [-8, -29],
          ],
          [
            [16, -36],
            [8, -29],
          ],
        ]}
        legs={WALKING}
      />
      <path className="fill" d="M1014 74V64L1026 67L1038 64V74L1026 71Z" />
      <Figure
        x={1076}
        y={100}
        arms={[
          [
            [-16, -50],
            [-13, -62],
          ],
          [
            [16, -50],
            [13, -62],
          ],
        ]}
        legs={WALKING}
        bun
      />
      <Figure
        x={1116}
        y={100}
        arms={[
          [
            [-16, -50],
            [-13, -62],
          ],
          [
            [16, -50],
            [13, -62],
          ],
        ]}
        legs={WALKING}
      />
      <Palm x={1168} height={64} />
    </svg>
  )
}

const PAPER = 'M13 -52H31V-28H13ZM17 -46H27M17 -41H27M17 -36H23'

const SCENES: Record<string, { prop: string; pose?: FigureProps }> = {
  bill: { prop: PAPER + 'M21 -33L27 -33' },
  document: { prop: PAPER },
  message: {
    prop: 'M12 -58H36V-43H22L17 -37V-43H12ZM17 -53H31M17 -48H27',
    pose: {
      arms: [
        [
          [-14, -34],
          [-11, -24],
        ],
        [
          [13, -36],
          [16, -30],
        ],
      ],
    },
  },
  errand: {
    prop: 'M11 -22H27L25 -6H13ZM14 -22Q19 -34 24 -22',
    pose: {
      arms: [
        [
          [-14, -34],
          [-16, -25],
        ],
        [
          [15, -34],
          [19, -27],
        ],
      ],
      legs: WALKING,
    },
  },
  health: {
    prop: 'M19 -54H27V-47H34V-39H27V-32H19V-39H12V-47H19Z',
    pose: {
      arms: [
        [
          [-14, -34],
          [-3, -36],
        ],
        [
          [13, -34],
          [10, -25],
        ],
      ],
    },
  },
  speak: {
    prop: 'M13 -55Q17 -51 13 -47M19 -59Q26 -51 19 -43M25 -63Q35 -51 25 -39',
    pose: {
      arms: [
        [
          [-14, -34],
          [-11, -24],
        ],
        [
          [12, -34],
          [10, -25],
        ],
      ],
    },
  },
  finish: {
    prop: 'M17 -28L23 -21L35 -38',
    pose: {
      arms: [
        [
          [-16, -50],
          [-13, -62],
        ],
        [
          [16, -50],
          [13, -62],
        ],
      ],
      legs: WALKING,
    },
  },
}

/** One small scene per kind of task. Unknown kinds get the figure alone. */
export function Scene({ of }: { of: string }) {
  const scene = SCENES[of]
  const holding: FigureProps = {
    arms: [
      [
        [-14, -34],
        [-11, -24],
      ],
      [
        [11, -34],
        [13, -31],
      ],
    ],
  }
  return (
    <svg
      className="warli scene"
      viewBox={scene ? '-20 -66 58 68' : '-29 -66 58 68'}
      aria-hidden="true"
    >
      <Figure {...(scene ? (scene.pose ?? holding) : {})} />
      {scene && <path d={scene.prop} />}
    </svg>
  )
}
