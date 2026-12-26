import {
  createContext, useCallback, useContext, useEffect, useId, useLayoutEffect, useMemo, useRef, useState,
  type ButtonHTMLAttributes, type FormEvent, type InputHTMLAttributes, type ReactNode, type SelectHTMLAttributes,
} from 'react'
import { ApiError } from '../api/client'
import { centimetres, metres, parseLength } from '../model/labels'
import { Icon, type IconName } from './icons'
import { useRoute } from './route'

const cx = (...names: (string | false | null | undefined)[]) => names.filter(Boolean).join(' ')

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  look?: 'primary' | 'plain' | 'quiet' | 'danger'
  icon?: IconName
  /** Nur Icon sichtbar, Text als Beschriftung. */
  compact?: boolean
  busy?: boolean
}
export function Button({ look = 'plain', icon, compact, busy, children, className, disabled, title, ...rest }: ButtonProps) {
  return (
    <button
      type="button" {...rest} disabled={disabled || busy} aria-busy={busy || undefined}
      className={cx('button', look, compact && 'compact', className)}
      {...(compact && typeof children === 'string' ? { 'aria-label': children, title: title ?? children } : { title })}
    >
      {busy ? <span className="spinner" aria-hidden="true" /> : icon && <Icon name={icon} />}
      {!compact && <span>{children}</span>}
    </button>
  )
}

export function Field({ label, hint, error, children }: {
  label: string; hint?: ReactNode; error?: string | null; children: (ids: { id: string; 'aria-describedby'?: string; 'aria-invalid'?: true }) => ReactNode
}) {
  const id = useId()
  const note = error ?? hint
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      {children({ id, ...(note ? { 'aria-describedby': `${id}-n` } : {}), ...(error ? { 'aria-invalid': true as const } : {}) })}
      {note && <small id={`${id}-n`} className={error ? 'error-text' : undefined}>{note}</small>}
    </div>
  )
}
export const TextField = ({ label, hint, error, ...input }: { label: string; hint?: ReactNode; error?: string | null } & InputHTMLAttributes<HTMLInputElement>) => (
  <Field label={label} hint={hint} error={error}>{(ids) => <input {...ids} {...input} />}</Field>
)
export const Select = ({ label, hint, options, ...select }: {
  label: string; hint?: ReactNode; options: readonly (readonly [value: string, text: string])[]
} & SelectHTMLAttributes<HTMLSelectElement>) => (
  <Field label={label} hint={hint}>
    {(ids) => <select {...ids} {...select}>{options.map(([v, t]) => <option key={v} value={v}>{t}</option>)}</select>}
  </Field>
)

/** Übernimmt Eingetipptes auch, wenn das Feld verschwindet, bevor es den Fokus verliert (Zurück im Browser). */
function useTyped(commit: () => void) {
  const typed = useRef(false)
  const latest = useRef(commit)
  latest.current = commit
  useEffect(() => () => { if (typed.current) latest.current() }, [])
  return typed
}

/** Längeneingabe; übernimmt mit Enter oder beim Verlassen. */
export function LengthField({ label, value, unit = 'cm', min = 1, max = 10_000_000, disabled, hint, onCommit }: {
  label: string; value: number; unit?: 'm' | 'cm'; min?: number; max?: number; disabled?: boolean; hint?: ReactNode
  onCommit: (mm: number) => void
}) {
  const show = (v: number) => (unit === 'm' ? metres(v) : centimetres(v))
  const [text, setText] = useState(show(value))
  const [error, setError] = useState<string | null>(null)
  useEffect(() => (setText(show(value)), setError(null)), [value, unit])
  const commit = () => {
    typed.current = false
    if (text === show(value)) return setError(null)
    const mm = parseLength(text, unit)
    if (mm === null) return setError(`Bitte eine Zahl eingeben, z. B. ${unit === 'm' ? '4,20' : '90'}`)
    if (mm < min || mm > max) return setError(`Erlaubt sind ${show(min)} bis ${show(max)}`)
    setError(null)
    if (mm !== value) onCommit(mm)
    else setText(show(value))
  }
  const typed = useTyped(commit)
  return (
    <TextField
      label={label} hint={hint} error={error} value={text} disabled={disabled} inputMode="decimal" autoComplete="off"
      onChange={(e) => (typed.current = true, setText(e.target.value))} onBlur={commit} onFocus={(e) => e.target.select()}
      onKeyDown={(e) => {
        if (e.key === 'Enter') (e.preventDefault(), commit())
        if (e.key === 'Escape') (e.stopPropagation(), typed.current = false, setText(show(value)), setError(null))
      }}
    />
  )
}
/** Text, der erst beim Verlassen oder mit Enter gespeichert wird. */
export function LazyText({ label, value, onCommit, ...rest }: {
  label: string; value: string; onCommit: (v: string) => void
} & Omit<InputHTMLAttributes<HTMLInputElement>, 'onChange' | 'value'>) {
  const [text, setText] = useState(value)
  useEffect(() => setText(value), [value])
  const commit = () => {
    typed.current = false
    if (text.trim() && text !== value) onCommit(text.trim())
    else setText(value)
  }
  const typed = useTyped(commit)
  return <TextField label={label} {...rest} value={text} onChange={(e) => (typed.current = true, setText(e.target.value))} onBlur={commit}
    onKeyDown={(e) => e.key === 'Enter' && e.currentTarget.blur()} />
}

