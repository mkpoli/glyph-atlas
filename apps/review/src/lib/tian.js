import { tianFamily } from 'han-compose/variants'

// The bundled pair is available even when the font export lists no IVS for 天.
export const shortTian = tianFamily.reference
export const longTian = tianFamily.forms.find(form => form.kind === 'ivs').text
export const tianSelector = 'VS17'
