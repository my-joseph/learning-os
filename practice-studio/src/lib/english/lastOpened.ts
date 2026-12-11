/** The last English page the learner opened in Studio, so `/english` can reopen it. Only a known English path is ever stored or read. */
const KEY = "practice-studio:english-last";
const ALLOWED = /^\/english\/(practice(\?unit=ENG-T\d{2}-C\d{2}-U\d{2}(&channel=(reading|writing|mixed))?)?|words|sentences|ENG-T\d{2}-C\d{2}-U\d{2})$/;

export function isEnglishHref(value: unknown): value is string {
  return typeof value === "string" && ALLOWED.test(value);
}

export function readLastEnglishHref(): string | null {
  try {
    const value = window.localStorage.getItem(KEY);
    return isEnglishHref(value) ? value : null;
  } catch {
    return null;
  }
}

export function saveLastEnglishHref(href: string): void {
  if (!isEnglishHref(href)) return;
  try {
    window.localStorage.setItem(KEY, href);
  } catch {
    // ignore localStorage failures
  }
}