export function Segmented<T extends string>({ label, value, options, onChange, className }: {
  label: string; value: T; options: readonly (readonly [T, string, IconName?])[]; onChange: (v: T) => void; className?: string
}) {
  return (
    <div className={cx('segmented', className)} role="group" aria-label={label}>
      {options.map(([v, text, icon]) => (
        <button key={v} type="button" aria-pressed={v === value} onClick={() => onChange(v)}>
          {icon && <Icon name={icon} size={18} />}<span>{text}</span>
        </button>
      ))}
    </div>
  )
}

/** Überschrift einer Seite; setzt den Fenstertitel und nimmt nach einem Seitenwechsel den Fokus auf. */
export function PageTitle({ children, hover }: { children: string; hover?: boolean }) {
  const ref = useRef<HTMLHeadingElement>(null)
  useEffect(() => void (document.title = `${children} | 3D-Immo`), [children])
  useEffect(() => { if (document.activeElement === document.body) ref.current?.focus({ preventScroll: true }) }, [])
  return <h1 ref={ref} tabIndex={-1} title={hover ? children : undefined}>{children}</h1>
}

export const Loading = ({ text = 'Wird geladen …' }: { text?: string }) => (
  <p className="loading" role="status"><span className="spinner" aria-hidden="true" />{text}</p>
)
export const Empty = ({ icon, title, children, action }: { icon: IconName; title: string; children?: ReactNode; action?: ReactNode }) => (
  <div className="empty"><Icon name={icon} size={34} /><h3>{title}</h3>{children && <p>{children}</p>}{action}</div>
)
export const Notice = ({ tone = 'info', children, action }: { tone?: 'info' | 'warn' | 'error'; children: ReactNode; action?: ReactNode }) => (
  <div className={cx('notice', tone)} role={tone === 'error' ? 'alert' : undefined}>
    <Icon name={tone === 'info' ? 'info' : 'warn'} /><div>{children}</div>{action}
  </div>
)
export const Badge = ({ tone = 'neutral', children }: { tone?: 'neutral' | 'good' | 'warn' | 'bad'; children: ReactNode }) => (
  <span className={cx('badge', tone)}>{children}</span>
)

export function Dialog({ title, onClose, children, wide }: { title: string; onClose: () => void; children: ReactNode; wide?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null)
  const id = useId()
  // schliessen, solange der Dialog noch in der Seite steht: Nur dann gibt der Browser den Fokus zurück
  useLayoutEffect(() => {
    const dialog = ref.current!
    if (!dialog.open) dialog.showModal()
    return () => dialog.close()
  }, [])
  return (
    <dialog ref={ref} className={wide ? 'wide' : undefined} aria-labelledby={id}
      onCancel={(e) => (e.preventDefault(), onClose())} onKeyDown={(e) => e.stopPropagation()}>
      <header><h2 id={id}>{title}</h2><Button icon="close" look="quiet" compact onClick={onClose}>Schließen</Button></header>
      {children}
    </dialog>
  )
}

