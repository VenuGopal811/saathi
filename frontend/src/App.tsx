import { useEffect, useState } from 'react'
import { call, LANGUAGES, leave, signedIn, type Me } from './api'
import Home from './Home'
import Login from './Login'
import { Mark, Village } from './Warli'

const TEXT_SIZES: [string, string, string][] = [
  ['A-', 'Smaller text', '93.75%'],
  ['A', 'Normal text', '100%'],
  ['A+', 'Larger text', '118.75%'],
]

const getMe = async (): Promise<Me> => (await call('GET', '/account')).json()

export default function App() {
  const [me, setMe] = useState<Me | null>(null)
  const [message, setMessage] = useState('')

  async function attempt(work: () => Promise<void>) {
    setMessage('')
    try {
      await work()
    } catch (error) {
      setMessage((error as Error).message)
    }
  }

  useEffect(() => {
    if (signedIn()) getMe().then(setMe, (error) => setMessage(error.message))
  }, [])

  // Each new screen starts at its top, wherever the one before was left.
  useEffect(() => void scrollTo(0, 0), [me])

  const pick = (language: string) =>
    attempt(async () => setMe(await (await call('PATCH', '/account', { language })).json()))

  const signOut = () => attempt(async () => void (await call('POST', '/account/logout'), leave()))

  function page() {
    if (!signedIn()) return <Login attempt={attempt} onDone={async () => setMe(await getMe())} />
    if (!me) return <main id="main" />
    if (me.language) return <Home guest={me.guest} attempt={attempt} setMessage={setMessage} />
    return (
      <main id="main">
        <div className="wall">
          <section className="said">
            <p className="hint">Which language should Saathi speak with you?</p>
            <p className="pitch">
              You can talk in any Indian language. Saathi answers in the one you pick here. You can
              change it at the top of the page.
            </p>
          </section>
          <section className="languages" aria-label="Languages">
            {LANGUAGES.map(([code, name]) => (
              <button key={code} lang={code} onClick={() => pick(code)}>
                {name}
              </button>
            ))}
          </section>
          <Village />
        </div>
      </main>
    )
  }

  return (
    <>
      <div className="strip">
        <a href="#main">Skip to main content</a>
        <span role="group" aria-label="Text size">
          {TEXT_SIZES.map(([label, name, size]) => (
            <button
              key={label}
              aria-label={name}
              onClick={() => void (document.documentElement.style.fontSize = size)}
            >
              {label}
            </button>
          ))}
        </span>
      </div>

      <header>
        <Mark />
        <div>
          <h1>
            <span lang="hi">साथी</span> Saathi
          </h1>
          <p>Your companion for pending work</p>
        </div>
        {me && (
          <div className="account">
            <span>{me.guest ? 'Guest' : me.email}</span>
            {me.language && (
              <select
                aria-label="Language Saathi speaks"
                value={me.language}
                onChange={(event) => pick(event.target.value)}
              >
                {LANGUAGES.map(([code, name]) => (
                  <option key={code} value={code} lang={code}>
                    {name}
                  </option>
                ))}
              </select>
            )}
            <button onClick={signOut}>{me.guest ? 'Leave' : 'Sign out'}</button>
          </div>
        )}
      </header>

      {page()}

      <p className="message" role="status">
        {message}
      </p>
      <footer>
        <p>Drawings inspired by the painting of the Warli people of Maharashtra.</p>
      </footer>
    </>
  )
}
