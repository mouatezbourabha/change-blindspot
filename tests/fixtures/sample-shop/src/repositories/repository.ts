export interface Repository<T> {
  save(item: T): void;
  find(id: string): T | undefined;
}