/** Formular im Dialog mit Lade- und Fehlerzustand; `onSubmit` darf werfen. */
export function FormDialog({ title, action, danger, onClose, onSubmit, children, disabled }: {
  title: string; action: string; danger?: boolean; disabled?: boolean; onClose: () => void
  onSubmit: () => Promise<unknown> | unknown; children: ReactNode
}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const submit = async (event: FormEvent) => {
    event.preventDefault()
    if (busy) return
    setBusy(true)
    setError(null)
    try {
      await onSubmit()
      onClose()
    } catch (e) {
      setError(errorText(e))
      setBusy(false)
    }
  }
  return (
    <Dialog title={title} onClose={onClose}>
      <form onSubmit={submit}>
        {children}
        {error && <div ref={(el) => el?.scrollIntoView({ block: 'center' })}><Notice tone="error">{error}</Notice></div>}
        <footer>
          <Button onClick={onClose}>Abbrechen</Button>
          <Button type="submit" look={danger ? 'danger' : 'primary'} busy={busy} disabled={disabled}>{action}</Button>
        </footer>
      </form>
    </Dialog>
  )
}

export function NameDialog({ title, action, label = 'Name', initial = '', placeholder, onClose, onSubmit }: {
  title: string; action: string; label?: string; initial?: string; placeholder?: string; onClose: () => void; onSubmit: (name: string) => Promise<unknown>
}) {
  const [name, setName] = useState(initial)
  return (
    <FormDialog title={title} action={action} onClose={onClose} onSubmit={() => onSubmit(name.trim())}>
      <TextField label={label} value={name} placeholder={placeholder} required maxLength={200} autoFocus autoComplete="off" onChange={(e) => setName(e.target.value)} />
    </FormDialog>
  )
}

export const errorText = (error: unknown) =>
  error instanceof Error && error.message ? error.message : 'Es ist ein unerwarteter Fehler aufgetreten.'

// --- Meldungen und Rückfragen ---

interface Question {
  title: string; text: ReactNode; action: string; danger?: boolean; typed?: string
  /** Gilt auch nach einem Seitenwechsel; alle anderen Fragen gelten dann als abgelehnt. */
  stays?: boolean
}
type Asked = Question & { id: number; answer: (yes: boolean) => void }
interface Feedback {
  say: (text: string) => void
  /** `stays`: bleibt stehen, bis jemand die Meldung schliesst. */
  fail: (error: unknown, stays?: boolean) => void
  ask: (question: Question) => Promise<boolean>
}
const FeedbackContext = createContext<Feedback | null>(null)
export const useFeedback = () => useContext(FeedbackContext)!

export function FeedbackProvider({ children }: { children: ReactNode }) {
  const [notes, setNotes] = useState<{ id: number; text: string; bad: boolean }[]>([])
  const [questions, setQuestions] = useState<Asked[]>([])
  const count = useRef(0)
  const remove = useCallback((id: number) => setNotes((all) => all.filter((n) => n.id !== id)), [])
  const show = useCallback((text: string, bad: boolean, stays = false) => {
    const id = ++count.current
    setNotes((all) => [...all.filter((n) => n.text !== text).slice(-2), { id, text, bad }])
    if (!stays) setTimeout(() => remove(id), bad ? 9000 : 4000)
  }, [remove])
  const value = useMemo<Feedback>(() => ({
    say: (text) => show(text, false),
    fail: (error, stays) => show(errorText(error), true, stays),
    ask: (q) => new Promise((answer) => setQuestions((all) => [...all, { ...q, id: ++count.current, answer }])),
  }), [show])
  const close = (q: Asked, yes: boolean) => (q.answer(yes), setQuestions((all) => all.filter((x) => x !== q)))
  const place = useRoute().join('/')
  const open = useRef(questions)
  open.current = questions
  useEffect(() => () => open.current.filter((q) => !q.stays).forEach((q) => close(q, false)), [place])
  const question = questions[0]
  return (
    <FeedbackContext value={value}>
      {children}
      {question && <AskDialog key={question.id} question={question} close={(yes) => close(question, yes)} />}
      <div className="toasts" role="status" aria-live="polite" popover="manual" ref={(el) => void (el && notes.length && (el.matches(':popover-open') && el.hidePopover(), el.showPopover()))}>
        {notes.map((n) => (
          <div key={n.id} className={cx('toast', n.bad && 'bad')}>
            <Icon name={n.bad ? 'warn' : 'check'} /><span>{n.text}</span>
            <Button icon="close" look="quiet" compact onClick={() => remove(n.id)}>Meldung schließen</Button>
          </div>
        ))}
      </div>
    </FeedbackContext>
  )
}
function AskDialog({ question, close }: { question: Question; close: (yes: boolean) => void }) {
  const [typed, setTyped] = useState('')
  return (
    <Dialog title={question.title} onClose={() => close(false)}>
      <form onSubmit={(e) => (e.preventDefault(), close(true))}>
        <div className="prose">{question.text}</div>
        {question.typed && <TextField label={`Zum Bestätigen „${question.typed}“ eingeben`} value={typed} autoComplete="off" onChange={(e) => setTyped(e.target.value)} />}
        <footer>
          <Button onClick={() => close(false)} autoFocus={question.danger && !question.typed}>Abbrechen</Button>
          <Button type="submit" look={question.danger ? 'danger' : 'primary'} disabled={!!question.typed && typed.trim() !== question.typed}>{question.action}</Button>
        </footer>
      </form>
    </Dialog>
  )
}

