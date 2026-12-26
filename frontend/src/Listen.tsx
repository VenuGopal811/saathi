type Props = { on: boolean; busy: boolean; onClick: () => void }

/** Plays something Saathi wrote, or stops it. */
export default function Listen({ on, busy, onClick }: Props) {
  return (
    // aria-disabled keeps the keyboard focus here while the sound loads, so Enter can stop it.
    <button
      className="listen"
      aria-live="off"
      aria-disabled={busy}
      onClick={() => busy || onClick()}
    >
      <svg viewBox="0 0 24 24" aria-hidden="true">
        <path d={on ? 'M5 5H19V19H5Z' : 'M7 4V20L20 12Z'} />
      </svg>
      {on ? 'Stop' : 'Listen'}
    </button>
  )
}
