const MP3 = 'audio/mpeg'

export const once = (target: EventTarget, event: string) =>
  new Promise((resolve) => target.addEventListener(event, resolve, { once: true }))

/**
 * Safari plays only a few seconds after a tap, and Saathi often needs longer to answer. But a player
 * that a tap has started once, even with nothing in it, may speak at any time.
 */
export function unlock(player: HTMLAudioElement) {
  if (player.src) return
  player.play().catch(() => {})
  player.pause()
}

/**
 * Plays speech, or without any, what the player already holds.
 * onLoaded runs once the whole sound is in the player, even if the browser blocks playing it.
 */
export async function playSpeech(
  player: HTMLAudioElement,
  speech: Response | null,
  onLoaded: () => void,
) {
  try {
    if (!speech) {
      player.currentTime = 0
      await player.play()
    } else if ('MediaSource' in window && MediaSource.isTypeSupported(MP3)) {
      await playWhileArriving(player, speech, onLoaded)
    } else {
      // Firefox and iPhones cannot add to a sound as it plays, so they load all of it first.
      setSource(player, await speech.blob())
      onLoaded()
      await player.play()
    }
  } catch (error) {
    const blocked = (error as Error).name === 'NotAllowedError'
    const problem = blocked ? 'Your browser held the sound back.' : 'The sound stopped early.'
    throw new Error(`${problem} Tap Listen, or tap the same button again.`, { cause: error })
  }
}

function setSource(player: HTMLAudioElement, sound: Blob | MediaSource) {
  URL.revokeObjectURL(player.src)
  player.src = URL.createObjectURL(sound)
}

async function playWhileArriving(player: HTMLAudioElement, speech: Response, onLoaded: () => void) {
  const source = new MediaSource()
  setSource(player, source)
  const pour = async () => {
    await once(source, 'sourceopen')
    const buffer = source.addSourceBuffer(MP3)
    const reader = speech.body!.getReader()
    for (let part = await reader.read(); !part.done; part = await reader.read()) {
      buffer.appendBuffer(part.value)
      await once(buffer, 'updateend')
    }
    source.endOfStream()
    onLoaded()
  }
  await Promise.all([player.play(), pour()])
}
