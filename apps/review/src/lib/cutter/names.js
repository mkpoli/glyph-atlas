/** A book is called by its folder, or by its first file. */
export const nameOf = source => source.includes('/') ? source.split('/').at(-2) : source.replace(/\.[^.]+$/, '')
