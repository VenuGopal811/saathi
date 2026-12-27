import { createPortal } from 'react-dom'
import type { Talk } from './talk'
import { Dance } from './Warli'

const LABELS: Record<Talk['status'], string> = {
  listening: 'Listening',
  hearing: 'I hear you',
  working: 'One moment',
  speaking: 'Speaking',
}

/** The live talk on the page, or in the small window, and its question in the new tab. */
export default function Guide(talk: Talk) {
  const { task, status, hasMic, heard, said, language, problem, tab, small, isOpen } = talk
  const { take, onOpen, stop } = talk
  const { lookup, steps } = task
  const site = lookup?.sites?.[0]
  const at = steps.findIndex((step) => !step.done)
  const label =
    status === 'listening' && !hasMic
      ? 'The mic is off. Tap instead.'
      : status === 'listening' && lookup?.question
        ? 'Say it, or tap it here'
        : LABELS[status]

  const state = (
    <p className="state" role="status">
      {problem || label}
    </p>
  )
  const choices = lookup?.question && (
    <div className="languages">
      {lookup.sites!.map(({ name }) => (
        <button key={name} onClick={() => take({ choice: name })}>
          {name}
        </button>
      ))}
      <button onClick={() => take({ choice: 'other' })}>Mine is not here</button>
    </div>
  )

  const panel = (
    <section className="guide" data-status={status} aria-label="Live talk with Saathi">
      <Dance />
      <div>
        {state}
        {heard && <p className="heard">You: {heard}</p>}
        <p className="words" lang={language}>
          {said}
        </p>
      </div>
      {!tab && choices}
      {!lookup?.question && at >= 0 && (
        <p className="now">
          Step {at + 1} of {steps.length}: <span lang={task.title_lang}>{steps[at].text}</span>
        </p>
      )}
      <div className="actions">
        {!lookup?.question && site && (
          <a
            className={isOpen ? '' : 'start'}
            href={site.address}
            target="_blank"
            rel="noreferrer"
            onClick={onOpen}
          >
            Open {site.name}
          </a>
        )}
        {!lookup?.question && at >= 0 && (
          <button
            className={site && !isOpen ? '' : 'start'}
            onClick={() => take({ event: 'next' })}
          >
            Done, next step
          </button>
        )}
        <button onClick={stop}>Stop</button>
      </div>
      {hasMic && <small>The mic is on until you stop. Never say a PIN or OTP aloud.</small>}
    </section>
  )

  return (
    <>
      {tab &&
        createPortal(
          <main className="ask">
            <p className="hint" lang={lookup?.question ? language : 'en'}>
              {lookup?.question ?? 'Finding the right website'}
            </p>
            {state}
            {choices}
          </main>,
          tab,
        )}
      {small ? createPortal(panel, small) : panel}
    </>
  )
}
