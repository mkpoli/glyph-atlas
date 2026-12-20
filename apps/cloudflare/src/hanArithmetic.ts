// Arithmetic composition: characters written with + - * / @ ? and brackets.
// Supports Korean History Database (+ left-right, - delete, / top-bottom, * combine) and
// CBETA general (* left-right, / top-bottom, @ contain, - delete, -+ replace, ? unknown).

export type Notation = 'korean' | 'general';
type Operator = 'plus' | 'minus' | 'star' | 'slash' | 'at';
export type Problem = { code: 'empty' | 'expected-operand' | 'unexpected' | 'unclosed' | 'trailing'; at: number };

const NOTATIONS: readonly Notation[] = ['korean', 'general'];

const SIGNS: Record<Notation, ReadonlyMap<string, Operator | 'unknown'>> = {
  korean: new Map<string, Operator>([
    ['+', 'plus'],
    ['-', 'minus'],
    ['/', 'slash'],
    ['*', 'star'],
  ]),
  general: new Map<string, Operator | 'unknown'>([
    ['*', 'star'],
    ['/', 'slash'],
    ['@', 'at'],
    ['-', 'minus'],
    ['+', 'plus'],
    ['?', 'unknown'],
  ]),
};

const WIDE = new Map([['＋', '+'], ['－', '-'], ['／', '/'], ['＊', '*'], ['＠', '@'], ['？', '?']]);
const MARKER = new Set(['▼', '▽']);
const COMPONENT = /[\p{Script=Han}\p{Co}]/u;

/** Whether text is an arithmetic composition formula of either notation. */
export function isArithmetic(text: string, notation?: Notation): boolean {
  const chars = [...text.trim()];
  if (!chars.length) return false;
  const allowed = notation ? [notation] : NOTATIONS;
  const signs = new Set(allowed.flatMap(item => [...SIGNS[item].keys()]));
  const hasSign = chars.some(char =>
    signs.has(WIDE.get(char) ?? char)
    || (allowed.includes('korean') && MARKER.has(char))
    || (allowed.includes('general') && '[]()'.includes(char)),
  );
  if (!hasSign) return false;
  return chars.every(char => {
    const plain = WIDE.get(char) ?? char;
    return signs.has(plain)
      || /\s/u.test(char)
      || COMPONENT.test(char)
      || (allowed.includes('general') && '?[]()'.includes(char))
      || (allowed.includes('korean') && (MARKER.has(char) || '(){}[]'.includes(char)));
  });
}

type Token =
  | { type: 'operand'; char: string; unknown?: boolean }
  | { type: 'operator'; id: Operator }
  | { type: 'open' }
  | { type: 'close' };

function tokenize(text: string, notation: Notation) {
  let body = text;
  let separator = false;
  if (notation === 'general') {
    const start = body.indexOf('[');
    const end = start >= 0 ? body.indexOf(']', start + 1) : -1;
    if (start >= 0 && end > start) {
      body = body.slice(start + 1, end);
      separator = true;
    }
  }
  const tokens: Token[] = [];
  let marker = false;
  for (const char of body) {
    if (/\s/u.test(char)) continue;
    const plain = WIDE.get(char) ?? char;
    if (notation === 'korean' && MARKER.has(char)) { marker = true; continue; }
    const mapped = SIGNS[notation].get(plain);
    if (mapped && mapped !== 'unknown') { tokens.push({ type: 'operator', id: mapped }); continue; }
    if (notation === 'korean' && (char === '(' || char === '（' || char === '{' || char === '｛' || char === '[' || char === '［')) {
      tokens.push({ type: 'open' }); continue;
    }
    if (notation === 'korean' && (char === ')' || char === '）' || char === '}' || char === '｝' || char === ']' || char === '］')) {
      tokens.push({ type: 'close' }); continue;
    }
    if (notation === 'general' && (char === '(' || char === '（')) { tokens.push({ type: 'open' }); continue; }
    if (notation === 'general' && (char === ')' || char === '）')) { tokens.push({ type: 'close' }); continue; }
    if (notation === 'general' && plain === '?') { tokens.push({ type: 'operand', char: '?', unknown: true }); continue; }
    tokens.push({ type: 'operand', char });
  }
  return { tokens, marker, separator, text: body };
}

