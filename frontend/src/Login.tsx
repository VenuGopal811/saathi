import { useEffect, useEffectEvent, useRef, useState, type SubmitEvent } from 'react'
import { call, type Attempt } from './api'
import { Namaste, Village } from './Warli'

declare const google: {
  accounts: {
    id: {
      initialize(options: {
        client_id: string
        callback: (answer: { credential: string }) => void
      }): void
      renderButton(place: HTMLElement, look: Record<string, string | number>): void
    }
  }
}

type Props = { attempt: Attempt; onDone: () => Promise<void> }

/** The first page, where people sign up, and at #sign-in the one for those who have an account. */
export default function Login({ attempt, onDone }: Props) {
  const [isNew, setIsNew] = useState(location.hash !== '#sign-in')
  const [busy, setBusy] = useState(false)
  const [shown, setShown] = useState(false)
  const [hasGoogle, setHasGoogle] = useState(false)
  const googleButton = useRef<HTMLDivElement>(null)

  const turnPage = useEffectEvent(() => {
    if (location.hash === '#main') return // the link that skips to the content
    void attempt(async () => setIsNew(location.hash !== '#sign-in')) // also clears the last problem
    scrollTo(0, 0)
  })
  useEffect(() => {
    const listener = () => turnPage()
    window.addEventListener('hashchange', listener)
    return () => window.removeEventListener('hashchange', listener)
  }, [])

  async function enter(way: 'signup' | 'login' | 'google' | 'guest', proof?: object) {
    setBusy(true)
    await attempt(async () => {
      const { token } = await (await call('POST', `/account/${way}`, proof)).json()
      ;(way === 'guest' ? sessionStorage : localStorage).token = token
      await onDone()
    })
    setBusy(false)
  }

  /** Google draws its own button. There is none until the server has a Google client id. */
  const showGoogle = useEffectEvent(async () => {
    const { client_id } = await (await call('GET', '/account/google')).json()
    if (!client_id) return
    const script = document.createElement('script')
    script.src = 'https://accounts.google.com/gsi/client'
    script.onload = () => {
      const place = googleButton.current
      if (!place) return // they are in already
      google.accounts.id.initialize({ client_id, callback: (proof) => enter('google', proof) })
      google.accounts.id.renderButton(place, {
        size: 'large',
        text: 'continue_with',
        width: Math.min(400, place.clientWidth), // the widest that Google draws
      })
      setHasGoogle(true)
    }
    document.head.append(script)
  })

  useEffect(() => void showGoogle().catch(() => {}), []) // without it, email still works

  function submit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const proof = { email: form.get('email'), password: form.get('password') }
    void enter(isNew ? 'signup' : 'login', proof)
  }

  return (
    <main id="main">
      <div className="wall">
        <section className="said welcome">
          <Namaste />
          <p className="hint">
            <span lang="hi">नमस्ते</span> Namaste
          </p>
          <p className="pitch">
            Say the chore you keep putting off, in your own language. Saathi breaks it into small
            steps and stays with you till it is done.
          </p>
          <div className="actions">
            <button disabled={busy} onClick={() => enter('guest')}>
              Try it as a guest
            </button>
          </div>
          <p>No account needed. Your chores are deleted when you leave, or after 3 hours.</p>
        </section>
        <section className="login" data-new={isNew}>
          <h2>{isNew ? 'Sign up' : 'Sign in'}</h2>
          <p>
            {isNew ? 'Already have an account? ' : 'New to Saathi? '}
            <a href={isNew ? '#sign-in' : '#sign-up'}>{isNew ? 'Sign in' : 'Sign up'}</a>
          </p>
          <form onSubmit={submit}>
            <label>
              Email
              <input name="email" type="email" autoComplete="email" maxLength={254} required />
            </label>
            <label htmlFor="password">Password</label>
            <div className="password">
              <input
                id="password"
                name="password"
                type={shown ? 'text' : 'password'}
                autoComplete={isNew ? 'new-password' : 'current-password'}
                minLength={8}
                maxLength={128}
                aria-describedby={isNew ? 'rule' : undefined}
                required
              />
              <button
                type="button"
                aria-label="Show password"
                aria-pressed={shown}
                onClick={() => setShown(!shown)}
              >
                {shown ? 'Hide' : 'Show'}
              </button>
            </div>
            {isNew && (
              <small id="rule">
                At least 8 characters. Saathi cannot reset it yet, so keep it safe.
              </small>
            )}
            <button className="start" disabled={busy}>
              {isNew ? 'Sign up' : 'Sign in'}
            </button>
          </form>
          {hasGoogle && <p className="or">or</p>}
          <div ref={googleButton} />
        </section>
        <Village />
      </div>
    </main>
  )
}
