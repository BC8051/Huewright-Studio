"""Why macOS asks the program to quit (3.2).

On macOS Qt sends `commitDataRequest` for every quit, Cmd+Q and the Dock's Quit as well (Qt 6.10, qcocoaapplicationdelegate.mm,
`applicationShouldTerminate`), not only when the session ends as on Windows. The Apple event that asks for the quit says which it
is: loginwindow gives a reason in its attribute 'why?', and anybody else's quit has none. The event can only be read while it is
handled, on the main thread, which is when Qt sends that signal and the Quit event."""
import ctypes
import logging
import sys

_LOG = logging.getLogger(__name__)


def _four(letters):
    return int.from_bytes(letters.encode('ascii'), 'big')


# AERegistry.h: kAEQuitReason, and the values it can have: kAEQuitAll, kAEShutDown, kAERestart, kAEReallyLogOut.
WHY = _four('why?')
REASONS = {_four('quia'): 'quit all', _four('shut'): 'shut down', _four('rest'): 'restart', _four('rlgo'): 'log out'}


def meaning(code):
    """The reason in words, None for a quit that is not the system's."""
    return REASONS.get(code)


def _send(target, message, *given, result=ctypes.c_void_p):
    """An Objective-C message. `given`: ctypes values; the call needs the exact types (Apple silicon)."""
    runtime = ctypes.CDLL('/usr/lib/libobjc.A.dylib')
    named = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_char_p)
    if isinstance(target, str):
        ctypes.CDLL('/System/Library/Frameworks/Foundation.framework/Foundation')
        target = named(('objc_getClass', runtime))(target.encode('ascii'))
    if not target:
        return None
    call = ctypes.CFUNCTYPE(result, ctypes.c_void_p, ctypes.c_void_p, *(type(value) for value in given))
    return call(('objc_msgSend', runtime))(target, named(('sel_registerName', runtime))(message.encode('ascii')), *given)


def _code(event):
    """The number in the event's 'why?' (an NSAppleEventDescriptor or None), or None."""
    why = _send(event, 'attributeDescriptorForKeyword:', ctypes.c_uint32(WHY))
    return _send(why, 'typeCodeValue', result=ctypes.c_uint32)


def _current():
    return _send(_send('NSAppleEventManager', 'sharedAppleEventManager'), 'currentAppleEvent')


def reason():
    """Why the system ends the session, by the quit that is being handled. None: it does not, or this is not macOS. A reason that
    cannot be read counts as none: a question too many holds a shutdown, a question too few loses work."""
    if sys.platform != 'darwin':
        return None
    try:
        why = meaning(_code(_current()))
    except Exception as error:
        _LOG.warning('The reason of this quit cannot be read: %r', error)
        return None
    if why is not None:
        _LOG.info('Quit by the system: %s', why)
    return why


def ordinary():
    """Whether Qt's `commitDataRequest` is for a quit of the user's own. Elsewhere it is sent only when the session ends."""
    return sys.platform == 'darwin' and reason() is None
