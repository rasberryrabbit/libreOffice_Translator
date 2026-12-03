"""Cancellable background job runner (pure Python, no UNO).

LibreOffice executes extension scripts on the main (dispatch) thread, so a
script that blocks on network calls freezes the whole application UI. This
runner moves the translation requests into a worker thread and hands the
results back through a queue. The caller's thread keeps sole ownership of
everything that touches UNO: it pumps the AWT event queue while waiting and
applies each result (progress dialog, document cells) inside its own
callbacks.

Cancellation is cooperative: the worker checks the cancel event before every
item, so a press stops the run at the next item boundary; results that
already completed are delivered by a final queue drain instead of being
dropped.
"""
import queue
import threading
import time


def run_jobs(items, translate_fn, on_event, pump, cancel_event=None,
             poll_interval=0.05, sleep=time.sleep):
    """Translate `items` with `translate_fn` in a worker thread.

    items: list of opaque job payloads (for this extension: tuples carrying
        the source text plus the UNO object to update; the worker only reads
        the text and never touches UNO).
    translate_fn(item): the network call; must be thread-safe and UNO-free.
    on_event(kind, index, item, result, error): called on the caller's
        thread. kind is "start" before the worker begins an item and "done"
        after it finished; on success result is the translation and error
        is None, on failure error is the exception.
    pump(): called repeatedly while waiting; the caller pumps UI events here
        so the dialog stays responsive and the cancel button reacts.
    cancel_event: threading.Event; created automatically when omitted.
    poll_interval / sleep: wait between event pumps (kept parameterized for
        tests).

    Returns (finished_count, cancelled): finished_count counts delivered
    "done" events (results and recorded failures), cancelled is True when
    the cancel event ended the loop early.
    """
    if cancel_event is None:
        cancel_event = threading.Event()
    events = queue.Queue()

    def worker():
        for index, item in enumerate(items):
            if cancel_event.is_set():
                return
            events.put(("start", index, item, None, None))
            try:
                result = translate_fn(item)
            except Exception as exc:  # delivered as a per-item failure
                events.put(("done", index, item, None, exc))
            else:
                events.put(("done", index, item, result, None))

    thread = threading.Thread(target=worker, name="text-translator-worker",
                              daemon=True)
    thread.start()

    finished = [0]

    def deliver(event):
        on_event(event[0], event[1], event[2], event[3], event[4])
        if event[0] == "done":
            finished[0] += 1

    cancelled = False
    while True:
        try:
            deliver(events.get_nowait())
            continue  # keep draining without sleeping or pumping
        except queue.Empty:
            pass
        if cancel_event.is_set():
            cancelled = True
            break
        if not thread.is_alive():
            try:
                deliver(events.get_nowait())
                continue  # drain the results the worker finished with
            except queue.Empty:
                break
        pump()
        sleep(poll_interval)

    # Deliver whatever the worker completed before noticing the
    # cancellation (in-flight results are kept, the rest is dropped).
    while True:
        try:
            deliver(events.get_nowait())
        except queue.Empty:
            break
    thread.join(timeout=2.0)
    return finished[0], cancelled
