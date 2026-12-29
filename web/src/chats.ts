import type { Turn } from './api/client'

/** Conversations stay in this browser. The strategies themselves are stored by the server. */
const key = (id: number | null) => `chat:${id ?? 'new'}`

export function loadChat(id: number | null): Turn[] {
  try {
    return JSON.parse(localStorage.getItem(key(id)) ?? '[]') as Turn[]
  } catch {
    return []
  }
}

export function saveChat(id: number | null, turns: Turn[]) {
  localStorage.setItem(key(id), JSON.stringify(turns.slice(-50)))
}

export const forgetNewChat = () => localStorage.removeItem(key(null))
