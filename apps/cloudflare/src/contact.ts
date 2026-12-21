// Messages from the contact form and mail to the contact address. Nothing is stored here: each one is posted
// to the maintainers' inbox room on the community's Matrix server, as the inbox account whose token is
// MATRIX_INBOX_TOKEN. A form sender's network address only keys the rate limit; a mail is also forwarded
// whole to the address in the secret CONTACT_FORWARD_TO. No message text is ever logged. A contact-form
// message that looks like spam is answered as sent and not posted; a mail that looks like spam is posted as
// one line instead of in full, and its forwarded copy is untouched.
import PostalMime from 'postal-mime';
import { Problem } from './busy';
import { text } from './input';
import { addressKey } from './reverse';

export const MAX_MESSAGE = 4000;
export const MAX_REPLY = 200;
export const MAX_SUBJECT = 200;
export const MAX_PAGE = 1000;
export const MAX_SITE = 64;
const MAX_JSON_BODY = 128 * 1024;
/** A mail larger than this is posted by its sender and subject alone; the forwarded copy keeps all of it. */
export const MAX_PARSED_MAIL = 2 * 1024 * 1024;
const FEEDBACK_KINDS = new Set(['bug', 'data', 'suggestion', 'other']);
const ALLOWED_ORIGIN_HOSTS = /^(?:(?:[a-z0-9-]+\.)?glyphatlas\.org|(?:[a-z0-9-]+\.)?mkpo\.li)$/i;

export interface FeedbackContext {
  site?: string | null;
  page?: string | null;
  subject?: string | null;
  kind?: string | null;
}

/** Whether a browser Origin may post to `/api/contact` (same origin or any `glyphatlas.org` / `mkpo.li` site). */
export function isAllowedFeedbackOrigin(origin: string | null, requestOrigin: string): boolean {
  if (!origin) return true;
  if (origin === requestOrigin) return true;
  try {
    const parsed = new URL(origin);
    return parsed.protocol === 'https:' && ALLOWED_ORIGIN_HOSTS.test(parsed.hostname);
  } catch {
    return false;
  }
}

/** CORS headers for an allowed cross-origin feedback request, or empty for same-origin / disallowed origins. */
export function feedbackCorsHeaders(request: Request): Record<string, string> {
  const origin = request.headers.get('origin');
  const requestOrigin = new URL(request.url).origin;
  if (!origin || origin === requestOrigin || !isAllowedFeedbackOrigin(origin, requestOrigin)) return {};
  return {
    'access-control-allow-origin': origin,
    'access-control-allow-methods': 'POST, OPTIONS',
    'access-control-allow-headers': 'content-type',
    'access-control-max-age': '86400',
    vary: 'Origin',
  };
}

/** Preflight response for cross-origin feedback posts from sibling ecosystem sites. */
export function contactPreflight(request: Request): Response {
  const headers = feedbackCorsHeaders(request);
  if (!headers['access-control-allow-origin']) return new Response(null, { status: 403 });
  return new Response(null, { status: 204, headers });
}

type InboxEnv = Pick<Env, 'MATRIX_HOMESERVER' | 'MATRIX_INBOX_ROOM'> & { MATRIX_INBOX_TOKEN?: string };
type ContactEnv = InboxEnv & Pick<Env, 'CONTACT'> & { AI?: Pick<Ai, 'run'> };
type MailEnv = InboxEnv & { CONTACT_FORWARD_TO?: string; AI?: Pick<Ai, 'run'> };

/** A mail Clef rates spam at this probability or above is held to one line; genuine mail rated 0.21 at
 * most and spam 0.69 or more when it was calibrated. */
export const SPAM_THRESHOLD = 0.5;
/** Clef-flash reads a mail and answers yes or no with a probability. */
const SPAM_MODEL = '@cf/cloudflare/clef-flash';
/** A Clef answer slower than this counts as none, and the mail is posted in full. */
const SPAM_TIMEOUT = 8000;
const SPAM_QUESTION = {
  type: 'noul',
  instructions: 'Is this message spam, phishing, a scam or bulk marketing, rather than a message written to the maintainers of Glyph Atlas, a website about historical CJK glyphs?',
  criteria: {
    true: 'Spam, phishing, a scam, a fake invoice or delivery notice, or unsolicited marketing.',
    false: 'A genuine message: a question, a report about the site, a request, an offer to collaborate, a reply, or a notice from a service the site uses.',
  },
};

/** How likely a mail is spam by Clef's reading, or null when Clef cannot be asked. */
export async function spamOdds(ai: MailEnv['AI'], mail: { from: string; subject: string; text: string }): Promise<number | null> {
  if (!ai) return null;
  try {
    const asked = ai.run(SPAM_MODEL as never, { model: 'clef-flash', state: { ...mail, text: head(mail.text, MAX_MESSAGE).text },
      questions: { spam: SPAM_QUESTION } } as never) as Promise<{ answers?: { spam?: { noul?: unknown } } }>;
    let timer: ReturnType<typeof setTimeout> | null = null;
    const late = new Promise<never>((_, reject) => { timer = setTimeout(() => reject(new Error('timed out')), SPAM_TIMEOUT) });
    const answer = await Promise.race([asked, late]).finally(() => { if (timer !== null) clearTimeout(timer) });
    const odds = answer.answers?.spam?.noul;
    return typeof odds === 'number' ? odds : null;
  } catch (error) {
    console.error(JSON.stringify({ event: 'spam_check_failed', error: error instanceof Error ? error.name : 'unknown' }));
    return null;
  }
}

