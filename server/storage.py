"""Single SQLite writer. Producers submit snapshots; JSON and SQL run off-loop."""
import json
import logging
import queue
import sqlite3
import threading
import time
from concurrent.futures import Future
from copy import deepcopy

log = logging.getLogger(__name__)

class StorageError(RuntimeError):
    pass

class StorageWriter:
    def __init__(self, path, capacity=4096, batch_size=128, batch_ms=20):
        self.path = path
        self.queue = queue.Queue(maxsize=capacity)
        self.batch_size = batch_size
        self.batch_s = batch_ms / 1000
        self.error = None
        self.thread = None
        self.ready = threading.Event()
        self.metrics = dict(batches=0, jobs_committed=0, last_commit_ms=0.,
                            max_commit_ms=0., last_queue_ms=0., max_queue_ms=0.,
                            max_queue_depth=0, last_batch_size=0,
                            last_submit_ms=0., max_submit_ms=0.)
        self.metrics_lock = threading.Lock()

    def start(self):
        if self.thread is not None:
            raise StorageError('Writer already started')
        self.thread = threading.Thread(target=self._run, name='sqlite-writer', daemon=False)
        self.thread.start()
        self.ready.wait()
        if self.error:
            raise StorageError(self.error)

    def submit(self, ops, ack=False):
        if self.error or self.thread is None or not self.thread.is_alive():
            raise StorageError(self.error or 'Writer not running')
        future = Future() if ack else None
        # Nested position/fills/pending objects may mutate before worker runs.
        started = time.perf_counter()
        job = (started, deepcopy(ops), future)
        try:
            self.queue.put_nowait(job)
        except queue.Full as exc:
            self.error = 'Storage queue full; paper trading halted'
            raise StorageError(self.error) from exc
        with self.metrics_lock:
            self.metrics['max_queue_depth'] = max(self.metrics['max_queue_depth'], self.queue.qsize())
            elapsed = (time.perf_counter()-started)*1000
            self.metrics['last_submit_ms'] = elapsed
            self.metrics['max_submit_ms'] = max(self.metrics['max_submit_ms'],elapsed)
        # If worker failed concurrently, do not allow an ACK to hang indefinitely.
        if self.error:
            raise StorageError(self.error)
        return future

    def stats(self):
        with self.metrics_lock:
            result = dict(self.metrics)
        return dict(result, queue_depth=self.queue.qsize(), queue_capacity=self.queue.maxsize,
                    healthy=self.error is None and self.thread is not None and self.thread.is_alive(),
                    error=self.error)

    @staticmethod
    def _apply(db, op):
        kind, *args = op
        if kind == 'state':
            mode, state, trade, rejection, execution, ts = args
            if trade: db.execute('INSERT INTO trades(mode,payload) VALUES(?,?)', (mode,json.dumps(trade)))
            if rejection: db.execute('INSERT INTO rejected_trades(mode,ts,payload) VALUES(?,?,?)', (mode,rejection['rejected_ms'],json.dumps(rejection)))
            if execution: db.execute('INSERT INTO execution_events(mode,ts,payload) VALUES(?,?,?)', (mode,ts,json.dumps(execution)))
            db.execute('INSERT OR REPLACE INTO state VALUES(?,?)', (mode,json.dumps(state)))
        elif kind == 'quote': db.execute('INSERT OR REPLACE INTO quotes VALUES(?,?,?)', args)
        elif kind == 'candle': db.execute('INSERT OR REPLACE INTO candles VALUES(?,?,?,?,?)', args)
        elif kind == 'config': db.execute('INSERT OR REPLACE INTO config VALUES(1,?)', (json.dumps(args[0]),))
        elif kind == 'reset': db.execute('DELETE FROM trades WHERE mode=?', args)
        else: raise StorageError(f'Unknown storage operation: {kind}')

    def _run(self):
        db = None
        batch = []
        try:
            db = sqlite3.connect(self.path, timeout=5)
            db.execute('PRAGMA busy_timeout=5000')
            # Keep existing SQLite durability setting; WAL is configured at startup.
            self.ready.set()
            stopping = False
            while not stopping:
                first = self.queue.get()
                if first is None: break
                batch = [first]
                deadline = time.perf_counter() + self.batch_s
                while len(batch) < self.batch_size:
                    remaining = deadline - time.perf_counter()
                    if remaining <= 0: break
                    try: job = self.queue.get(timeout=remaining)
                    except queue.Empty: break
                    if job is None:
                        stopping = True
                        break
                    batch.append(job)
                t0 = time.perf_counter()
                dwell = max((t0-job[0])*1000 for job in batch)
                with db:
                    for _, ops, _ in batch:
                        for op in ops: self._apply(db, op)
                elapsed = (time.perf_counter()-t0)*1000
                with self.metrics_lock:
                    m = self.metrics
                    m['batches'] += 1; m['jobs_committed'] += len(batch)
                    m['last_commit_ms'] = elapsed; m['max_commit_ms'] = max(m['max_commit_ms'],elapsed)
                    m['last_queue_ms'] = dwell; m['max_queue_ms'] = max(m['max_queue_ms'],dwell)
                    m['last_batch_size'] = len(batch)
                for _, _, future in batch:
                    if future is not None and not future.done(): future.set_result(True)
                batch = []
        except Exception as exc:
            self.error = f'SQLite writer failed: {exc}'
            log.exception(self.error)
            for _, _, future in batch:
                if future is not None and not future.done(): future.set_exception(StorageError(self.error))
            while True:
                try: job = self.queue.get_nowait()
                except queue.Empty: break
                if job is not None and job[2] is not None and not job[2].done():
                    job[2].set_exception(StorageError(self.error))
        finally:
            self.ready.set()
            if db is not None: db.close()

    def close(self):
        if self.thread is None: return
        while self.thread.is_alive():
            try:
                self.queue.put(None, timeout=.1)
                break
            except queue.Full: pass
        self.thread.join()
        if self.error: raise StorageError(self.error)
