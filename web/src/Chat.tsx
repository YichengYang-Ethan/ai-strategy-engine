import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from 'react'
import { api, type Reply, type Turn } from './api/client'
import { forgetNewChat, loadChat, saveChat } from './chats'

const EXAMPLES = [
  'Buy $100 of the Lakers winning if their probability drops below 35%. Take profit at 60% and cut losses at 20%.',
  'If an NBA favorite is losing at halftime but was priced above 70% before the game, buy $25 worth of their win contract.',
  'Every morning, scan upcoming NFL games for underdogs priced between 20¢ and 30¢. Allocate $20 per position with a maximum daily exposure of $100.',
]

export function replyText(r: Reply): string {
  const parts = [r.message]
  if (r.questions.length) parts.push(r.questions.map((q, i) => `${i + 1}. ${q}`).join('\n'))
  if (r.assumptions.length) parts.push(`I assumed:\n${r.assumptions.map((a) => `• ${a}`).join('\n')}`)
  return parts.join('\n\n')
}

type Props = {
  id: number | null
  name?: string
  text: string
  onText: (text: string) => void
  onReply: (id: number | null, action: string) => void
}

export function Chat({ id, name, text, onText, onReply }: Props) {
  const [turns, setTurns] = useState<Turn[]>(() => loadChat(id))
  const [waiting, setWaiting] = useState(false)
  const [error, setError] = useState('')
  const end = useRef<HTMLDivElement>(null)
  const box = useRef<HTMLTextAreaElement>(null)

  useEffect(() => {
    // The braces matter: in new browsers this returns a promise, and React would call it as a cleanup.
    void end.current?.scrollIntoView({ block: 'nearest' })
  }, [turns, waiting, error])

  // A team or an example was chosen: carry on typing where it ends.
  useEffect(() => {
    if (text && document.activeElement !== box.current) box.current?.focus()
  }, [text])

  async function send(said: string) {
    if (!said.trim() || waiting) return
    const asked: Turn[] = [...turns, { who: 'user', text: said.trim() }]
    setTurns(asked)
    onText('')
    setError('')
    setWaiting(true)
    try {
      const reply = await api.chat(asked, id)
      const all: Turn[] = [...asked, { who: 'agent', text: replyText(reply).slice(0, 4000) }]
      saveChat(reply.strategy_id, all)
      if (id === null && reply.strategy_id !== null) forgetNewChat()
      setTurns(all)
      onReply(reply.strategy_id, reply.action)
    } catch (e) {
      setTurns(turns)
      onText(said)
      setError((e as Error).message)
    } finally {
      setWaiting(false)
    }
  }

  const submit = (e: FormEvent) => {
    e.preventDefault()
    void send(text)
  }
  const onKey = (e: KeyboardEvent) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) submit(e)
  }

  return (
    <section className={`chat ${turns.length ? '' : 'fresh'}`} aria-label="Chat">
      <div className="turns" aria-live="polite">
        {turns.length === 0 && (
          <div className="empty">
            {id === null ? (
              <>
                <h1>What do you want to trade?</h1>
                <p>Describe a rule for NBA or NFL winner markets on Kalshi or Polymarket.</p>
              </>
            ) : (
              <p>Ask for a change to {name ?? 'this strategy'}, or ask how it is doing.</p>
            )}
          </div>
        )}
        {turns.map((t, i) => (
          <div key={i} className={`turn ${t.who}`}>
            {t.text}
          </div>
        ))}
        {waiting && <div className="turn agent waiting">Working on it. This takes about 15 seconds.</div>}
        {error && (
          <div className="error" role="alert">
            {error}
          </div>
        )}
        <div ref={end} />
      </div>
      <form onSubmit={submit}>
        <textarea
          ref={box}
          aria-label="Message"
          rows={2}
          maxLength={4000}
          value={text}
          onChange={(e) => onText(e.target.value)}
          onKeyDown={onKey}
          placeholder={name ? 'Cut position size by half' : 'Buy $100 of the Lakers if…'}
        />
        <button className="go" disabled={waiting || !text.trim()}>
          Send
        </button>
      </form>
      {id === null && turns.length === 0 && (
        <ul className="examples" aria-label="Examples">
          {EXAMPLES.map((x) => (
            <li key={x}>
              <button onClick={() => onText(x)}>{x}</button>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
