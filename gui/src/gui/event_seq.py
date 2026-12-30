"""Process-wide sequence numbers for presence diagnostic log lines."""
import itertools

_SEQ = itertools.count(1)


def next_event_seq():
    return next(_SEQ)
