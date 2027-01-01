// The page's side of the cutting worker.
let worker = null, sequence = 0
const waiting = new Map()

function fail(message) {
  for (const { reject } of waiting.values()) reject(new Error(message))
  waiting.clear(); worker?.terminate(); worker = null
}

function ask(job, message, transfer = []) {
  if (!worker) {
    worker = new Worker(new URL('./worker.js', import.meta.url), { type: 'module' })
    worker.onmessage = ({ data }) => {
      const item = waiting.get(data.id)
      if (!item) return
      waiting.delete(data.id)
      if (data.error) item.reject(new Error(data.error)); else item.resolve(data.value)
    }
    worker.onerror = event => { event.preventDefault?.(); fail(event.message || 'The worker stopped.') }
  }
  const id = ++sequence
  return new Promise((resolve, reject) => {
    waiting.set(id, { resolve, reject })
    worker.postMessage({ id, job, ...message }, transfer)
  })
}

export const loadModels = files => ask('load', { files: files.map(({ name, url }) => ({ name, url })) })
export const cutPage = (bitmap, rtl) => ask('cut', { bitmap, rtl }, [bitmap])
export const pageAreas = bitmap => ask('areas', { bitmap }, [bitmap])
export const cropPage = (bitmap, boxes, { size, padding }) => ask('crops', { bitmap, boxes, size, padding }, [bitmap])
/** Whether the worker, and with it the loaded models, is still there. */
export const running = () => worker !== null
export const stop = () => fail('Stopped.')
