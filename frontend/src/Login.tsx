import { useEffect, useEffectEvent, useRef, useState, type SubmitEvent } from 'react'
import { call, type Attempt } from './api'
import { Village } from './Warli'

declare const google: {
  accounts: {
    id: {
      initialize(options: {
        client_id: string
        callback: (answer: { credential: string }) => void
      }): void
      renderButton(place: HTMLElement, look: Record<string, string>): void
    }
  }
}

type Props = { attempt: Attempt; onDone: () => Promise<void> }

export default function Login({ attempt, onDone }: Props) {
  const [busy, setBusy] = useState(false)
  const [shown, setShown] = useState(false)
  const googleButton = useRef<HTMLDivElement>(null)

  async function enter(way: string, proof: object) {
    setBusy(true)
    await attempt(async () => {
      const { token } = await (await call('POST', `/account/${way}`, proof)).json()
      localStorage.token = token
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
      google.accounts.id.initialize({ client_id, callback: (proof) => enter('google', proof) })
      google.accounts.id.renderButton(googleButton.current!, {
        size: 'large',
        text: 'continue_with',
        width: '280',
      })
    }
    document.head.append(script)
  })

  useEffect(() => void showGoogle().catch(() => {}), []) // without it, email still works

  function submit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const way = (event.nativeEvent.submitter as HTMLButtonElement).value
    void enter(way, { email: form.get('email'), password: form.get('password') })
  }

  return (
    <main id="main">
      <div className="wall">
        <section className="said">
          <p className="hint">Say the chore you keep putting off.</p>
          <p className="pitch">
            Saathi listens in your language, breaks it into small steps, and writes the message or
            reads the bill for you.
          </p>
        </section>
        <form className="login" onSubmit={submit}>
          <h2>Log in</h2>
          <label>
            Email
            <input name="email" type="email" autoComplete="email" maxLength={254} required />
          </label>
          <label>
            Password
            <input
              name="password"
              type={shown ? 'text' : 'password'}
              autoComplete="current-password"
              minLength={8}
              maxLength={128}
              aria-describedby="rule"
              required
            />
          </label>
          <small id="rule">
            At least 8 characters. Saathi cannot reset it yet, so keep it safe.
          </small>
          <label className="show">
            <input type="checkbox" checked={shown} onChange={() => setShown(!shown)} />
            Show password
          </label>
          <div className="actions">
            <button className="start" value="login" disabled={busy}>
              Log in
            </button>
            <button value="signup" disabled={busy}>
              Create an account
            </button>
          </div>
          <div ref={googleButton} />
        </form>
        <Village />
      </div>
    </main>
  )
}
