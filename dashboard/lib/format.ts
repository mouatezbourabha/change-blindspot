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

export const plural = (n: number, one: string, many = `${one}s`): string =>
  `${n.toLocaleString("en")} ${n === 1 ? one : many}`;

export const sentence = (text: string): string => {
  const words = text.replaceAll("_", " ").replace(/\bapi\b/, "API");
  return words.charAt(0).toUpperCase() + words.slice(1);
};

export function when(iso: string, now = new Date()): string {
  const date = new Date(iso);
  const minutes = Math.round((now.getTime() - date.getTime()) / 60_000);
  if (minutes < 1) return "Just now";
  if (minutes < 60) return `${minutes} min ago`;
  const time = date.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
  if (date.toDateString() === now.toDateString()) return `Today, ${time}`;
  return `${date.toLocaleDateString("en-GB", { day: "numeric", month: "short" })}, ${time}`;
}