/** The one-line inbox post for a mail held as likely spam; sender and subject are kept to one short line each. */
export function heldText(from: string, subject: string, odds: number): string {
  const line = (value: string) => { const { text, cut } = head(value.replace(/\s+/g, ' ').trim(), 200); return text + (cut ? '…' : '') };
  return `Held as likely spam (${Math.round(odds * 100)}%): ${line(from)} — ${line(subject) || '(no subject)'}. The forwarded copy has the whole mail.`;
}

/** Post one message to the inbox room; false when it could not be delivered. */
export async function postToInbox(env: InboxEnv, post: string): Promise<boolean> {
  if (!env.MATRIX_INBOX_TOKEN) { console.error(JSON.stringify({ event: 'inbox_unset' })); return false }
  const room = encodeURIComponent(env.MATRIX_INBOX_ROOM);
  const sent = await fetch(`${env.MATRIX_HOMESERVER}/_matrix/client/v3/rooms/${room}/send/m.room.message/${crypto.randomUUID()}`, {
    method: 'PUT', headers: { authorization: `Bearer ${env.MATRIX_INBOX_TOKEN}`, 'content-type': 'application/json' },
    body: JSON.stringify({ msgtype: 'm.text', body: post }),
  }).catch(() => null);
  if (!sent?.ok) console.error(JSON.stringify({ event: 'inbox_failed', status: sent?.status ?? null }));
  return !!sent?.ok;
}

/** The inbox post: metadata header (site, kind, subject, page, who to answer), then the message as written. */
export function inboxText(message: string, reply: string | null, locale: string | null, context?: FeedbackContext): string {
  const hasContext = Boolean(context && (context.site || context.page || context.subject || context.kind));
  const title = hasContext
    ? `Feedback${locale ? ` (${locale})` : ''}${context?.site ? ` [${context.site}]` : ''}`
    : `Contact form${locale ? ` (${locale})` : ''}`;
  const head = [title];
  if (context?.kind) head.push(`Kind: ${context.kind}`);
  if (context?.subject) head.push(`Subject: ${context.subject}`);
  if (context?.page) head.push(`Page: ${context.page}`);
  head.push(`Reply to: ${reply || 'anonymous'}`);
  return `${head.join('\n')}\n\n${message}`;
}

function cleanSite(value: unknown): string | null {
  if (typeof value !== 'string') return null;
  const trimmed = value.trim().toLowerCase();
  return /^[a-z0-9][a-z0-9._-]{0,63}$/.test(trimmed) && trimmed.length <= MAX_SITE ? trimmed : null;
}

function cleanPage(value: unknown): string | null {
  if (typeof value !== 'string') return null;
  const trimmed = value.trim();
  if (!trimmed || trimmed.length > MAX_PAGE) return null;
  if (trimmed.startsWith('/')) return trimmed.replace(/[\r\n]/g, '');
  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol !== 'https:' && parsed.protocol !== 'http:') return null;
    return parsed.href;
  } catch {
    return null;
  }
}

async function readContactJson(request: Request): Promise<Record<string, unknown>> {
  const origin = request.headers.get('origin');
  const requestOrigin = new URL(request.url).origin;
  if (!isAllowedFeedbackOrigin(origin, requestOrigin)) {
    throw new Problem(403, 'Use the feedback form on this site.');
  }
  if (!request.headers.get('content-type')?.startsWith('application/json')) {
    throw new Problem(415, 'Expected JSON.');
  }
  const reader = request.body?.getReader();
  if (!reader) throw new Problem(422, 'Empty request.');
  let size = 0;
  const chunks: Uint8Array[] = [];
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    size += value.length;
    if (size > MAX_JSON_BODY) {
      await reader.cancel();
      throw new Problem(413, 'Message is too large.');
    }
    chunks.push(value);
  }
  const bytes = new Uint8Array(size);
  let pos = 0;
  for (const part of chunks) { bytes.set(part, pos); pos += part.length }
  let parsed: unknown;
  try { parsed = JSON.parse(new TextDecoder().decode(bytes)) } catch { throw new Problem(422, 'Invalid JSON.') }
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) throw new Problem(422, 'Invalid JSON.');
  return parsed as Record<string, unknown>;
}

