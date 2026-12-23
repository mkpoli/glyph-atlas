import { expect, it } from 'bun:test';
import { STAGES } from '../../review/src/lib/roadmap.js';
import { IDENTITIES } from './identities';

type Credited = { credit?: string };

it('credits every Roadmap entry to a listed contributor under one spelling', () => {
  const stages = STAGES as (Credited & { defaultCredit?: string; works: (Credited & { editions: Credited[] })[] })[];
  const credits = new Set(stages.flatMap(stage => [
    stage.defaultCredit,
    ...stage.works.flatMap(work => [work.credit, ...work.editions.map(edition => edition.credit)]),
  ]).filter((name): name is string => Boolean(name)));

  const personByName = new Map(IDENTITIES.flatMap(p => p.names.map(name => [name, p.canonical] as const)));
  // An unlisted name belongs in data/identities.json: as an alias of its person, or as a new person.
  expect([...credits].filter(name => !personByName.has(name))).toEqual([]);

  const spellings = new Map<string, string[]>();
  for (const name of credits) {
    const person = personByName.get(name)!;
    spellings.set(person, [...(spellings.get(person) ?? []), name]);
  }
  expect([...spellings.values()].filter(names => names.length > 1)).toEqual([]);
});
