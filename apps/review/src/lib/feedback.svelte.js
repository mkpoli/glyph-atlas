import { getContext, setContext } from 'svelte'

const KEY = Symbol('glyph-atlas-feedback')

export function createFeedback() {
  const state = $state({
    open: false,
    subject: '',
    kind: 'bug',
    page: '',
    message: '',
  })
  return {
    state,
    open(options = {}) {
      state.subject = options.subject ?? ''
      state.kind = options.kind ?? 'bug'
      state.page = options.page ?? (typeof location !== 'undefined' ? location.href : '')
      state.message = options.message ?? ''
      state.open = true
    },
    close() {
      state.open = false
    },
  }
}

export function provideFeedback(feedback) {
  setContext(KEY, feedback)
  return feedback
}

export function useFeedback() {
  return getContext(KEY)
}
