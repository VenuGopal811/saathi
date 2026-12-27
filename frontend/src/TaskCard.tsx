import { useRef, useState } from 'react'
import { BACKEND, call, type Attempt, type Doc, type Step, type Task } from './api'
import Listen from './Listen'
import { Scene } from './Warli'

const SURE = 0.8 // below this, ask the user to check what Sarvam Vision read

const DOC_LABELS: [keyof Omit<Doc, 'confidence'>, string][] = [
  ['biller', 'Biller'],
  ['amount', 'Amount'],
  ['due_date', 'Last date'],
  ['account_no', 'Account no.'],
]

const showDate = (iso: string) =>
  new Date(`${iso}T00:00`).toLocaleDateString('en-IN', {
    weekday: 'short',
    day: 'numeric',
    month: 'short',
  })

type Props = {
  task: Task
  open: boolean
  busy: boolean
  onChange: () => Promise<void>
  /** Leads through the task in a live talk, on the website it needs. */
  onStart: (task: Task) => void
  onPhoto: (photo: File, task: Task) => void
  isSaying: (text: string) => boolean
  /** Says the text, or stops if it is being said. */
  onSpeak: (text: string, language: string) => void
  attempt: Attempt
}

export default function TaskCard(props: Props) {
  const { task, open, busy, onChange, onStart, onPhoto, isSaying, onSpeak, attempt } = props
  const camera = useRef<HTMLInputElement>(null)
  const draftBox = useRef<HTMLDivElement>(null)
  const [copied, setCopied] = useState(false)
  const { doc, draft, lookup } = task
  const next = task.steps.find((step) => !step.done)

  const save = (method: string, url: string, body?: object) =>
    attempt(async () => {
      await call(method, url, body)
      await onChange()
    })

  function start(step: Step) {
    if (step.action === 'draft' && draft) draftBox.current!.focus()
    else onStart(task)
  }

  /** The browser saves or opens the calendar file, and this page stays. */
  const remind = () =>
    attempt(async () => {
      const file = await (await call('POST', `/tasks/${task.id}/calendar`)).json()
      location.assign(new URL(file, BACKEND))
    })

  /** If this fails, starting the task looks again, and says so. */
  function findSites() {
    if (lookup && !lookup.sites) call('POST', `/tasks/${task.id}/sites`).then(onChange, () => {})
  }

  return (
    <details
      className="task"
      open={open}
      data-done={task.status === 'done'}
      onToggle={(event) => event.currentTarget.open && findSites()}
    >
      <summary>
        <Scene of={task.category} />
        <span lang={task.title_lang}>{task.title}</span>
        <small>
          {task.status === 'done' ? 'Done' : task.due_date ? showDate(task.due_date) : 'No date'}
        </small>
      </summary>

      <ol lang={task.title_lang}>
        {task.steps.map((step) => (
          <li key={step.id}>
            <label>
              <input
                type="checkbox"
                checked={step.done}
                onChange={() => save('PATCH', `/steps/${step.id}`, { done: !step.done })}
              />
              {step.text}
            </label>
            {step === next && task.status === 'pending' && (
              <button className="start" lang="en" disabled={busy} onClick={() => start(step)}>
                Start now
              </button>
            )}
          </li>
        ))}
      </ol>
      <input
        ref={camera}
        type="file"
        accept="image/jpeg,image/png"
        capture="environment"
        hidden
        onChange={(event) => {
          const photo = event.target.files?.[0]
          event.target.value = ''
          if (photo) onPhoto(photo, task)
        }}
      />

      {lookup?.sites && !lookup.question && lookup.sites.length > 0 && (
        <section className="sites">
          <h3>Where to do this</h3>
          <ul>
            {lookup.sites.map((site) => (
              <li key={site.name}>
                <p>
                  <strong>{site.name}</strong> {new URL(site.address).host.replace('www.', '')}
                  {site.what && (
                    <>
                      <br />
                      <span lang={task.title_lang}>{site.what}</span>
                    </>
                  )}
                </p>
                <div className="actions">
                  <a href={site.address} target="_blank" rel="noreferrer">
                    Open
                  </a>
                  {site.phone && (
                    <a href={`tel:${site.phone.replace(' ', '')}`}>Call {site.phone}</a>
                  )}
                </div>
              </li>
            ))}
          </ul>
        </section>
      )}

      {doc && (
        <dl>
          {DOC_LABELS.map(([name, label]) => (
            <div key={name}>
              <dt>{label}</dt>
              <dd>
                {doc[name] === null
                  ? 'Not found'
                  : name === 'amount'
                    ? `₹${doc.amount!.toLocaleString('en-IN')}`
                    : name === 'due_date'
                      ? showDate(doc.due_date!)
                      : doc[name]}
                {doc[name] !== null && (doc.confidence[name] ?? 0) < SURE && (
                  <mark>Please check</mark>
                )}
              </dd>
            </div>
          ))}
        </dl>
      )}

      {draft && (
        <div className="draft" ref={draftBox} tabIndex={-1}>
          <p lang={draft.lang}>{draft.body}</p>
          <div className="actions">
            <button
              onClick={() =>
                attempt(async () => {
                  await navigator.clipboard.writeText(draft.body)
                  setCopied(true)
                  setTimeout(() => setCopied(false), 2000)
                })
              }
            >
              {copied ? 'Copied' : 'Copy'}
            </button>
            {'share' in navigator && (
              // Closing the share sheet rejects too, and that is not an error.
              <button onClick={() => navigator.share({ text: draft.body }).catch(() => {})}>
                Share
              </button>
            )}
            {draft.kind === 'casual' && draft.lang !== 'en-IN' && (
              <button
                onClick={() =>
                  save('POST', '/draft', {
                    draft_id: draft.id,
                    lang: draft.lang,
                    script: draft.script === 'roman' ? 'native' : 'roman',
                  })
                }
              >
                {draft.script === 'roman' ? 'Own script' : 'Roman script'}
              </button>
            )}
            {task.title_lang !== 'en-IN' && draft.lang === 'en-IN' && (
              <button
                onClick={() =>
                  save('POST', '/draft', { draft_id: draft.id, lang: task.title_lang })
                }
              >
                Translate
              </button>
            )}
            <Listen
              on={isSaying(draft.body)}
              busy={busy}
              onClick={() => onSpeak(draft.body, draft.lang)}
            />
          </div>
        </div>
      )}

      <div className="actions">
        {task.category === 'bill' && (
          <button disabled={busy} onClick={() => camera.current!.click()}>
            Photograph the bill
          </button>
        )}
        {task.status === 'pending' && <button onClick={remind}>Add to calendar</button>}
        <button
          onClick={() =>
            save('PATCH', `/tasks/${task.id}`, {
              status: task.status === 'done' ? 'pending' : 'done',
            })
          }
        >
          {task.status === 'done' ? 'Not done yet' : 'Mark done'}
        </button>
        <button
          onClick={() => {
            if (confirm(`Delete "${task.title}"?`)) void save('DELETE', `/tasks/${task.id}`)
          }}
        >
          Delete
        </button>
      </div>
    </details>
  )
}
