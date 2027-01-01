import { describe, expect, it } from 'bun:test';
import { crossPairs, elementsOf, leavesOf, operandsOf, recombinations } from './recombine';

describe('recombine', () => {
  it('extracts top-level operands of split arrangements and skips overlaid/transformed shapes', () => {
    expect(operandsOf('⿰扌䍃')).toEqual(['扌', '䍃']);
    expect(operandsOf('⿲亻言寸')).toEqual(['亻', '言', '寸']);
    expect(operandsOf('⿰木⿱艹早')).toEqual(['木', '⿱艹早']);
    expect(operandsOf('⿻十口')).toEqual([]);
    expect(operandsOf('⿾也')).toEqual([]);
    expect(operandsOf('木')).toEqual([]);
  });

  it('extracts unique leaf parts at any nesting depth', () => {
    expect(leavesOf('⿰扌般')).toEqual(['扌', '般']);
    expect(leavesOf('⿱艹⿰木木')).toEqual(['艹', '木']);
  });

  it('splits 搖木 into elements 搖, 木, 扌, 䍃 and recombines across characters', () => {
    const chars = ['搖', '木'];
    const { elements, written } = elementsOf(chars, [['⿰扌䍃'], []]);
    expect(elements.map(e => e.text)).toEqual(['搖', '木', '扌', '䍃']);
    const pairs = recombinations(elements, written, chars, 2);
    expect(pairs).toContainEqual(['木', '䍃']);
    expect(pairs).toContainEqual(['扌', '木']);
    expect(pairs).toContainEqual(['䍃', '木']);
    // Does not repeat already-written combinations or combine a char with its own part
    expect(pairs).not.toContainEqual(['扌', '䍃']);
    expect(pairs).not.toContainEqual(['搖', '木']);
    expect(pairs).not.toContainEqual(['搖', '扌']);
    expect(pairs).not.toContainEqual(['搖', '䍃']);
  });

  it('computes cross-character unordered pairs for contained matches', () => {
    const { elements } = elementsOf(['舟', '扎'], [[], ['⿰扌乚']]);
    expect(crossPairs(elements)).toEqual([
      ['舟', '扎'],
      ['舟', '扌'],
      ['舟', '乚'],
    ]);
  });
});
