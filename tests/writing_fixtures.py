from threading import Event

from app.provider_process import read_frame, send_frame
from app.types import Reply


def mock_provider_worker(incoming, outgoing):
    with incoming, outgoing:
        _, _, _, system, text, _ = read_frame(incoming)
        send_frame(outgoing, ("started", None))
        if system == "stall":
            Event().wait(40)
        else:
            send_frame(outgoing, ("reply", Reply(text=text).model_dump()))
