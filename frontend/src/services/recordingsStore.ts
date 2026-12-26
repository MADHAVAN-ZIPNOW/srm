/** Recordings kept in this browser (IndexedDB). Saved piece by piece, so a crash or
 *  closed tab loses only the last second. */

export interface LocalRecording {
  id: string;
  userId: string;
  deviceName: string;
  startedAt: string;
  mimeType: string;
  size: number;
  seconds: number;
  complete: boolean;
}

let database: Promise<IDBDatabase> | null = null;

function open(): Promise<IDBDatabase> {
  database ??= new Promise((resolve, reject) => {
    const request = indexedDB.open("rd-recordings", 1);
    request.onupgradeneeded = () => {
      request.result.createObjectStore("meta", { keyPath: "id" });
      request.result.createObjectStore("chunks", { keyPath: ["id", "seq"] });
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
  return database;
}

function done<T>(request: IDBRequest<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

async function store(name: "meta" | "chunks", mode: IDBTransactionMode) {
  return (await open()).transaction(name, mode).objectStore(name);
}

const chunkRange = (id: string) => IDBKeyRange.bound([id, 0], [id, Number.MAX_SAFE_INTEGER]);

export const recordingsStore = {
  async put(meta: LocalRecording) {
    await done((await store("meta", "readwrite")).put(meta));
  },
  async addChunk(id: string, seq: number, data: Blob) {
    await done((await store("chunks", "readwrite")).put({ id, seq, data }));
  },
  async list(userId: string): Promise<LocalRecording[]> {
    const all = await done<LocalRecording[]>((await store("meta", "readonly")).getAll());
    return all.filter((r) => r.userId === userId);
  },
  async blob(meta: LocalRecording): Promise<Blob> {
    const chunks = await done<{ data: Blob }[]>((await store("chunks", "readonly")).getAll(chunkRange(meta.id)));
    return new Blob(
      chunks.map((c) => c.data),
      { type: meta.mimeType.split(";")[0] },
    );
  },
  async remove(id: string) {
    await done((await store("chunks", "readwrite")).delete(chunkRange(id)));
    await done((await store("meta", "readwrite")).delete(id));
  },
};

export function fileName(meta: LocalRecording): string {
  const stamp = meta.startedAt.slice(0, 19).replace(/[:T]/g, "-");
  const extension = meta.mimeType.startsWith("video/mp4") ? "mp4" : "webm";
  return `remote-${meta.deviceName.replace(/[^\w-]+/g, "_")}-${stamp}.${extension}`;
}

export function download(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob);
  const link = Object.assign(document.createElement("a"), { href: url, download: name });
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}
