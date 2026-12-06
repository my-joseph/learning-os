import fs from "node:fs";
import path from "node:path";

// On-disk protocol and time limits are shared with progress_lock.py.
const OWNER = /^([0-9]+)-([1-9][0-9]*)-[A-Za-z0-9_-]+$/;
const WAIT_MS = 2_000;
const STALE_MS = 30_000;
const waitBuffer = new Int32Array(new SharedArrayBuffer(4));

function errorCode(error: unknown): string | undefined {
  return (error as NodeJS.ErrnoException).code;
}

function processIsDead(pid: number): boolean {
  try {
    process.kill(pid, 0);
    return false;
  } catch (error) {
    if (errorCode(error) === "ESRCH") return true;
    if (errorCode(error) === "EPERM") return false;
    throw error;
  }
}

function removeEmpty(directory: string): void {
  try {
    fs.rmdirSync(directory);
  } catch (error) {
    if (!["ENOENT", "EEXIST", "ENOTEMPTY"].includes(errorCode(error) ?? "")) throw error;
  }
}

function recoverStaleOwner(lock: string, candidateOwner: string): boolean {
  const retired = path.join(candidateOwner, "retired");
  try {
    if (!fs.lstatSync(lock).isDirectory()) throw new Error(`Invalid progress lock: ${lock}`);
    const entries = fs.readdirSync(lock, { withFileTypes: true });
    if (!entries.length) return true; // Acquisition can replace an empty directory.
    const [entry] = entries;
    const match = OWNER.exec(entry.name);
    if (entries.length !== 1 || !entry.isDirectory() || !match) {
      throw new Error(`Invalid progress lock owner: ${lock}`);
    }
    if (Date.now() - Number(match[1]) < STALE_MS && !processIsDead(Number(match[2]))) return false;

    // Retire only the observed owner. Removing its temp path prevents a paused
    // writer from replacing progress after another writer takes the lock.
    fs.renameSync(path.join(lock, entry.name), retired);
  } catch (error) {
    if (errorCode(error) === "ENOENT") return true;
    throw error;
  }
  fs.rmSync(retired, { recursive: true, force: true });
  return true;
}

/** Supply a private temp directory for one synchronous read/merge/rename. */
export function withProgressWriteLock<T>(file: string, write: (tempDir: string) => T): T {
  const parent = path.dirname(file);
  const lock = `${file}.lock`;
  fs.mkdirSync(parent, { recursive: true });
  const candidate = fs.mkdtempSync(path.join(parent, ".progress-lock-"));
  const ownerName = `${Date.now()}-${process.pid}-${path.basename(candidate).slice(".progress-lock-".length)}`;
  const candidateOwner = path.join(candidate, ownerName);
  const owner = path.join(lock, ownerName);
  const deadline = performance.now() + WAIT_MS;
  try {
    fs.mkdirSync(candidateOwner);
    while (true) {
      try {
        // POSIX rename publishes this nonempty directory atomically and
        // refuses to replace another nonempty lock directory.
        fs.renameSync(candidate, lock);
        break;
      } catch (error) {
        if (!["EEXIST", "ENOTEMPTY"].includes(errorCode(error) ?? "")) throw error;
      }
      const remaining = deadline - performance.now();
      if (remaining <= 0) throw new Error(`Timed out waiting for progress lock: ${path.basename(file)}`);
      if (!recoverStaleOwner(lock, candidateOwner)) {
        Atomics.wait(waitBuffer, 0, 0, Math.min(20, remaining));
      }
    }
    try {
      return write(owner);
    } finally {
      removeEmpty(owner);
      removeEmpty(lock);
    }
  } finally {
    fs.rmSync(candidate, { recursive: true, force: true });
  }
}
