import { call, type Task } from './api'
import { openMic } from './mic'
import { once, playSpeech } from './voice'

const QUIET_MINUTES = 15
const NOT_FOR_SAATHI = 10

const IS_IPHONE =
  /iPhone|iPad/.test(navigator.userAgent) ||
  (/Mac/.test(navigator.userAgent) && navigator.maxTouchPoints > 1)

type Part = { sound: Blob } | { event: 'start' | 'next' | 'quiet' } | { choice: string }

/** What the page shows of a live talk, and what a tap can do. */
export type Talk = {
  task: Task
  status: 'listening' | 'hearing' | 'working' | 'speaking'
  hasMic: boolean
  heard: string
  said: string
  language: string
  problem: string
  tab?: HTMLElement // the page of the new tab, until it becomes the website
  small?: HTMLElement // the page of the small window on top
  isOpen: boolean // the website is up, by itself or by a tap on its button
  take: (part: Part) => void
  onOpen: () => void
  stop: () => void
}

type TalkReply = {
  heard: string
  reply: string
  language_code: string
  over: boolean
  lines: object[] // for the next turn, as the server keeps none of it
  task: Task
}

/**
 * Leads someone through a task on the website it needs, with the mic open until the task is done
 * or stopped. It shows each change, and nothing with a message at the end.
 * Only right after a tap can it open the website by itself. Else the panel has a button for that.
 */
export async function startTalk(
  task: Task,
  player: HTMLAudioElement,
  show: (talk?: Talk, message?: string) => void,
) {
  // Set before the new tab opens, or Chrome does not know of it in time.
  setSmallWindow(async () => {
    const small = await documentPictureInPicture.requestWindow({ width: 380, height: 340 })
    dress(small)
    small.addEventListener('pagehide', () => update({ small: undefined }))
    update({ small: small.document.body })
  })
  // The mic comes first, as nobody would see the browser ask for it behind the new tab.
  const mic = await openMic().catch(() => null)
  // Browsers open a tab only right after a tap, so it opens empty, before Saathi knows where to.
  // iPhones cut the mic behind another tab, so there the user opens the website from the panel.
  const wanted = task.lookup && task.lookup.sites?.length !== 0 && !IS_IPHONE
  let tab = wanted ? window.open('', '_blank') : null
  let turn = new AbortController() // aborted when the next turn starts
  let lines: object[] = []
  let notForSaathi = 0

  let talk: Talk | undefined = {
    task,
    status: 'working',
    hasMic: mic !== null,
    heard: '',
    said: '',
    language: 'en',
    problem: '',
    tab: tab?.document.body,
    isOpen: false,
    take(part) {
      if (mic) mic.quiet = 0
      void take(part)
    },
    onOpen: () => update({ isOpen: true }),
    stop: () => stop(),
  }
  function update(changes: Partial<Talk>) {
    if (talk) show((talk = { ...talk, ...changes }))
  }

  function cut() {
    turn.abort()
    player.pause()
  }

  function stop(message?: string) {
    cut()
    mic?.close()
    tab?.close()
    setSmallWindow(null)
    if ('documentPictureInPicture' in window) documentPictureInPicture.window?.close()
    talk = undefined
    show(undefined, message)
  }

  async function take(part: Part) {
    cut()
    const { signal } = (turn = new AbortController())
    if (mic) mic.deaf = true
    update({ status: 'working', problem: '' })
    try {
      const form = new FormData()
      for (const [name, value] of Object.entries(part)) form.append(name, value)
      // On an iPhone they are always here when they talk, never on the website.
      form.append('is_open', String(tab !== null || (!!talk?.isOpen && !IS_IPHONE)))
      form.append('lines', JSON.stringify(lines))
      const response = await call('POST', `/tasks/${task.id}/talk`, form, signal)
      const answer: TalkReply = await response.json()
      lines = answer.lines
      update({ task: answer.task, heard: answer.heard })
      goTo(answer.task)
      if (answer.reply) await say(answer.reply, answer.language_code, signal)
      if (signal.aborted) return
      if (answer.over) return stop()
      notForSaathi = answer.reply ? 0 : notForSaathi + 1
      if (notForSaathi === NOT_FOR_SAATHI)
        return stop('Saathi heard only other voices and closed the mic. Tap Start now to go on.')
    } catch (error) {
      if (signal.aborted) return
      update({ problem: (error as Error).message })
    }
    if (mic) mic.deaf = false
    update({ status: 'listening' })
  }

  async function say(text: string, language: string, signal: AbortSignal) {
    update({ said: text, language })
    const speech = await call('POST', '/speak', { text, language_code: language }, signal)
    update({ status: 'speaking' })
    const end = once(player, 'pause') // comes at the end of the sound too
    await playSpeech(player, speech, () => {})
    await end
  }

  /** Turns the empty tab into the website, or closes it if there is none. */
  function goTo({ lookup }: Task) {
    if (lookup?.question) return update({ isOpen: false }) // if one is open, it was the wrong one
    if (!tab) return
    const site = lookup?.sites?.[0]
    if (site) {
      tab.opener = null // it must not reach back into Saathi
      tab.location.replace(site.address)
    } else tab.close()
    tab = null
    update({ tab: undefined, isOpen: !!site })
  }

  if (mic) {
    mic.onSpeech = () => {
      mic.quiet = 0
      update({ status: 'hearing' })
    }
    mic.onSaid = (sound) => void take({ sound })
    mic.onQuiet = (minutes) => {
      if (minutes === 1) void take({ event: 'quiet' })
      if (minutes === QUIET_MINUTES)
        stop('It was quiet for a long time, so Saathi closed the mic. Tap Start now to go on.')
    }
  }
  if (tab) {
    dress(tab)
    tab.addEventListener('pagehide', () => {
      tab = null
      update({ tab: undefined })
    })
  }
  void take({ event: 'start' })
}

/**
 * Chrome opens a small window on top by itself when another tab comes in front of a page that
 * uses the mic. Other browsers do not know this action, and there only the voice goes on.
 */
function setSmallWindow(open: (() => void) | null) {
  try {
    navigator.mediaSession.setActionHandler('enterpictureinpicture' as MediaSessionAction, open)
  } catch {
    // The panel stays on Saathi's own page.
  }
}

/** Gives an empty window of ours the looks of this page. */
function dress({ document: other }: Window) {
  other.title = 'Saathi'
  other.documentElement.lang = 'en'
  other.documentElement.style.fontSize = document.documentElement.style.fontSize
  const base = other.createElement('base') // or the addresses in the styles lead nowhere
  base.href = location.href
  other.head.append(base)
  for (const part of document.querySelectorAll('style, link[rel=stylesheet], meta[name=viewport]'))
    other.head.append(part.cloneNode(true))
}