export async function sendContact(env: ContactEnv, request: Request): Promise<Response> {
  const cors = feedbackCorsHeaders(request);
  const { success } = await env.CONTACT.limit({ key: addressKey(request.headers.get('cf-connecting-ip')) });
  if (!success) throw new Problem(429, 'Too many messages at once. Wait a minute and try again.');
  const input = await readContactJson(request);
  // A field people never see; a form that fills it is a bot, and it is answered as if it were sent.
  if (input.website) return Response.json({ sent: true }, { headers: cors });
  const message = text(input.message, MAX_MESSAGE, 'message', true)!;
  const reply = text(input.reply, MAX_REPLY, 'reply');
  const locale = typeof input.locale === 'string' && /^[A-Za-z0-9-]{1,32}$/.test(input.locale) ? input.locale : null;
  const origin = request.headers.get('origin');
  const originHost = origin && origin !== new URL(request.url).origin ? new URL(origin).hostname : null;
  const site = cleanSite(input.site) ?? (originHost ? cleanSite(originHost) : null);
  const page = cleanPage(input.page);
  const subject = text(input.subject, MAX_SUBJECT, 'subject');
  const kind = typeof input.kind === 'string' && FEEDBACK_KINDS.has(input.kind.trim().toLowerCase())
    ? input.kind.trim().toLowerCase() : null;
  const context: FeedbackContext = { site, page, subject, kind };
  // A Worker without the token (a local one, or a deploy missing the secret) cannot deliver, and says so.
  if (!env.MATRIX_INBOX_TOKEN) throw new Problem(503, 'The message form is not set up yet. Write to contact@glyphatlas.org.');
  // A message Clef rates as likely spam is answered as sent and not posted; if Clef cannot judge, it goes through.
  const clefSubject = [
    site ? `Feedback${locale ? ` (${locale})` : ''} [${site}]` : `Contact form${locale ? ` (${locale})` : ''}`,
    subject,
  ].filter(Boolean).join(' — ');
  const odds = await spamOdds(env.AI, {
    from: reply ?? 'anonymous',
    subject: clefSubject,
    text: message,
  });
  if (odds !== null && odds >= SPAM_THRESHOLD) {
    console.error(JSON.stringify({ event: 'contact_spam_held', odds }));
    return Response.json({ sent: true }, { headers: cors });
  }
  if (!await postToInbox(env, inboxText(message, reply, locale, context))) {
    throw new Problem(502, 'The message could not be delivered. Try again later.');
  }
  return Response.json({ sent: true }, { headers: cors });
}

/** At most `limit` characters of a text, read no further than that. */
function head(value: string, limit: number): { text: string; cut: boolean } {
  let out = '', count = 0;
  for (const char of value) { if (count === limit) return { text: out, cut: true }; out += char; count++ }
  return { text: out, cut: false };
}

/** The readable text of an HTML part, for a mail that has no plain one. */
export function htmlText(html: string): string {
  return html.slice(0, MAX_MESSAGE * 20)
    .replace(/<(style|script|head)\b[\s\S]*?<\/\1>/gi, '')
    .replace(/<br\s*\/?>|<\/(p|div|li|tr|h[1-6])>/gi, '\n')
    .replace(/<[^>]*>/g, '')
    .replace(/&nbsp;/g, ' ').replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&amp;/g, '&')
    .replace(/[ \t]+\n/g, '\n').replace(/\n{3,}/g, '\n\n');
}

/** The inbox post for a mail: who sent it, its subject and its text, cut at MAX_MESSAGE, with what it
 * carried beside the text. The forwarded copy keeps the whole mail. */
export function mailText(from: string, subject: string, text: string, attachments: number): string {
  const { text: kept, cut } = head(text.trim(), MAX_MESSAGE);
  const lines = ['Mail to contact@glyphatlas.org', `From: ${from}`, `Subject: ${subject || '(none)'}`];
  if (attachments) lines.push(`Attachments: ${attachments}`);
  return `${lines.join('\n')}\n\n${kept ? kept + (cut ? '\n[…]' : '') : '(no text)'}`;
}

/** A mail to the contact address: forwarded first, so it arrives even if the inbox post fails, then posted.
 * A large mail is not parsed: its post names the sender and subject from the headers and points to the
 * forwarded copy. */
export async function receiveMail(message: ForwardableEmailMessage, env: MailEnv): Promise<void> {
  if (env.CONTACT_FORWARD_TO) await message.forward(env.CONTACT_FORWARD_TO);
  else console.error(JSON.stringify({ event: 'mail_forward_unset' }));
  if (message.rawSize > MAX_PARSED_MAIL) {
    const from = message.headers.get('from') ?? message.from;
    const megabytes = (message.rawSize / 1024 / 1024).toFixed(1);
    await postToInbox(env, mailText(from, message.headers.get('subject') ?? '', `(${megabytes} MB; read it in the forwarded copy)`, 0));
    return;
  }
  const mail = await PostalMime.parse(message.raw);
  const from = mail.from ? [mail.from.name, mail.from.address && `<${mail.from.address}>`].filter(Boolean).join(' ') : message.from;
  const text = mail.text?.trim() ? mail.text : mail.html ? htmlText(mail.html) : '';
  // A mail that cannot be judged is posted in full.
  const odds = await spamOdds(env.AI, { from, subject: mail.subject ?? '', text });
  if (odds !== null && odds >= SPAM_THRESHOLD) await postToInbox(env, heldText(from, mail.subject ?? '', odds));
  else await postToInbox(env, mailText(from, mail.subject ?? '', text, mail.attachments.length));
}
