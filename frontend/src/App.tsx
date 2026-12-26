import { useEffect, useRef, useState } from 'react'

const ACK = 'Theek hai, maine note kar liya: '
const MAX_RECORDING_MS = 29_000 // Saaras accepts up to 30 s per call
const MIN_RECORDING_MS = 400

type Status = 'idle' | 'opening' | 'listening' | 'writing' | 'speaking'

const LABELS: Record<Status, string> = {
  idle: 'Hold and speak',
  opening: 'Opening the mic',
  listening: 'Listening. Let go when done.',
  writing: 'Writing it down',
  speaking: 'Speaking',
}

async function post(url: string, init: RequestInit) {
  const response = await fetch(url, { method: 'POST', ...init }).catch(() => {
    throw new Error('Saathi could not be reached. Check the connection and try again.')
  })
  if (!response.ok) {
    const body = await response.json().catch(() => null)
    throw new Error(
      typeof body?.detail === 'string' ? body.detail : 'Something went wrong. Try again.',
    )
  }
  return response
}

export default function App() {
  const [status, setStatus] = useState<Status>('idle')
  const [transcript, setTranscript] = useState('')
  const [language, setLanguage] = useState<string | null>(null)
  const [message, setMessage] = useState('')
  const [canReplay, setCanReplay] = useState(false)

  const held = useRef(false)
  const recorder = useRef<MediaRecorder | null>(null)
  const player = useRef<HTMLAudioElement>(null)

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

  async function hold() {
    if (held.current || (status !== 'idle' && status !== 'speaking')) return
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

  async function send(audio: Blob) {
    setStatus('writing')
    try {
      const form = new FormData()
      form.append('audio', audio, 'voice')
      const heard = await (await post('/voice', { body: form })).json()
      if (!heard.transcript.trim()) {
        setStatus('idle')
        setMessage('Saathi heard no words. Try again, a little closer to the mic.')
        return
      }
      setTranscript(heard.transcript)
      setLanguage(heard.language_code)
      setCanReplay(false)

      const speech = await post('/speak', {
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          text: ACK + heard.transcript,
          language_code: heard.language_code,
        }),
      })
      URL.revokeObjectURL(player.current!.src)
      player.current!.src = URL.createObjectURL(await speech.blob())
      setCanReplay(true)
      play()
    } catch (error) {
      setStatus('idle')
      setMessage((error as Error).message)
    }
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
    <main data-status={status}>
      <header>Saathi</header>

      <section aria-live="polite">
        {transcript ? (
          <>
            <p className="ack">Theek hai, maine note kar liya:</p>
            <p className="transcript" lang={language ?? undefined}>
              {transcript}
            </p>
          </>
        ) : (
          <p className="transcript hint">Tell me one thing you keep putting off.</p>
        )}
      </section>

      <footer>
        <p className="message" role="status">
          {message}
        </p>
        <button
          className="mic"
          aria-label="Hold and speak"
          aria-disabled={status === 'opening' || status === 'writing'}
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
        <p className="label" aria-live="polite">
          {LABELS[status]}
        </p>
        <button className="replay" disabled={!canReplay || status !== 'idle'} onClick={play}>
          Play again
        </button>
      </footer>

      <audio ref={player} onEnded={() => setStatus('idle')} />
    </main>
  )
}
