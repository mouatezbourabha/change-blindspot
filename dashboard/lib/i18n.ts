import { CODES, FRENCH } from "./fr.ts";

export type Language = "en" | "fr";
export type Choice = Language | "auto";

let language: Language = "en";
export const currentLanguage = (): Language => language;
export function setLanguage(next: Language): void {
  language = next;
}

/** The language chosen in the settings, or that of the browser. */
export function preferredLanguage(choice: string | null, browser: string): Language {
  if (choice === "en" || choice === "fr") return choice;
  return browser.toLowerCase().startsWith("fr") ? "fr" : "en";
}

/** Shows a text in the current language, with its values. */
export function t(english: string, ...values: (string | number)[]): string {
  const text = language === "fr" ? (FRENCH[english] ?? english) : english;
  return text.replace(/\{(\d)\}/g, (_, i: string) => String(values[Number(i)] ?? ""));
}

/** Shows a code of the engine, such as `type_alias`, as words. */
export const tCode = (code: string): string =>
  language === "fr" ? (CODES[code] ?? code.replaceAll("_", " ")) : code.replaceAll("_", " ");

export const tNumber = (n: number): string => n.toLocaleString(language === "fr" ? "fr-FR" : "en");
