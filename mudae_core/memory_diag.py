"""Memory housekeeping for long-running Discord clients.

discord.py-self keeps the interactions it sees (slash commands, button clicks)
in ``ConnectionState._interactions`` for as long as the process lives, so a bot
that rolls through slash commands or clicks buttons for days keeps one object
per action. ``install_interaction_limit`` keeps that table at the newest
``INTERACTION_LIMIT`` entries after each interaction event.

It is defensive by design: if the installed library has no such handler or no
such table (another version), nothing is changed and nothing can fail; the
trimming itself never raises into the gateway handler.

By default it also keeps every member it hears about in every server until
that member leaves the server. ``small_member_cache`` turns that off.

``memory_report`` builds a one-line summary of the process size and the
largest caches (Expert Logs, hourly), so a growing process can be explained
from its log. It reads /proc (Linux and Android); elsewhere the size is "n/a".
"""

import collections
import gc
import os

INTERACTION_LIMIT = 15
# The gateway handlers that add to the interaction table (whichever the installed version has).
INTERACTION_HANDLERS = ("parse_interaction_create", "parse_interaction_success")
_MARK = "_mudafork_bounded"


def trim_interactions(state, limit=INTERACTION_LIMIT):
    """Drop the oldest entries of ``state._interactions`` beyond ``limit``; never raises."""
    try:
        interactions = getattr(state, "_interactions", None)
        if interactions is None or not hasattr(interactions, "__len__"):
            return 0
        dropped = 0
        while len(interactions) > limit:
            try:
                interactions.popitem(last=False)          # OrderedDict: the oldest first
            except TypeError:
                interactions.pop(next(iter(interactions)))  # plain dict: insertion order
            dropped += 1
        return dropped
    except Exception:
        return 0


def _bounded(original):
    def handler(self, *args, **kwargs):
        try:
            return original(self, *args, **kwargs)
        finally:
            trim_interactions(self)

    handler.__name__ = getattr(original, "__name__", "handler")
    handler.__doc__ = getattr(original, "__doc__", None)
    setattr(handler, _MARK, True)
    return handler


def install_interaction_limit(state_cls):
    """Keep the interaction table of ``state_cls`` bounded. Safe to call twice; True when it changed something."""
    if state_cls is None:
        return False
    changed = False
    for name in INTERACTION_HANDLERS:
        try:
            original = getattr(state_cls, name, None)
            if not callable(original) or getattr(original, _MARK, False):
                continue
            setattr(state_cls, name, _bounded(original))
            changed = True
        except Exception:
            continue
    return changed


def small_member_cache(flags_cls):
    """Cache flags that keep our own member and people who are in voice now.

    The library always keeps our own member. Voice stays on because with no
    flag at all it also stops sharing user objects between messages.
    """
    flags = flags_cls.all()
    flags.other = False
    return flags


def process_rss_mb():
    """Resident memory of this process in MB, or None when it cannot be read."""
    try:
        with open("/proc/self/status", encoding="ascii", errors="replace") as handle:
            for line in handle:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) // 1024
    except (OSError, ValueError, IndexError):
        pass
    return None


def _size(value):
    try:
        return len(value)
    except TypeError:
        return 0


def _values(mapping):
    try:
        return list(mapping.values())
    except Exception:
        return []


def cache_sizes(client):
    """Sizes of the client caches that grow with traffic (0 for anything missing)."""
    state = getattr(client, "_connection", None)
    guilds = _values(getattr(state, "_guilds", {})) if state is not None else []
    sizes = {
        "guilds": len(guilds),
        "members": sum(_size(getattr(g, "_members", ())) for g in guilds),
        "guild_presences": sum(_size(p) for p in getattr(state, "_guild_presences", {}).values()),
        "channels": sum(_size(getattr(g, "_channels", ())) for g in guilds),
    }
    if state is not None:
        for name in ("_messages", "_users", "_presences", "_interactions", "_interaction_cache",
                     "_call_message_cache", "_emojis", "_private_channels"):
            sizes[name.lstrip("_")] = _size(getattr(state, name, ()))
    for name in ("sniped_messages", "series_sniped_messages", "kakera_value_sniped_messages",
                 "kakera_reaction_sniped_messages", "processed_claim_messages",
                 "_rt_failed_message_ids", "claim_retry_counts", "_classified_mk_roll_messages",
                 "collected_rolls", "collected_kakera_rolls"):
        sizes[name.lstrip("_")] = _size(getattr(client, name, ()))
    return sizes


_malloc_trim = None


def release_free_memory():
    """Hand freed heap pages back to the OS. True when glibc did it.

    glibc keeps memory Python has freed inside its arenas, so a long-running
    process stays at its peak size. ``malloc_trim(0)`` returns those pages.
    Elsewhere, such as Windows, macOS or Android, this does nothing.
    """
    global _malloc_trim
    if _malloc_trim is None:
        _malloc_trim = False
        try:
            import ctypes
            _malloc_trim = ctypes.CDLL("libc.so.6").malloc_trim
            _malloc_trim.argtypes = [ctypes.c_size_t]
            _malloc_trim.restype = ctypes.c_int
        except (OSError, AttributeError, ImportError):
            _malloc_trim = False
    if not _malloc_trim:
        return False
    try:
        return bool(_malloc_trim(0))
    except Exception:
        return False


def top_object_types(limit=12):
    """The most common live object types, as (name, count) pairs."""
    counts = collections.Counter(type(obj).__name__ for obj in gc.get_objects())
    return counts.most_common(limit)


def memory_report(client, include_types=True):
    """One log line: process size, cache sizes and, optionally, the top object types."""
    rss = process_rss_mb()
    parts = ["Memory: rss={}".format("{}MB".format(rss) if rss is not None else "n/a")]
    parts.append("pid={}".format(os.getpid()))
    parts.extend("{}={}".format(k, v) for k, v in cache_sizes(client).items() if v)
    if include_types:
        parts.append("top=" + ",".join("{}:{}".format(n, c) for n, c in top_object_types()))
    return " ".join(parts)


def should_report(checks, first=10, every=60):
    """The health check runs once a minute: report ``first`` minutes after start, then every ``every``."""
    return checks >= first and (checks - first) % every == 0
