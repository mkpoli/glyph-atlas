import tags from '../../../../data/vocab/edition-tags.json'

export const EDITION_TAGS = tags

/** Only source identities backed by a registered edition receive a label. */
export const sourceEditionTags = source => Object.keys(tags).filter(key => tags[key].sources.includes(source))
export const bookEditionTags = id => sourceEditionTags(String(id ?? '').split(':')[0])
export const editionSearchTerms = id => bookEditionTags(id).flatMap(key => tags[key].aliases)
