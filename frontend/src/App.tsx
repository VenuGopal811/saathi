import { useEffect, useRef, useState } from 'react'
import { call, type AgentReply, type Task } from './api'
import TaskCard from './TaskCard'
import { Dance, Mark, Scene, Village } from './Warli'

const MAX_RECORDING_MS = 29_000 // Saaras accepts up to 30 s per call
const MIN_RECORDING_MS = 400

type Status = 'idle' | 'opening' | 'listening' | 'working' | 'speaking'

const LABELS: Record<Status, string> = {
  idle: 'Hold and speak',
  opening: 'Opening the mic',
  listening: 'Listening. Let go when done.',
  working: 'Working on it',
  speaking: 'Speaking',
}

const TEXT_SIZES: [string, string, string][] = [
  ['A-', 'Smaller text', '93.75%'],
  ['A', 'Normal text', '100%'],
  ['A+', 'Larger text', '118.75%'],
]

const HOW: [string, string][] = [
  ['speak', 'Say one chore in your own language.'],
  ['document', 'Saathi writes the small steps, the message or the bill details.'],
  ['finish', 'You do the last step. Saathi never sends or pays for you.'],
]

export default function App() {
  const [status, setStatus] = useState<Status>('idle')
  const [transcript, setTranscript] = useState('')
  const [reply, setReply] = useState<AgentReply | null>(null)
  const [language, setLanguage] = useState('hi-IN')
  const [tasks, setTasks] = useState<Task[]>([])
  const [message, setMessage] = useState('')
  const [canReplay, setCanReplay] = useState(false)

  const busy = status !== 'idle' && status !== 'speaking'
  const held = useRef(false)
  const recorder = useRef<MediaRecorder | null>(null)
  const player = useRef<HTMLAudioElement>(null)
  const camera = useRef<HTMLInputElement>(null)

  function release() {
    held.current = false
    if (recorder.current?.state === 'recording') recorder.current.stop()
  }

  // Letting go outside the button or switching apps must also stop the mic.
  useEffect(() => {
    window.addEventListener('pointerup', release)
    window.addEventListener('pointercancel', release)
    window.addEventListener('blur', release)
    return () => {
      window.removeEventListener('pointerup', release)
      window.removeEventListener('pointercancel', release)
      window.removeEventListener('blur', release)
    }
  }, [])

  const refresh = async () => setTasks(await (await call('GET', '/tasks')).json())

  useEffect(() => void attempt(refresh), [])

  /** Runs some work and shows the person what went wrong if it fails. */
  async function attempt(work: () => Promise<void>) {
    setMessage('')
    try {
      await work()
    } catch (error) {
      // A failed tap on a task must not hide that the mic is still on.
      setStatus((now) => (now === 'opening' || now === 'listening' ? now : 'idle'))
      setMessage((error as Error).message)
    }
  }

  async function hold() {
    if (held.current || busy) return
    held.current = true
    player.current!.pause()
    setMessage('')
    setStatus('opening')

    let stream: MediaStream
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true })
    } catch {
      held.current = false
      setStatus('idle')
      setMessage('Saathi needs the microphone. Allow it in the browser, then try again.')
      return
    }
    const closeMic = () => stream.getTracks().forEach((track) => track.stop())
    if (!held.current) {
      closeMic()
      setStatus('idle')
      setMessage('The mic is ready. Hold the button while you speak.')
      return
    }

    const chunks: Blob[] = []
    const rec = new MediaRecorder(stream)
    recorder.current = rec
    const startedAt = Date.now()
    const limit = setTimeout(release, MAX_RECORDING_MS)
    rec.ondataavailable = (event) => chunks.push(event.data)
    rec.onstop = () => {
      clearTimeout(limit)
      closeMic()
      if (Date.now() - startedAt < MIN_RECORDING_MS) {
        setStatus('idle')
        setMessage('That was too short. Hold the button while you speak.')
        return
      }
      void send(new Blob(chunks, { type: rec.mimeType }))
    }
    rec.start()
    setStatus('listening')
  }

  const send = (audio: Blob) =>
    attempt(async () => {
      setStatus('working')
      const form = new FormData()
      form.append('audio', audio, 'voice')
      const heard = await (await call('POST', '/voice', form)).json()
      if (!heard.transcript.trim()) {
        setStatus('idle')
        setMessage('Saathi heard no words. Try again, a little closer to the mic.')
        return
      }
      const spoken = heard.language_code ?? 'hi-IN'
      setTranscript(heard.transcript)
      setLanguage(spoken)
      setReply(null)
      await show(call('POST', '/agent', { text: heard.transcript, language_code: spoken }))
    })

  const sendPhoto = (photo: File, task?: Task) =>
    attempt(async () => {
      setStatus('working')
      const form = new FormData()
      form.append('photo', photo)
      form.append('language_code', task?.title_lang ?? language)
      if (task) form.append('task_id', String(task.id))
      setTranscript('')
      setReply(null)
      await show(call('POST', '/doc', form))
    })

  async function show(request: Promise<Response>) {
    const answer: AgentReply = await (await request).json()
    setReply(answer)
    await refresh()
    await speak(answer.reply, answer.language_code)
  }

  async function speak(text: string, speechLanguage: string) {
    setStatus('working')
    setCanReplay(false)
    const speech = await call('POST', '/speak', { text, language_code: speechLanguage })
    URL.revokeObjectURL(player.current!.src)
    player.current!.src = URL.createObjectURL(await speech.blob())
    setCanReplay(true)
    play()
  }

  function play() {
    setStatus('speaking')
    player.current!.currentTime = 0
    player.current!.play().catch((error: Error) => {
      if (error.name === 'AbortError') return // the user started a new recording
      setStatus('idle')
      setMessage('Tap "Play again" to hear Saathi.')
    })
  }

  const isHoldKey = (key: string) => key === ' ' || key === 'Enter'

  return (
    <>
      <div className="strip">
        <a href="#speak">Skip to main content</a>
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
      </header>

      <nav aria-label="Main">
        <a href="#speak">Speak</a>
        <a href="#tasks">My tasks</a>
      </nav>

      <main data-status={status}>
        <div className="wall" id="speak">
          <section className="said" aria-live="polite">
            {transcript || reply ? (
              <>
                {transcript && (
                  <p className="transcript" lang={language}>
                    {transcript}
                  </p>
                )}
                {reply && (
                  <p className="reply" lang={reply.language_code}>
                    {reply.reply}
                  </p>
                )}
              </>
            ) : (
              <p className="hint">Tell me one thing you keep putting off.</p>
            )}
          </section>

          <section className="talk" aria-label="Speak to Saathi">
            <div className="ring">
              <Dance />
              <button
                className="mic"
                aria-label="Hold and speak"
                aria-disabled={status === 'opening' || status === 'working'}
                onPointerDown={(event) => event.button === 0 && void hold()}
                onKeyDown={(event) => {
                  if (!isHoldKey(event.key)) return
                  event.preventDefault()
                  if (!event.repeat) void hold()
                }}
                onKeyUp={(event) => isHoldKey(event.key) && release()}
                onContextMenu={(event) => event.preventDefault()}
              >
                <svg viewBox="0 0 24 24" aria-hidden="true">
                  <rect x="9" y="3" width="6" height="11" rx="3" />
                  <path d="M5.5 11.5a6.5 6.5 0 0 0 13 0M12 18v3" />
                </svg>
              </button>
            </div>
            <p className="label" aria-live="polite">
              {LABELS[status]}
            </p>
            <p className="message" role="status">
              {message}
            </p>
            <div className="actions">
              <button disabled={busy} onClick={() => camera.current!.click()}>
                Photograph a bill
              </button>
              <button disabled={!canReplay || status !== 'idle'} onClick={play}>
                Play again
              </button>
            </div>
            <input
              ref={camera}
              type="file"
              accept="image/jpeg,image/png"
              capture="environment"
              hidden
              onChange={(event) => {
                const photo = event.target.files?.[0]
                event.target.value = ''
                if (photo) void sendPhoto(photo)
              }}
            />
          </section>
          <Village />
        </div>

        <section className="tasks" id="tasks">
          <h2>My tasks</h2>
          {tasks.length === 0 && (
            <>
              <p>No tasks yet. This is how it works.</p>
              <ul className="how">
                {HOW.map(([scene, text]) => (
                  <li key={scene}>
                    <Scene of={scene} />
                    {text}
                  </li>
                ))}
              </ul>
            </>
          )}
          {tasks.map((task) => (
            <TaskCard
              key={task.id}
              task={task}
              open={task.id === reply?.task?.id}
              onChange={refresh}
              busy={busy}
              onPhoto={sendPhoto}
              onSpeak={(text, lang) => void attempt(() => speak(text, lang))}
              attempt={attempt}
            />
          ))}
        </section>
      </main>

      <footer>
        <p>Saathi is a hackathon project. It is not a government website.</p>
        <p>Drawings inspired by the painting of the Warli people of Maharashtra.</p>
      </footer>

      <audio ref={player} onEnded={() => setStatus('idle')} />
    </>
  )
}
