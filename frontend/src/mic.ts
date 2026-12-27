const RATE = 16_000 // what Saaras takes
const FRAME = 512
const SECOND = RATE / FRAME // in frames
const MINUTE = 60 * SECOND

// Everything is counted in frames of sound, as browsers slow timers down behind another tab.
const TAP = `registerProcessor('tap', class extends AudioWorkletProcessor {
  frame = new Float32Array(${FRAME})
  at = 0
  process([[sound]]) {
    if (!sound) return true
    this.frame.set(sound, this.at)
    this.at = (this.at + sound.length) % ${FRAME}
    if (!this.at) this.port.postMessage(this.frame)
    return true
  }
})`

/** A mic that stays open, and hands over each thing said as raw 16-bit sound. */
export type Mic = {
  deaf: boolean // while Saathi thinks or speaks, so that it never answers itself
  quiet: number // frames since someone last spoke
  onSpeech: () => void
  onSaid: (sound: Blob) => void
  onQuiet: (minutes: number) => void
  close: () => void
}

export async function openMic(): Promise<Mic> {
  const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
  const context = new AudioContext({ sampleRate: RATE })
  const wake = () => void context.resume() // iPhones pause it while the page is hidden
  document.addEventListener('visibilitychange', wake)

  function close() {
    document.removeEventListener('visibilitychange', wake)
    stream.getTracks().forEach((track) => track.stop())
    void context.close()
  }

  let tap: AudioWorkletNode
  try {
    const code = URL.createObjectURL(new Blob([TAP], { type: 'text/javascript' }))
    await context.audioWorklet.addModule(code)
    tap = new AudioWorkletNode(context, 'tap')
    // It plays nothing, but only what leads to the speaker is sure to run.
    context.createMediaStreamSource(stream).connect(tap).connect(context.destination)
  } catch (error) {
    close() // or the mic stays on while nobody listens
    throw error
  }

  const mic: Mic = {
    deaf: true,
    quiet: 0,
    onSpeech: () => {},
    onSaid: () => {},
    onQuiet: () => {},
    close,
  }

  let frames: Float32Array[] = []
  let levels: number[] = []
  let echo = 0
  let loud = 0
  let silent = 0
  let speaking = false

  tap.port.onmessage = ({ data }: MessageEvent<Float32Array>) => {
    if (mic.deaf) {
      frames = []
      loud = 0
      speaking = false
      echo = SECOND / 4
      return
    }
    if (echo-- > 0) return // the end of Saathi's own voice, still in the room

    const level = Math.sqrt(data.reduce((sum, value) => sum + value * value, 0) / FRAME)
    // The quietest tenth of the last 2 seconds is the noise of the room. Not the very quietest, as
    // a short gap in the sound would make a fan count as speech.
    levels = [...levels.slice(-2 * SECOND), level]
    const noise = [...levels].sort((a, b) => a - b)[Math.floor(levels.length / 10)]
    const isLoud = level > Math.max(0.01, 3 * noise)

    frames.push(data)
    if (!speaking) {
      frames = frames.slice(-SECOND / 3) // what comes just before, or first sounds get lost
      loud = isLoud ? loud + 1 : 0
      if (loud >= 4) {
        speaking = true
        silent = 0
        mic.onSpeech()
      } else if (++mic.quiet % MINUTE === 0) mic.onQuiet(mic.quiet / MINUTE)
      return
    }
    silent = isLoud ? 0 : silent + 1
    // Saaras takes 30 seconds at most.
    if (silent < 0.9 * SECOND && frames.length < 27 * SECOND) return
    speaking = false
    loud = 0
    const sound = frames
    frames = []
    mic.onSaid(new Blob(sound.map((frame) => Int16Array.from(frame, to16Bit))))
  }
  return mic
}

const to16Bit = (value: number) => Math.max(-1, Math.min(1, value)) * 32_767