type Node =
  | { op: Operator; left: Node; right: Node }
  | { op: 'replace'; left: Node; removed: Node; added: Node }
  | { char: string; unknown?: boolean };

class ArithmeticError extends Error {
  code: Problem['code'];
  at: number;
  constructor(code: Problem['code'], at: number) {
    super(code);
    this.code = code;
    this.at = at;
  }
}

function parse(tokens: Token[], notation: Notation): Node {
  let index = 0;
  const peek = () => tokens[index];
  const startsFactor = () => peek()?.type === 'operand' || peek()?.type === 'open';

  function factor(): Node {
    const token = peek();
    if (token?.type === 'operand') {
      index++;
      return token.unknown ? { char: token.char, unknown: true } : { char: token.char };
    }
    if (token?.type === 'open') {
      index++;
      const node = expression();
      if (peek()?.type !== 'close') throw new ArithmeticError('unclosed', index);
      index++;
      return node;
    }
    throw new ArithmeticError('expected-operand', index);
  }

  function term(): Node {
    let node = factor();
    while (true) {
      const token = peek();
      if (token?.type !== 'operator') break;
      if (token.id === 'star' || token.id === 'slash' || (notation === 'general' && token.id === 'at')) {
        index++;
        node = { op: token.id, left: node, right: factor() };
        continue;
      }
      break;
    }
    return node;
  }

  function expression(): Node {
    let node = term();
    while (true) {
      const token = peek();
      if (notation === 'korean' && token?.type === 'operator' && (token.id === 'plus' || token.id === 'minus')) {
        index++;
        node = { op: token.id, left: node, right: term() };
        continue;
      }
      if (notation === 'korean' && startsFactor()) {
        node = { op: 'plus', left: node, right: term() };
        continue;
      }
      if (notation === 'general' && token?.type === 'operator' && token.id === 'minus') {
        index++;
        const removed = term();
        const after = peek();
        if (after?.type === 'operator' && after.id === 'plus') {
          index++;
          node = { op: 'replace', left: node, removed, added: term() };
        } else {
          node = { op: 'minus', left: node, right: removed };
        }
        continue;
      }
      break;
    }
    return node;
  }

  if (!peek()) throw new ArithmeticError('empty', 0);
  const node = expression();
  if (index < tokens.length) throw new ArithmeticError(peek()?.type === 'close' ? 'unexpected' : 'trailing', index);
  return node;
}

function idsOp(operator: Operator, notation: Notation): string {
  if (operator === 'plus') return '⿰';
  if (operator === 'star') return notation === 'general' ? '⿰' : '⿻';
  if (operator === 'minus') return '㇯';
  if (operator === 'slash') return '⿱';
  if (operator === 'at') return '⿴';
  return '';
}

function toIds(node: Node, notation: Notation): string {
  if ('char' in node) return node.char;
  if (node.op === 'replace') return `⿻㇯${toIds(node.left, notation)}${toIds(node.removed, notation)}${toIds(node.added, notation)}`;
  return `${idsOp(node.op, notation)}${toIds(node.left, notation)}${toIds(node.right, notation)}`;
}

function toParts(node: Node): string[] {
  if ('char' in node) return node.unknown ? [] : [node.char];
  if (node.op === 'minus') return toParts(node.left);
  if (node.op === 'replace') return [...toParts(node.left), ...toParts(node.added)];
  return [...toParts(node.left), ...toParts(node.right)];
}

export type ArithmeticConversion = {
  ids: string;
  parts: string[];
  problems: Problem[];
};

export function convertArithmetic(text: string, notation: Notation = 'korean'): ArithmeticConversion {
  const { tokens } = tokenize(text, notation);
  try {
    const node = parse(tokens, notation);
    return { ids: toIds(node, notation), parts: toParts(node), problems: [] };
  } catch (error) {
    if (!(error instanceof ArithmeticError)) throw error;
    return { ids: '', parts: [], problems: [{ code: error.code, at: error.at }] };
  }
}

/** Pick the richest valid parse across Korean History DB and CBETA notations. */
export function arithmeticFormula(text: string): ArithmeticConversion | null {
  const formulas = NOTATIONS
    .map(notation => convertArithmetic(text, notation))
    .filter(formula => formula.ids && formula.parts.length);
  if (!formulas.length) return null;
  formulas.sort((a, b) => b.parts.length - a.parts.length);
  return formulas[0];
}
