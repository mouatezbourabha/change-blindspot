import { missingHelper } from "./does-not-exist";

export async function loadPlugin(name: string): Promise<unknown> {
  const plugin: any = await import(`./${name}`);
  plugin.register(missingHelper);
  return plugin;
}

export default function () {
  return import("../pricing/tax");
}
