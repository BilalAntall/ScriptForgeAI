"""Run model calls in a process the desktop can stop even if a socket stalls."""

import json
import math
from multiprocessing import get_context
from queue import Empty, Queue
from threading import Event, Thread
from time import monotonic

from app.providers import Adapter, ProviderError, UnsupportedFormat, adapter
from app.rate_limits import RateLimited, defer
from app.structured import StructuredOutputError
from app.types import ProviderConfig, Reply


class RequestDeadline(ProviderError):
    def __init__(self, provider, seconds, *, sent):
        super().__init__(f"{provider} did not finish within the {seconds:g}-second request deadline.",
                         transient=True, sent=sent)


def send_frame(pipe, value):
    encoded = json.dumps(value, ensure_ascii=False).encode("utf-8")
    pipe.send_bytes(len(encoded).to_bytes(4, "little"))
    for offset in range(0, len(encoded), 4096):
        pipe.send_bytes(encoded[offset:offset + 4096])


def read_frame(pipe):
    size = int.from_bytes(pipe.recv_bytes(4), "little")
    result = bytearray()
    while len(result) < size:
        result.extend(pipe.recv_bytes(min(4096, size - len(result))))
    return json.loads(result)


def provider_worker(incoming, outgoing):
    with incoming, outgoing:
        stage = "reading the request"
        try:
            config, key, format_override, system, user, kwargs = read_frame(incoming)
            stage = "configuring the connection"
            client = adapter(ProviderConfig.model_validate(config), key)
            client.format_override = format_override
            send_frame(outgoing, ("started", None))
            stage = "contacting the provider"
            reply = client.chat(system, user, Event(), **kwargs)
            send_frame(outgoing, ("reply", reply.model_dump()))
        except StructuredOutputError as error:
            send_frame(outgoing, ("structured", (error.issues, error.finish_reason, error.status)))
        except RateLimited as error:
            send_frame(outgoing, ("rate", (str(error), error.seconds, error.quota, error.sent, error.status)))
        except ProviderError as error:
            kind = "format" if isinstance(error, UnsupportedFormat) else "provider"
            send_frame(outgoing, (kind, (str(error), error.status, error.transient, error.sent)))
        except (EOFError, BrokenPipeError):
            return
        except Exception as error:
            send_frame(outgoing, ("worker", f"The local request worker failed while {stage} ({type(error).__name__})."))


def _reply_or_error(message, client, sent):
    kind, detail = message
    if kind == "reply":
        return Reply.model_validate(detail)
    if kind == "structured":
        issues, finish_reason, status = detail
        raise StructuredOutputError(issues, finish_reason=finish_reason, status=status)
    if kind == "rate":
        summary, seconds, quota, sent, status = detail
        if quota or seconds:
            defer(client.rate_scope, 60 if quota else seconds)
        error = RateLimited(summary, quota=quota, sent=sent, status=status)
        error.seconds = seconds
        raise error
    if kind in {"format", "provider"}:
        summary, status, transient, sent = detail
        error_type = UnsupportedFormat if kind == "format" else ProviderError
        raise error_type(summary, status=status, transient=transient, sent=sent)
    raise ProviderError(detail or "The local request worker closed before returning a response.", sent=sent)


def isolated_chat(client: Adapter, system, user, *, check_control, on_wait, **kwargs):
    """The desktop owns the clock and cancellation; the worker owns the HTTP connection."""
    config = client.config
    seconds = config.timeout
    deadline = monotonic() + seconds
    check_control()
    context = get_context("spawn")
    worker_input, parent_output = context.Pipe(duplex=False)
    parent_input, worker_output = context.Pipe(duplex=False)
    process = context.Process(target=provider_worker, args=(worker_input, worker_output), daemon=True)
    messages = Queue(maxsize=1)
    sent = Event()
    request = (config.model_dump(), client.key, client.format_override, system, user, kwargs)

    def exchange():
        try:
            send_frame(parent_output, request)
            reply = read_frame(parent_input)
            if reply[0] == "started":
                sent.set()
                reply = read_frame(parent_input)
            messages.put(reply)
        except (EOFError, OSError, ValueError, TypeError):
            messages.put(("worker", "The local request worker closed its connection before returning a document."))

    thread = Thread(target=exchange, name="model-request-pipe", daemon=True)
    try:
        try:
            process.start()
        except (OSError, RuntimeError):
            raise ProviderError("ScriptForge could not start the provider request worker.", sent=False) from None
        worker_input.close()
        worker_output.close()
        thread.start()
        shown = None
        while True:
            check_control()
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise RequestDeadline(config.provider, seconds, sent=sent.is_set())
            countdown = math.ceil(remaining)
            if on_wait and countdown != shown:
                shown = countdown
                on_wait(countdown)
            try:
                message = messages.get(timeout=min(remaining, .2))
            except Empty:
                continue
            check_control()
            return _reply_or_error(message, client, sent.is_set())
    finally:
        worker_input.close()
        worker_output.close()
        if process.pid is not None:
            if process.is_alive():
                process.terminate()
            process.join(timeout=.75)
            if process.is_alive():
                process.kill()
                process.join(timeout=.75)
        if thread.ident is not None:
            thread.join(timeout=.25)
        parent_input.close()
        parent_output.close()
        if not process.is_alive():
            process.close()
