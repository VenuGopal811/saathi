import { useEffect, useEffectEvent, useRef, useState } from 'react'
import { call, type AgentReply, type Attempt, type Task } from './api'
import Guide from './Guide'
import Listen from './Listen'
import { startTalk, type Talk } from './talk'
import TaskCard from './TaskCard'
import { playSpeech, unlock } from './voice'
import { Dance, Scene, Village } from './Warli'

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

const HOW: [string, string][] = [
  ['speak', 'Say one chore in your own language.'],
  ['document', 'Saathi writes the small steps, the message or the bill details.'],
  ['finish', 'Start it. Saathi opens the website and talks you through. You send and pay.'],
]

type Props = { guest: boolean; attempt: Attempt; setMessage: (message: string) => void }

export default function Home(props: Props) {
  const { guest, setMessage } = props
  const [status, setStatus] = useState<Status>('idle')
  const [transcript, setTranscript] = useState('')
  const [spoken, setSpoken] = useState('') // the language of the transcript
  const [reply, setReply] = useState<AgentReply | null>(null)
  const [tasks, setTasks] = useState<Task[]>([])
  const [saying, setSaying] = useState('') // what the voice is saying, or said last
  const [talk, setTalk] = useState<Talk>() // while Saathi leads through a task

  const busy = talk !== undefined || (status !== 'idle' && status !== 'speaking')
  const held = useRef(false)
  const recorder = useRef<MediaRecorder | null>(null)
  const player = useRef<HTMLAudioElement>(null)
  const loaded = useRef('') // the text whose whole sound is in the player
  const turn = useRef<AbortController>(null) // aborted when something else cuts off the voice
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

  const start = useEffectEvent(() => attempt(refresh))
  useEffect(() => void start(), [])

  function attempt(work: () => Promise<void>) {
    return props.attempt(() =>
      work().catch((error) => {
        // A failed tap on a task must not hide that the mic is still on.
        setStatus((now) => (now === 'opening' || now === 'listening' ? now : 'idle'))
        throw error
      }),
    )
  }

  async function hold() {
    if (held.current || busy) return
    held.current = true
    hush()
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
      setTranscript(heard.transcript)
      setSpoken(heard.language_code)
      setReply(null)
      await show(call('POST', '/agent', { text: heard.transcript }))
    })

  function sendPhoto(photo: File, task?: Task) {
    const form = new FormData()
    form.append('photo', photo)
    if (task) form.append('task_id', String(task.id))
    void ask(() => call('POST', '/doc', form))
  }

  /** For what they tap instead of saying. */
  const ask = (request: () => Promise<Response>) =>
    attempt(async () => {
      hush()
      setStatus('working')
      setTranscript('')
      setReply(null)
      await show(request())
    })

  async function show(request: Promise<Response>) {
    const answer: AgentReply = await (await request).json()
    setReply(answer)
    await refresh()
    const next = answer.task?.steps.find((step) => !step.done)
    // A guest's chore starts by itself, unless it is a message that they have to read and send.
    if (guest && answer.task?.status === 'pending' && next?.action === 'none')
      return lead(answer.task)
    await speak(answer.reply, answer.language_code)
  }

  function hush() {
    player.current!.pause()
    turn.current?.abort()
  }

  async function speak(text: string, speechLanguage: string) {
    hush()
    setStatus('working')
    setSaying(text)
    const { signal } = (turn.current = new AbortController())
    const audio = player.current!
    // Hearing the last thing again is free, and must not wait: iPhones want play() right at the tap.
    const again = loaded.current === text
    if (!again) loaded.current = ''
    try {
      const speech = again
        ? null
        : await call('POST', '/speak', { text, language_code: speechLanguage }, signal)
      await playSpeech(audio, speech, () => (loaded.current = text))
    } catch (error) {
      if (signal.aborted) return
      audio.pause()
      throw error
    }
  }

  async function lead(task: Task) {
    hush()
    loaded.current = ''
    setMessage('')
    setStatus('opening')
    await startTalk(task, player.current!, (now, message = '') => {
      setTalk(now)
      setMessage(message)
      if (now) setTasks((all) => all.map((old) => (old.id === task.id ? now.task : old)))
    })
    setStatus('idle')
  }

  const isSaying = (text: string) => status === 'speaking' && saying === text

  function listen(text: string, speechLanguage: string) {
    if (!isSaying(text)) return void attempt(() => speak(text, speechLanguage))
    hush()
    setStatus('idle')
  }

  const tapped = () => unlock(player.current!)
  const isHoldKey = (key: string) => key === ' ' || key === 'Enter'

  return (
    <>
      <nav aria-label="Main">
        <a href="#speak">Speak</a>
        <a href="#tasks">My tasks</a>
      </nav>

      <main id="main" data-status={status} onTouchEnd={tapped} onClick={tapped}>
        <div className="wall" id="speak">
          <section className="said" aria-live="polite">
            {transcript || reply ? (
              <>
                {transcript && (
                  <p className="transcript" lang={spoken}>
                    {transcript}
                  </p>
                )}
                {reply && (
                  <div className="reply">
                    <p lang={reply.language_code}>{reply.reply}</p>
                    <Listen
                      on={isSaying(reply.reply)}
                      busy={busy}
                      onClick={() => listen(reply.reply, reply.language_code)}
                    />
                  </div>
                )}
              </>
            ) : (
              <>
                <p className="hint">Tell me one thing you keep putting off.</p>
                {guest && (
                  <p className="pitch">
                    Saathi starts on it right away. You are a guest, so your chores are deleted when
                    you leave.
                  </p>
                )}
              </>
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
            <div className="actions">
              <button disabled={busy} onClick={() => camera.current!.click()}>
                Photograph a bill
              </button>
              {tasks.some((task) => task.status === 'pending') && (
                <button disabled={busy} onClick={() => ask(() => call('GET', '/today'))}>
                  Hear what is left
                </button>
              )}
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
                if (photo) sendPhoto(photo)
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
              onStart={lead}
              onPhoto={sendPhoto}
              isSaying={isSaying}
              onSpeak={listen}
              attempt={attempt}
            />
          ))}
        </section>
      </main>

      {talk && <Guide {...talk} />}

      <audio
        ref={player}
        onPlaying={() => setStatus((now) => (now === 'working' ? 'speaking' : now))}
        onEnded={() => setStatus((now) => (now === 'speaking' ? 'idle' : now))}
      />
    </>
  )
}
