export type Step = {
  id: number
  text: string
  action: 'draft' | 'camera' | 'none'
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
}

export type AgentReply = { reply: string; language_code: string; task: Task | null }

export async function call(
  method: string,
  url: string,
  body?: FormData | object,
  signal?: AbortSignal,
) {
  const form = body instanceof FormData
  const response = await fetch(url, {
    method,
    signal,
    body: form ? body : body && JSON.stringify(body),
    headers: body && !form ? { 'Content-Type': 'application/json' } : undefined,
  }).catch(() => {
    throw new Error('Saathi could not be reached. Check the connection and try again.')
  })
  if (!response.ok) {
    const problem = await response.json().catch(() => null)
    throw new Error(
      typeof problem?.detail === 'string' ? problem.detail : 'Something went wrong. Try again.',
    )
  }
  return response
}
