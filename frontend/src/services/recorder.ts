/** Records the received video on this computer. Starts and stops only when the server says so. */

import { api } from "./api";
import { download, fileName, recordingsStore, type LocalRecording } from "./recordingsStore";

// avc3 allows the resolution to change mid-recording. MP4 first, WebM where MP4 is missing.
const TYPES = [
  "video/mp4;codecs=avc3",
  "video/mp4;codecs=avc1",
  "video/mp4",
  "video/webm;codecs=vp9",
  "video/webm",
];

export interface Progress {
  seconds: number;
  size: number;
}

export class Recorder {
  private media: MediaRecorder;
  private meta: LocalRecording;
  private sequence = 0;
  private writes: Promise<unknown>;
  private timer: number;
  private startedAt = performance.now();
  private stopped: Promise<string> | null = null;
  private failed = false;

  constructor(
    stream: MediaStream,
    id: string,
    userId: string,
    deviceName: string,
    onProgress: (progress: Progress) => void,
    onError: (message: string) => void,
  ) {
    const mimeType = TYPES.find((type) => MediaRecorder.isTypeSupported(type));
    if (!mimeType) throw new Error("This browser cannot record video");
    this.meta = {
      id,
      userId,
      deviceName,
      startedAt: new Date().toISOString(),
      mimeType,
      size: 0,
      seconds: 0,
      complete: false,
    };
    this.writes = recordingsStore.put(this.meta);
    this.media = new MediaRecorder(stream, { mimeType, videoBitsPerSecond: 5_000_000 });
    this.media.ondataavailable = (event) => {
      if (!event.data.size) return;
      const seq = this.sequence++;
      this.meta.size += event.data.size;
      this.meta.seconds = Math.round((performance.now() - this.startedAt) / 1000);
      const snapshot = { ...this.meta };
      this.writes = this.writes
        .then(() => recordingsStore.addChunk(id, seq, event.data))
        .then(() => recordingsStore.put(snapshot))
        .catch(() => {
          if (!this.failed) onError("Could not save the recording. Is the disk full?");
          this.failed = true;
        });
    };
    this.media.onerror = () => onError("The browser's recorder stopped with an error");
    this.media.start(1000);
    this.timer = window.setInterval(
      () => onProgress({ seconds: Math.round((performance.now() - this.startedAt) / 1000), size: this.meta.size }),
      500,
    );
  }

  /** Finalises the file, downloads it and tells the server its name and size. */
  stop(): Promise<string> {
    this.stopped ??= new Promise<void>((resolve) => {
      window.clearInterval(this.timer);
      if (this.media.state === "inactive") return resolve();
      this.media.addEventListener("stop", () => resolve(), { once: true });
      this.media.stop();
    }).then(async () => {
      await this.writes;
      this.meta.complete = true;
      this.meta.seconds = Math.round((performance.now() - this.startedAt) / 1000);
      await recordingsStore.put(this.meta);
      const name = fileName(this.meta);
      const blob = await recordingsStore.blob(this.meta);
      download(blob, name);
      await api.saveRecordingFile(this.meta.id, name, blob.size).catch(() => {});
      return name;
    });
    return this.stopped;
  }
}
