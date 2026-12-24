/**
 * Makes the press kept by `app.html`: the last click before the page was live, where it was on a button marked
 * `data-early`. A server-rendered button looks ready before its script has started, and a click on it then does
 * nothing. Only buttons that open something carry the mark; one that saves never does, since its reader may have
 * moved on by the time it would act.
 */
export function makeEarlyPress(from = globalThis) {
  const button = from.__earlyPress
  from.__earlyPress = null
  if (button?.isConnected && !button.disabled) button.click()
}
