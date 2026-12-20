import { currentLanguage, t, tCode, tNumber } from "./i18n.ts";

/** "Order.markPaid" from "src/order.ts#Order.markPaid", and the path itself for a file. */
export function shortName(id: string): string {
  const at = id.indexOf("#");
  if (at === -1) return id.slice(id.lastIndexOf("/") + 1);
  const name = id.slice(at + 1);
  return name.startsWith("test:") ? name.slice(5) : name.replace(/^>/, "");
}

export const fileOf = (id: string): string => id.split("#", 1)[0] ?? id;

export const place = (file: string, lines: readonly number[]): string =>
  lines.length ? `${file}:${lines.join(",")}` : file;

/** In French, zero is singular. */
export const plural = (n: number, one: string, many = `${one}s`): string =>
  `${tNumber(n)} ${t(n === 1 || (n === 0 && currentLanguage() === "fr") ? one : many)}`;

export const sentence = (text: string): string => {
  const words = tCode(text).replace(/\bapi\b/, "API");
  return words.charAt(0).toUpperCase() + words.slice(1);
};

export function when(iso: string, now = new Date()): string {
  const date = new Date(iso);
  const minutes = Math.round((now.getTime() - date.getTime()) / 60_000);
  if (minutes < 1) return t("Just now");
  if (minutes < 60) return t("{0} min ago", minutes);
  const time = date.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
  if (date.toDateString() === now.toDateString()) return t("Today, {0}", time);
  const locale = currentLanguage() === "fr" ? "fr-FR" : "en-GB";
  return `${date.toLocaleDateString(locale, { day: "numeric", month: "short" })}, ${time}`;
}
