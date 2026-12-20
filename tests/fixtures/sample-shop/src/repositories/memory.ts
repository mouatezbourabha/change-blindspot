import type { Entity } from "../domain/entity";
import type { Repository } from "./repository";

export class MemoryRepository<T extends Entity> implements Repository<T> {
  #items = new Map<string, T>();

  save(item: T): void {
    this.#items.set(item.id, item);
  }

  find = (id: string): T | undefined => this.#items.get(id);
}
