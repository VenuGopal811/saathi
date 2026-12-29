export type Step = {
  id: number
  text: string
  action: 'draft' | 'none'
  done: boolean
}

export type Doc = {
  biller: string | null
  amount: number | null
  due_date: string | null
  account_no: string | null
  confidence: Record<string, number>
}

export type Draft = {
  id: number
  kind: 'casual' | 'formal'
  lang: string
  script: 'native' | 'roman'
  body: string
}

export type Site = { name: string; address: string; phone: string; what: string }

/** The websites for a task, or while there is a question, the ones to choose from. */
export type Lookup = { question: string | null; sites: Site[] | null }

export type Task = {
  id: number
  title: string
  title_lang: string
  due_date: string | null
  category: string
  status: 'pending' | 'done'
  steps: Step[]
  doc: Doc | null
  draft: Draft | null
  lookup: Lookup | null
}

export type AgentReply = { reply: string; language_code: string; task: Task | null }

export type Me = { email: string; guest: boolean; language: string | null }

/** Runs some work and shows the person what went wrong if it fails. */
export type Attempt = (work: () => Promise<void>) => Promise<void>

/** What Saathi can speak, each under its own name. */
export const LANGUAGES: [string, string][] = [
  ['hi-IN', 'हिन्दी'],
  ['en-IN', 'English'],
  ['bn-IN', 'বাংলা'],
  ['gu-IN', 'ગુજરાતી'],
  ['kn-IN', 'ಕನ್ನಡ'],
  ['ml-IN', 'മലയാളം'],
  ['mr-IN', 'मराठी'],
  ['od-IN', 'ଓଡ଼ିଆ'],
  ['pa-IN', 'ਪੰਜਾਬੀ'],
  ['ta-IN', 'தமிழ்'],
  ['te-IN', 'తెలుగు'],
]

// The backend's own address when online. On your computer Vite passes calls on to it.
export const BACKEND = import.meta.env.VITE_API_URL || location.origin

/** Where the token of who is signed in lies. A guest's is gone once their tab is closed. */
export const signedIn = (): Storage | undefined =>
  [sessionStorage, localStorage].find((storage) => storage.token)

/** Forgets who was signed in. The reload clears their tasks off the page. */
export function leave() {
  const storage = signedIn()
  location.hash = storage === sessionStorage ? '' : 'sign-in'
  storage?.removeItem('token')
  location.reload()
}

export async function call(
  method: string,
  url: string,
  body?: FormData | object,
  signal?: AbortSignal,
) {
  const form = body instanceof FormData
  const token = signedIn()?.token
  const response = await fetch(new URL(url, BACKEND), {
    method,
    signal,
    body: form ? body : body && JSON.stringify(body),
    headers: {
      ...(token && { Authorization: `Bearer ${token}` }),
      ...(body && !form && { 'Content-Type': 'application/json' }),
    },
  }).catch(() => {
    throw new Error('Saathi could not be reached. Check the connection and try again.')
  })
  if (response.status === 401 && token) leave() // that login has ended
  if (!response.ok) {
    const problem = await response.json().catch(() => null)
    throw new Error(
      typeof problem?.detail === 'string' ? problem.detail : 'Something went wrong. Try again.',
    )
  }
  return response
}
