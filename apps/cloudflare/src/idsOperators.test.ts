import { describe, expect, it } from 'vitest';
import { arity, units } from './idsOperators';
import { idsPattern } from './idsPattern';

describe('turned-angle IDS (⿿[angle]) in idsOperators and idsPattern', () => {
  it('keeps bracket notes attached to operators in units and arity', () => {
    expect(units('⿿[90]山')).toEqual(['⿿[90]', '山']);
    expect(units('⿰亻⿿[-45]山')).toEqual(['⿰', '亻', '⿿[-45]', '山']);
    expect(arity('⿿[90]')).toBe(1);
    expect(arity('⿿[-45]')).toBe(1);
    expect(arity('⿻[1:]')).toBe(2);
  });

  it('accepts turned-angle IDS in idsPattern', () => {
    expect(idsPattern('⿿[90]山')).toBe('⿿[90]山');
    expect(idsPattern('⿰亻⿿[270]山')).toBe('⿰亻⿿[270]山');
  });
});