/** Laden mit Abbruch beim Wechsel; `reload` behält die alten Daten sichtbar. */
export function useLoad<T>(load: (signal: AbortSignal) => Promise<T>, deps: unknown[]) {
  const [state, setState] = useState<{ data: T | null; error: unknown }>({ data: null, error: null })
  const [turn, setTurn] = useState(0)
  useEffect(() => {
    const control = new AbortController()
    load(control.signal).then(
      (data) => !control.signal.aborted && setState({ data, error: null }),
      (error) => !control.signal.aborted && setState((s) => ({ data: s.data, error })),
    )
    return () => control.abort()
  }, [...deps, turn])
  return { ...state, reload: useCallback(() => setTurn((t) => t + 1), []), set: (data: T) => setState({ data, error: null }) }
}
/** Zeigt Lade- und Fehlerzustand, sonst den Inhalt. `page`: Es geht um die ganze Seite, also braucht sie einen Ausweg. */
export function Loaded<T>({ from, page, children }: { from: { data: T | null; error: unknown; reload: () => void }; page?: boolean; children: (data: T) => ReactNode }) {
  if (from.data !== null) return <>{children(from.data)}</>
  if (!from.error) return <Loading />
  const closed = from.error instanceof ApiError && [403, 404].includes(from.error.status)
  if (page && closed) return <Empty icon="lock" title="Hier gibt es für Sie nichts zu sehen" action={<a className="button" href="#/">Zur Übersicht</a>}>{errorText(from.error)}</Empty>
  return (
    <Notice tone="error" action={!closed && <Button onClick={from.reload}>Erneut versuchen</Button>}>
      {errorText(from.error)}
    </Notice>
  )
}

export function Menu({ label, icon = 'more', children, count, text }: { label: string; icon?: IconName; count?: number; text?: boolean; children: (close: () => void) => ReactNode }) {
  const ref = useRef<HTMLDetailsElement>(null)
  const close = () => ref.current?.removeAttribute('open')
  // ein Dialog aus dem Menü gibt den Fokus dorthin zurück, wo er vorher war: Der Eintrag selbst ist dann unsichtbar
  const back = () => (ref.current?.querySelector('summary')?.focus(), close())
  useEffect(() => {
    const outside = (e: Event) => void (!ref.current?.contains(e.target as Node) && close())
    document.addEventListener('pointerdown', outside)
    return () => document.removeEventListener('pointerdown', outside)
  }, [])
  return (
    <details className="menu" ref={ref} onKeyDown={(e) => {
      if (e.key === 'Escape' && ref.current?.open) (e.stopPropagation(), back())
    }}>
      <summary className={cx('button', 'quiet', !text && 'compact')} aria-label={text ? undefined : label} title={label}>
        <Icon name={icon} />{text && <span>{label}</span>}{!!count && <span className="count">{count}</span>}
      </summary>
      <div className="menu-items">{children(back)}</div>
    </details>
  )
}

export function save(file: Blob, name: string) {
  const url = URL.createObjectURL(file)
  const link = document.createElement('a')
  link.href = url
  link.download = name.replace(/[^\p{L}\p{N}._ -]/gu, '_')
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 10_000)
}
